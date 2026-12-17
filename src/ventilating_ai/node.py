"""Worker node: signed registration/requests and pluggable local-model inference."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .crypto import (
    b64, canonical_json, decrypt_worker_envelope, digest, encrypt_for_client,
    load_or_create_rsa, load_or_create_signing, load_rsa_public, public_pem,
)
from .http_client import ApiClientError, request_json
from .model_adapter import run_local_model
from .federation import FederationError, Seed, read_seed_entries, verify_coordinator_pin
from .quality import validate_profile
from .node_updater import mark_update_healthy, recover_pending_update, update_node
from .governance import verify_and_store_peer_governance
from .idle_resources import IdleResourcePolicy, apply_worker_low_memory_profile, process_cpu_seconds, resident_memory_bytes
from .cli import VAIArgumentParser,add_accessibility_options,configure_cli
from .i18n import translate
from .telemetry import install_crash_reporter


def refresh_attestation(home_seed, worker_id, identity, provider, ca_cert=None):
    """Request a fresh nonce, invoke the configured local quote adapter and submit proof."""
    challenge=request_json(home_seed,"POST","/v1/workers/attestation/challenge",{},identity=identity,ca_cert=ca_cert)[1]
    command=[sys.executable,str(provider)] if provider.suffix==".py" else [str(provider)]
    completed=subprocess.run(command,input=json.dumps({"worker_id":worker_id,"nonce":challenge["nonce"]}),
                             capture_output=True,text=True,timeout=30,check=True)
    proof=json.loads(completed.stdout)
    return request_json(home_seed,"POST","/v1/workers/attestation",
                        {"worker_id":worker_id,"proof":proof},identity=identity,ca_cert=ca_cert)[1]


def _check_and_activate_update(manifest_url,public_key_path,state_dir):
    from . import __version__
    package=update_node(manifest_url,public_key_path,state_dir,__version__)
    if package:
        version=package.parent.name
        print(f"[node] verified update {__version__} -> {version}; restarting from staged package",flush=True)
        environment={**os.environ,"VAI_RELEASE_PATH":str(package.parent),"VAI_RELEASE_VERSION":version}
        os.execvpe(sys.executable,[sys.executable,"-m","ventilating_ai.node",*sys.argv[1:]],environment)
    return False


def _activate_managed_release(state_dir):
    current_env=os.environ.get("VAI_RELEASE_PATH")
    package=recover_pending_update(state_dir,current_env)
    if package and current_env!=str(package):
        version=package.name
        environment={**os.environ,"VAI_RELEASE_PATH":str(package),"VAI_RELEASE_VERSION":version}
        os.execvpe(sys.executable,[sys.executable,"-m","ventilating_ai.node",*sys.argv[1:]],environment)


def process_one(base_url, worker_id, encryption_key, signing_key, ollama_model=None,
                ollama_url="http://127.0.0.1:11434", model_timeout=120, ca_cert=None, long_poll_seconds=3.0,
                allow_simulated_confidential_execution=False, model_quantization="unknown", model_quality_tier="basic"):
    identity = ("node", worker_id, signing_key)
    _, response = request_json(base_url, "POST", "/v1/workers/claim", {"worker_id": worker_id,"wait_seconds":long_poll_seconds},
                               identity=identity, ca_cert=ca_cert)
    task = response.get("task")
    if not task:
        return False
    task_id = task["task_id"]
    try:
        privacy_mode=task.get("privacy_mode","worker-visible")
        if privacy_mode=="confidential":
            if task.get("attestation_simulated"):
                if not allow_simulated_confidential_execution:
                    raise RuntimeError("simulated confidential execution requires explicit worker demo opt-in")
                print(f"[{worker_id}] WARNING: simulated confidential task; no hardware enclave is protecting plaintext",flush=True)
            else:
                raise RuntimeError("no hardware TEE execution provider is integrated; refusing confidential plaintext")
        plaintext = decrypt_worker_envelope(task["envelope"], task_id, worker_id, encryption_key)
        payload = json.loads(plaintext.decode("utf-8"))
        result = run_local_model(payload, ollama_model, ollama_url, model_timeout)
        result_bytes = canonical_json(result)
        encrypted = encrypt_for_client(result_bytes, task_id, load_rsa_public(task["client_public_key"]))
        fields = {
            "task_id": task_id,
            "worker_id": worker_id,
            "result_digest": digest(result_bytes),
            "encrypted_result": encrypted,
            "model_name":str(result.get("model","unknown")),
            "quantization":model_quantization,
            "quality_tier":model_quality_tier,
        }
        signed = {**fields, "signature": b64(signing_key.sign(canonical_json(fields)))}
        request_json(base_url, "POST", f"/v1/tasks/{task_id}/result", signed,
                     identity=identity, ca_cert=ca_cert)
        print(f"[{worker_id}] completed task {task_id} ({result.get('backend')})", flush=True)
    except Exception as exc:
        # Never log prompts, decrypted payloads, model output, keys or raw Ollama errors.
        print(f"[{worker_id}] task {task_id} failed ({type(exc).__name__})", flush=True)
        raise
    return True


def main():
    from . import __version__
    parser = VAIArgumentParser(description=f"VentilatingAI {__version__} worker node")
    add_accessibility_options(parser,low_memory=True)
    parser.add_argument("--version",action="version",version=f"VentilatingAI {__version__}")
    parser.add_argument("--coordinator", help="compatibility seed; prefer --seeds-file")
    parser.add_argument("--coordinator-fingerprint", help="SHA-256 pin for a direct non-local coordinator URL")
    parser.add_argument("--seeds-file", type=Path, help="seed lines: URL COORDINATOR_ID SHA256_FINGERPRINT")
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--data-dir", type=Path, default=Path(".vai/nodes"))
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--idle-cpu-percent-limit",type=float,default=5.0,help="best-effort maximum CPU share while idle (default 5%%)")
    parser.add_argument("--idle-memory-limit-mb",type=float,default=256.0,help="idle RSS ceiling; Worker exits with VAI-5201 if exceeded")
    parser.add_argument("--idle-sleep-after",type=float,default=300.0,help="automatically sleep after this many idle seconds")
    parser.add_argument("--idle-sleep-seconds",type=float,default=15.0,help="automatic sleep interval; must be at most 20s to keep Worker liveness fresh")
    parser.add_argument("--long-poll-seconds", type=float, default=3.0, help="outbound task long-poll duration (0 disables long polling)")
    parser.add_argument("--ollama-model", help="local Ollama model tag; if unavailable, marked placeholder fallback is used")
    parser.add_argument("--model-name",help="self-reported model identity for task admission; defaults to --ollama-model or placeholder-v1")
    parser.add_argument("--model-quantization",default="unknown",help="self-reported quantization label, e.g. Q4_K_M")
    parser.add_argument("--model-quality-tier",choices=("basic","standard","high"),default="basic",help="self-reported quality tier; coordinators can spot-check runtime results")
    parser.add_argument("--auto-update-manifest",help="HTTPS signed update manifest URL; updates are staged and smoke-tested before switching")
    parser.add_argument("--update-public-key",type=Path,help="pinned Ed25519 publisher key for node updates")
    parser.add_argument("--update-check-interval",type=float,default=3600,help="seconds between signed update checks")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model-timeout", type=float, default=120)
    parser.add_argument("--ca-cert", type=Path, help="CA certificate for an HTTPS coordinator")
    parser.add_argument("--governance-public-key",type=Path,help="pinned Ed25519 network-parameter authority key")
    parser.add_argument("--attestation-provider",type=Path,help="trusted local executable that reads a nonce JSON from stdin and writes an attestation proof JSON to stdout")
    parser.add_argument("--allow-simulated-confidential-execution",action="store_true",help="DANGER: explicitly permits unprotected software execution of simulated confidential tasks for demos only")
    parser.add_argument("--dashboard",action="store_true",help="serve a read-only node contribution dashboard on 127.0.0.1")
    parser.add_argument("--dashboard-port",type=int,default=8765)
    parser.add_argument("--once", action="store_true", help="register and process at most one task")
    parser.add_argument("--appeal-report-id",help="submit an appeal for a pending abuse report")
    parser.add_argument("--appeal-statement",help="Worker's appeal statement")
    args = parser.parse_args()
    configure_cli(args)
    install_crash_reporter("worker")
    if args.low_memory:
        apply_worker_low_memory_profile(args)
        print(translate("low_memory_worker",args.lang),flush=True)
    if bool(args.appeal_report_id)!=bool(args.appeal_statement):
        parser.error("--appeal-report-id and --appeal-statement must be used together")
    try:
        idle_policy=IdleResourcePolicy(args.idle_cpu_percent_limit,args.idle_memory_limit_mb,
                                       args.idle_sleep_after,args.idle_sleep_seconds)
    except ValueError as exc:
        parser.error(str(exc))
    _activate_managed_release(args.data_dir/args.worker_id)
    if bool(args.auto_update_manifest)!=bool(args.update_public_key):
        parser.error("--auto-update-manifest and --update-public-key must be used together")
    if args.auto_update_manifest:
        try:
            _check_and_activate_update(args.auto_update_manifest,args.update_public_key,args.data_dir/args.worker_id)
        except Exception as exc:
            print(f"[node] signed update check/install failed; retaining current version ({type(exc).__name__})",flush=True)
    seed_entries = read_seed_entries(args.seeds_file)
    if args.coordinator and args.coordinator.rstrip("/") not in [e.url for e in seed_entries]:
        seed_entries.insert(0,Seed(args.coordinator.rstrip("/"),None,args.coordinator_fingerprint))
    if not seed_entries:
        parser.error("provide --seeds-file or --coordinator")
    seed_urls=[e.url for e in seed_entries]
    seed_by_url={e.url:e for e in seed_entries}
    verified=set()
    def verify_seed(url):
        if url not in verified:
            verify_coordinator_pin(url,seed_by_url[url].fingerprint,args.ca_cert,expected_id=seed_by_url[url].coordinator_id)
            verified.add(url)
    node_dir = args.data_dir / args.worker_id
    signing_key = load_or_create_signing(node_dir)
    if args.appeal_report_id:
        identity=("node",args.worker_id,signing_key)
        for seed in seed_urls:
            try:
                verify_seed(seed)
                _,result=request_json(seed,"POST",f"/v1/workers/{args.worker_id}/appeals",
                                      {"report_id":args.appeal_report_id,"statement":args.appeal_statement},identity=identity,ca_cert=args.ca_cert)
                print(json.dumps(result,indent=2));return
            except ApiClientError as exc:
                if "HTTP 426" in str(exc):
                    raise SystemExit(f"VAI-1426 {translate('protocol_upgrade',args.lang)} ({exc})") from exc
                continue
            except FederationError:
                continue
        raise SystemExit(f"VAI-1503 {translate('coordinator_unreachable',args.lang)}")
    encryption_key = load_or_create_rsa(node_dir)
    signing_key = load_or_create_signing(node_dir)
    device_key = load_or_create_signing(args.data_dir / ".device")
    register = {
        "worker_id": args.worker_id,
        "encryption_public_key": public_pem(encryption_key.public_key()),
        "signing_public_key": public_pem(signing_key.public_key()),
        "device_public_key": public_pem(device_key.public_key()),
    }
    register["proof"] = b64(signing_key.sign(canonical_json(register)))
    register["device_proof"] = b64(device_key.sign(canonical_json({"role":"worker","identity_id":args.worker_id,"device_public_key":register["device_public_key"]})))
    home_seed = None
    for seed in seed_urls:
        try:
            verify_seed(seed)
            _,governance=request_json(seed,"GET","/v1/network/parameters",ca_cert=args.ca_cert)
            try:
                verify_and_store_peer_governance(governance,args.governance_public_key,node_dir)
            except (OSError,ValueError) as exc:
                raise SystemExit(f"VAI-5101 {translate('governance_rejected',args.lang)} {exc}") from exc
            request_json(seed, "POST", "/v1/workers/register", register, ca_cert=args.ca_cert)
            home_seed = seed
            print(f"[{args.worker_id}] {translate('worker_registered',args.lang)} {seed}", flush=True)
            break
        except ApiClientError as exc:
            if "HTTP 426" in str(exc):
                raise SystemExit(f"[{args.worker_id}] VAI-1426 {translate('protocol_upgrade',args.lang)} ({exc})") from exc
            print(f"[{args.worker_id}] VAI-5102 {translate('seed_pin_warning',args.lang)} ({type(exc).__name__}): {seed}", flush=True)
        except FederationError as exc:
            print(f"[{args.worker_id}] VAI-5102 {translate('seed_pin_warning',args.lang)} ({type(exc).__name__}): {seed}", flush=True)
    if home_seed is None:
        raise SystemExit(f"VAI-1503 {translate('coordinator_unreachable',args.lang)}")
    model_profile=validate_profile(args.model_name or args.ollama_model or "placeholder-v1",
                                  args.model_quantization,args.model_quality_tier)
    request_json(home_seed,"POST","/v1/workers/model-profile",
                 {"worker_id":args.worker_id,**model_profile},
                 identity=("node",args.worker_id,signing_key),ca_cert=args.ca_cert)
    print(f"[{args.worker_id}] model profile published: {model_profile['model_name']} / {model_profile['quantization']} / {model_profile['quality_tier']} (self-reported)",flush=True)
    mark_update_healthy(args.data_dir/args.worker_id)
    last_heartbeat = 0.0
    identity = ("node", args.worker_id, signing_key)
    last_attestation=0.0
    last_update_check=time.monotonic()
    seed_cursor = 0
    dashboard_server=None
    idle_since=time.monotonic()
    last_idle_sample=idle_since
    last_idle_cpu=process_cpu_seconds()
    memory_warning_printed=False
    sleep_announced=False
    if args.dashboard:
        from .dashboard import start_dashboard
        def fetch_dashboard_stats():
            verify_seed(home_seed)
            return request_json(home_seed,"GET",f"/v1/workers/{args.worker_id}/stats",identity=identity,ca_cert=args.ca_cert)[1]
        try:
            dashboard_server=start_dashboard(args.dashboard_port,fetch_dashboard_stats)
            print(f"[{args.worker_id}] local dashboard: http://127.0.0.1:{args.dashboard_port}/",flush=True)
        except OSError as exc:
            print(f"[{args.worker_id}] dashboard unavailable ({type(exc).__name__}); worker continues",flush=True)
    try:
        while True:
            now = time.monotonic()
            if args.auto_update_manifest and now-last_update_check>=max(60,args.update_check_interval):
                try:
                    _check_and_activate_update(args.auto_update_manifest,args.update_public_key,args.data_dir/args.worker_id)
                except Exception as exc:
                    print(f"[{args.worker_id}] update check failed; current version retained ({type(exc).__name__})",flush=True)
                last_update_check=now
            if args.attestation_provider and now-last_attestation>=60:
                try:
                    verify_seed(home_seed)
                    attested=refresh_attestation(home_seed,args.worker_id,identity,args.attestation_provider,args.ca_cert)
                    mode="SIMULATED" if attested.get("simulated") else "hardware-claimed"
                    print(f"[{args.worker_id}] attestation refreshed ({mode}, measurement={attested['measurement']})",flush=True)
                except (ApiClientError,FederationError,OSError,ValueError,subprocess.SubprocessError,KeyError):
                    print(f"[{args.worker_id}] attestation refresh failed; confidential task admission may expire",flush=True)
                last_attestation=now
            if now - last_heartbeat >= 5:
                try:
                    request_json(home_seed, "POST", "/v1/workers/heartbeat", {"worker_id": args.worker_id},
                                 identity=identity, ca_cert=args.ca_cert)
                except ApiClientError:
                    for candidate in seed_urls:
                        if candidate == home_seed: continue
                        try:
                            verify_seed(candidate)
                            request_json(candidate, "POST", "/v1/workers/register", register, ca_cert=args.ca_cert)
                            home_seed = candidate
                            print(f"[{args.worker_id}] changed home coordinator to {candidate}", flush=True)
                            break
                        except (ApiClientError,FederationError):
                            continue
                last_heartbeat = now
            worked = False
            for offset in range(len(seed_urls)):
                seed = seed_urls[(seed_cursor + offset) % len(seed_urls)]
                try:
                    verify_seed(seed)
                    worked = process_one(seed, args.worker_id, encryption_key, signing_key,
                                         args.ollama_model, args.ollama_url, args.model_timeout, args.ca_cert,
                                         args.long_poll_seconds,args.allow_simulated_confidential_execution,
                                         args.model_quantization,args.model_quality_tier)
                except ApiClientError as exc:
                    if "HTTP 426" in str(exc):
                        raise SystemExit(f"[{args.worker_id}] VAI-1426 {translate('protocol_upgrade',args.lang)} ({exc})") from exc
                    continue
                except FederationError:
                    continue
                except Exception as exc:
                    # A task/model failure must not terminate the long-lived worker process.
                    print(f"[{args.worker_id}] VAI-5300 {translate('worker_task_failed',args.lang)} ({type(exc).__name__})", flush=True)
                    break
                if worked:
                    seed_cursor = (seed_urls.index(seed) + 1) % len(seed_urls)
                    break
            if args.once:
                break
            if worked:
                idle_since=time.monotonic()
                last_idle_sample=idle_since
                last_idle_cpu=process_cpu_seconds()
                memory_warning_printed=False
                sleep_announced=False
                continue
            sampled_at=time.monotonic()
            sampled_cpu=process_cpu_seconds()
            wall_delta=sampled_at-last_idle_sample
            cpu_delta=max(0.0,sampled_cpu-last_idle_cpu)
            throttle=idle_policy.cpu_throttle_seconds(cpu_delta,wall_delta)
            rss=resident_memory_bytes()
            if idle_policy.over_memory_limit(rss):
                rss_mb=rss/(1024*1024)
                print(f"[{args.worker_id}] VAI-5201 {translate('idle_memory_exceeded',args.lang)} ({rss_mb:.1f}/{args.idle_memory_limit_mb:.1f} MiB)",flush=True)
                break
            if rss is not None and not memory_warning_printed:
                print(f"[{args.worker_id}] {translate('rss_status',args.lang,rss=rss/(1024*1024),limit=args.idle_memory_limit_mb)}",flush=True)
                memory_warning_printed=True
            idle_duration=sampled_at-idle_since
            if idle_policy.auto_sleep_due(idle_duration):
                sleep_for=idle_policy.sleep_seconds
                if not sleep_announced:
                    print(f"[{args.worker_id}] VAI-5202 {translate('idle_sleep',args.lang)} ({idle_duration:.0f}s/{sleep_for:.0f}s)",flush=True)
                    sleep_announced=True
            else:
                sleep_for=max(0.05,args.poll_interval,throttle)
            last_idle_sample=sampled_at
            last_idle_cpu=sampled_cpu
            time.sleep(sleep_for)
    except KeyboardInterrupt:
        print(f"[{args.worker_id}] {translate('worker_stopping',args.lang)}", flush=True)
    except ApiClientError as exc:
        raise SystemExit(f"[{args.worker_id}] coordinator error: {exc}") from exc
    except (OSError,ValueError) as exc:
        raise SystemExit(f"[{args.worker_id}] VAI-1200 {translate('state_error',args.lang)} {exc}") from exc
    finally:
        if dashboard_server:
            dashboard_server.shutdown()
            dashboard_server.server_close()


if __name__ == "__main__":
    main()
