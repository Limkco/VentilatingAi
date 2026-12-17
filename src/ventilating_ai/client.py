"""Owner CLI with proof-of-possession registration and signed requests."""
from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature

from .crypto import (
    b64, canonical_json, decrypt_client_result, digest, encrypt_for_worker,
    load_ed25519_public, load_or_create_rsa, load_or_create_signing,
    load_rsa_public, public_pem, unb64,
)
from .http_client import ApiClientError, request_json
from .federation import FederationError, Seed, read_seed_entries, verify_coordinator_pin
from .privacy import chunk_text, partition_worker_groups, redact_sensitive, restore_sensitive
from .chunk_merge import merge_chunk_results
from .offline_queue import OfflineQueue
from .plugins import install_plugin, list_plugins, remove_plugin, render_plugin_template
from .privacy_audit import PrivacyAuditLog
from .governance import verify_and_store_peer_governance
from .privacy_export import export_and_delete_user_data
from .error_codes import error_code_for_status
from .cli import VAIArgumentParser,add_accessibility_options,apply_client_low_memory_profile,configure_cli
from .i18n import translate
from .telemetry import TelemetrySettings,default_telemetry_path,install_crash_reporter


def coordinator_entries(args):
    entries=read_seed_entries(args.seeds_file)
    primary=args.coordinator.rstrip("/") if args.coordinator else None
    if primary:
        pinned=next((e for e in entries if e.url==primary),None)
        entries=[e for e in entries if e.url!=primary]
        entries.insert(0,pinned or Seed(primary,None,args.coordinator_fingerprint))
    return entries


def verify_seed(args, entry):
    cache=getattr(args,"_verified_coordinators",set())
    if entry.url not in cache:
        verify_coordinator_pin(entry.url,entry.fingerprint,args.ca_cert,expected_id=entry.coordinator_id)
        cache.add(entry.url)
        args._verified_coordinators=cache
    return entry.url


def client_context(args, owner):
    state_dir = args.state_dir / owner
    encryption_key = load_or_create_rsa(state_dir)
    signing_key = load_or_create_signing(state_dir)
    device_key = load_or_create_signing(args.state_dir / ".device")
    registration = {
        "owner_id": owner,
        "encryption_public_key": public_pem(encryption_key.public_key()),
        "signing_public_key": public_pem(signing_key.public_key()),
        "device_public_key": public_pem(device_key.public_key()),
    }
    registration["proof"] = b64(signing_key.sign(canonical_json(registration)))
    registration["device_proof"] = b64(device_key.sign(canonical_json({"role":"client","identity_id":owner,"device_public_key":registration["device_public_key"]})))
    registered = 0
    for entry in coordinator_entries(args):
        try:
            url=verify_seed(args,entry)
            _,governance=request_json(url,"GET","/v1/network/parameters",ca_cert=args.ca_cert)
            try:
                verify_and_store_peer_governance(governance,args.governance_public_key,state_dir)
            except (ValueError,OSError) as exc:
                raise SystemExit(f"VAI-5101 Coordinator network governance rejected: {exc}") from exc
            request_json(url, "POST", "/v1/clients/register", registration, ca_cert=args.ca_cert)
            registered += 1
        except ApiClientError as exc:
            if "HTTP 426" in str(exc):
                raise SystemExit(friendly_api_error(exc,args.lang)) from exc
            continue
        except FederationError:
            continue
    if not registered and not getattr(args,"_allow_offline",False):
        raise SystemExit("VAI-1503 No seed coordinator is reachable for client registration; check seed URLs, network, TLS, and coordinator health")
    return encryption_key, signing_key, ("client", owner, signing_key)


def request_any(args, method, path, payload, identity):
    last_error = None
    for entry in coordinator_entries(args):
        try:
            url=verify_seed(args,entry)
            _, result = request_json(url, method, path, payload, identity=identity, ca_cert=args.ca_cert)
            return url, result
        except ApiClientError as exc:
            if "HTTP 426" in str(exc):
                raise
            last_error = exc
        except FederationError as exc:
            last_error = exc
    raise last_error or ApiClientError("VAI-1503 no coordinator seeds configured")


def friendly_api_error(exc,language="en"):
    text=str(exc)
    lowered=text.lower()
    if any(marker in lowered for marker in ("fingerprint mismatch","pin mismatch","pinned public-key fingerprint")):
        return "VAI-5102 "+translate("pin_failed",language)
    if "urlopen" in lowered or "connection" in lowered or "timed out" in lowered or "vai-1503" in lowered:
        return "VAI-1503 "+translate("coordinator_unreachable",language)
    if isinstance(exc,FederationError):
        return f"VAI-1502 {translate('peer_error',language)}"
    import re
    match=re.search(r"HTTP ([0-9]{3})",text)
    if not match:
        return text
    status=int(match.group(1))
    keys={400:"invalid_request",401:"auth_failed",402:"points_insufficient",403:"permission_denied",
          404:"not_found",410:"expired",413:"payload_large",422:"privacy_unsupported",
          426:"protocol_upgrade",429:"rate_limited",500:"server_error",502:"coordinator_unreachable",
          503:"coordinator_unreachable",504:"coordinator_unreachable"}
    if status==409:
        key="no_eligible_workers" if any(marker in lowered for marker in ("capacity","eligible","attestation","distinct devices","network addresses")) else "request_conflict"
    else:
        key=keys.get(status)
    if key:
        return f"{error_code_for_status(status)} {translate(key,language)}"
    return text


def get_status(args, task_id, owner, identity):
    return request_any(args, "GET", f"/v1/tasks/{quote(task_id)}?owner={quote(owner)}", None, identity)


def _restore_result(value, mapping):
    if isinstance(value, str):
        return restore_sensitive(value, mapping)
    if isinstance(value, list):
        return [_restore_result(item, mapping) for item in value]
    if isinstance(value, dict):
        return {key: _restore_result(item, mapping) for key, item in value.items()}
    return value


def _submit_and_wait(args, encryption_key, signing_key, identity, prompt, chunk_number, chunk_count, base_url, workers):
    task_id = str(uuid.uuid4())
    plaintext = canonical_json({"prompt": prompt, "chunk_index": chunk_number, "chunk_count": chunk_count})
    envelopes = {}
    worker_keys = {}
    for worker in workers:
        worker_id = worker["worker_id"]
        worker_keys[worker_id] = worker["signing_public_key"]
        envelopes[worker_id] = encrypt_for_worker(
            plaintext, task_id, worker_id, load_rsa_public(worker["encryption_public_key"])
        )
    task = {
        "task_id": task_id,
        "owner_id": args.owner,
        "client_public_key": public_pem(encryption_key.public_key()),
        "client_signing_public_key": public_pem(signing_key.public_key()),
        "privacy_mode": args.privacy_mode,
        "min_model_quality":args.min_model_quality,
        "envelopes": envelopes,
    }
    task["signature"] = b64(signing_key.sign(canonical_json(task)))
    _, accepted = request_json(base_url, "POST", "/v1/tasks", task,
                               identity=identity, ca_cert=args.ca_cert)
    accepted["task_id"]=task_id
    profile_by_id={worker["worker_id"]:worker for worker in workers}
    PrivacyAuditLog(args.state_dir/args.owner).append_task(
        task_id,[{"worker_id":wid,"model_name":profile_by_id.get(wid,{}).get("model_name","unknown"),
                  "quantization":profile_by_id.get(wid,{}).get("model_quantization","unknown"),
                  "quality_tier":profile_by_id.get(wid,{}).get("model_quality_tier","unknown")}
                 for wid in accepted.get("assigned_workers",[])],
        args.privacy_mode,bool(getattr(args,"_prompt_redacted",False)),args.min_model_quality)
    print(translate("task_progress",args.lang,current=chunk_number,total=chunk_count,task_id=task_id))
    print(translate("task_assigned",args.lang,workers=', '.join(accepted['assigned_workers']),audit=accepted['audit_required'],fee=accepted['fee']))
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            status_url, status = get_status(args, task_id, args.owner, identity)
        except ApiClientError as exc:
            if "HTTP 426" in str(exc):
                raise
            time.sleep(args.poll_interval)
            continue
        except FederationError:
            time.sleep(args.poll_interval)
            continue
        if status["status"] == "complete":
            result_record = status["result"]
            signer_id = result_record["worker_id"]
            if signer_id not in worker_keys:
                raise SystemExit("Result signer was not among the advertised workers")
            signed_keys=("task_id","worker_id","result_digest","encrypted_result")
            signed_keys+=tuple(key for key in ("model_name","quantization","quality_tier") if key in result_record)
            signed_fields = {k: result_record[k] for k in signed_keys}
            try:
                load_ed25519_public(worker_keys[signer_id]).verify(unb64(result_record["signature"]), canonical_json(signed_fields))
            except (InvalidSignature, ValueError) as exc:
                raise SystemExit(f"Worker signature verification failed: {exc}") from exc
            result_bytes = decrypt_client_result(result_record["encrypted_result"], task_id, encryption_key)
            if digest(result_bytes) != result_record["result_digest"]:
                raise SystemExit("Result plaintext digest does not match signed digest")
            result = json.loads(result_bytes.decode("utf-8"))
            if status.get("settlement_pending"):
                accepted["settlement_pending"]=True
                accepted["recovered_by"]=status.get("recovered_by")
            request_json(status_url, "POST", f"/v1/tasks/{quote(task_id)}/ack", {"owner_id": args.owner},
                         identity=identity, ca_cert=args.ca_cert)
            return result, accepted
        if status["status"] in ("rejected", "failed", "expired"):
            raise SystemExit(f"Task {status['status']}: {status.get('error') or 'no result accepted'}")
        time.sleep(args.poll_interval)
    raise SystemExit(f"Timed out waiting for task {task_id}; inspect it with the status command")


def resolve_task_prompt(args):
    """Build one of the supported task templates without changing input data."""
    template=getattr(args,"template",None)
    text=getattr(args,"text",None)
    prompt=getattr(args,"prompt",None)
    if template:
        if not text or prompt:
            raise ValueError("a template requires --text and cannot be combined with --prompt")
        if template=="translate":
            language=getattr(args,"target_language","English") or "English"
            return f"Translate the following text into {language}. Preserve meaning and tone. Return only the translation.\n\n{text}"
        if template=="summarize":
            return f"Summarize the following text in a concise, faithful way. Keep key facts and decisions; do not invent details.\n\n{text}"
        if template=="explain-code":
            return f"Explain the following code in clear, beginner-friendly Chinese. Describe its purpose, important steps, inputs, outputs, and notable risks. Do not execute it.\n\n{text}"
        return render_plugin_template(args.state_dir/"plugins",template,text,
                                      getattr(args,"target_language","English") or "English")
    if not prompt or text:
        raise ValueError("provide --prompt, or select --template and provide --text")
    return prompt


def _queue_item(args):
    return {"prompt":args.prompt,"privacy_mode":args.privacy_mode,"chunk_size":args.chunk_size,
            "redact_sensitive":args.redact_sensitive,"min_model_quality":args.min_model_quality,"timeout":args.timeout,
            "merge_local_model":args.merge_local_model,"merge_ollama_url":args.merge_ollama_url,
            "merge_timeout":args.merge_timeout,"poll_interval":args.poll_interval}


def command_ask(args, encryption_key, signing_key, identity):
    original = args.prompt
    masked, mapping = redact_sensitive(original) if args.redact_sensitive else (original, {})
    if args.chunk_size < 1:
        raise SystemExit("--chunk-size must be a positive integer")
    chunks = chunk_text(masked, args.chunk_size)
    if len(chunks) > 1:
        print(translate("chunking",args.lang,count=len(chunks)))
    base_url = None
    worker_directory = []
    for entry in coordinator_entries(args):
        try:
            candidate_url=verify_seed(args,entry)
            worker_directory = request_json(candidate_url,"GET","/v1/workers",identity=identity,ca_cert=args.ca_cert)[1]["workers"]
            base_url=candidate_url
            break
        except (ApiClientError,FederationError):
            continue
    if base_url is None:
        if getattr(args,"_skip_outbox",False):
            raise SystemExit("Offline queue remains pending: no coordinator seed is reachable")
        outbox=OfflineQueue(args.state_dir/args.owner)
        outbox.enqueue(_queue_item(args))
        print(f"Coordinator offline; prompt encrypted and queued at {outbox.queue_path}. It will retry automatically on the next ask when a seed is reachable.")
        return
    if not getattr(args,"_skip_outbox",False):
        import copy
        outbox=OfflineQueue(args.state_dir/args.owner)
        uncertain=sum(1 for _,item in outbox.pending() if item.get("delivery_state")=="attempting")
        if uncertain:
            print(f"{uncertain} queued item(s) have an uncertain prior delivery; they will not be replayed automatically. Check task status before manually retrying.")
        while outbox.ready():
            index,item=outbox.ready()[0]
            queued=copy.copy(args)
            for key,value in item.items():
                setattr(queued,key,value)
            queued._skip_outbox=True
            queued._outbox_claim=(outbox,index)
            try:
                command_ask(queued,encryption_key,signing_key,identity)
            except SystemExit:
                if getattr(queued,"_outbox_attempted",False):
                    print("Queued ask may have been submitted; item retained as uncertain and will not be auto-replayed. Check task status before any manual retry.")
                else:
                    print("Offline outbox retry paused before submission; queued prompt retained for the next invocation.")
                break
            else:
                outbox.remove(index)
                print(f"Sent and removed one queued prompt; {len(outbox.ready())} ready item(s) remain.")
    try:
        # Reserve disjoint worker groups before transmitting any chunk. A Worker is never
        # given two fragments from the same request, even when an operator has few nodes.
        worker_groups=partition_worker_groups(worker_directory,len(chunks),replicas=3)
    except ValueError as exc:
        raise SystemExit(f"Privacy-preserving chunk dispatch failed: {exc}; no task data was sent") from exc
    if mapping:
        print(translate("redaction",args.lang,count=len(mapping)))
    results = []
    assigned = set()
    args._prompt_redacted=bool(mapping)
    claim=getattr(args,"_outbox_claim",None)
    if claim:
        claim[0].mark_attempting(claim[1])
        args._outbox_attempted=True
        args._outbox_claim=None
    for index, chunk in enumerate(chunks, 1):
        result, accepted = _submit_and_wait(args, encryption_key, signing_key, identity,
                                            chunk, index, len(chunks), base_url, worker_groups[index-1])
        results.append(_restore_result(result, mapping))
        if accepted.get("settlement_pending"):
            print(translate("recovered_replica",args.lang))
        assigned.update(accepted.get("assigned_workers", []))
    if len(results)==1:
        final_result=results[0]
    else:
        merged=merge_chunk_results(results,local_model=args.merge_local_model,
                                   local_model_url=args.merge_ollama_url,timeout=args.merge_timeout)
        final_result={"merged":merged,"chunks":results,"chunk_count":len(results)}
        print(translate("chunk_merge",args.lang,method=merged['merge_method']))
        if merged.get("merge_fallback"):
            print(translate("merge_fallback",args.lang))
    print(translate("result_label",args.lang))
    print(json.dumps(final_result, ensure_ascii=False, indent=2))
    print(translate("signature_verified",args.lang))
    try:
        _, balance = request_any(args,"GET",f"/v1/accounts/{quote(args.owner)}/balance",None,identity)
        print(translate("balance_label",args.lang,balance=balance['balance']))
        reps={}
        for entry in coordinator_entries(args):
            try:
                url=verify_seed(args,entry)
                listed=request_json(url,"GET","/v1/workers",identity=identity,ca_cert=args.ca_cert)[1]["workers"]
                reps.update({w["worker_id"]:w["reputation"] for w in listed})
            except (ApiClientError,FederationError):
                continue
        print(translate("reputation_label",args.lang,values=', '.join(f"{wid}={reps.get(wid,'pending sync')}" for wid in sorted(assigned))))
    except (ApiClientError,FederationError):
        print(translate("balance_unavailable",args.lang))


def main():
    from . import __version__
    parser = VAIArgumentParser(description="VentilatingAI owner client")
    add_accessibility_options(parser,low_memory=True)
    parser.add_argument("--version",action="version",version=f"VentilatingAI {__version__}")
    parser.add_argument("--coordinator", default="http://127.0.0.1:8787")
    parser.add_argument("--coordinator-fingerprint", help="SHA-256 pin when --coordinator is not in the seed file")
    parser.add_argument("--seeds-file", type=Path, help="seed lines: URL COORDINATOR_ID SHA256_FINGERPRINT")
    parser.add_argument("--state-dir", type=Path, default=Path(".vai/clients"))
    parser.add_argument("--ca-cert", type=Path, help="CA certificate for an HTTPS coordinator")
    parser.add_argument("--governance-public-key",type=Path,help="pinned Ed25519 network-parameter authority key")
    sub = parser.add_subparsers(dest="command", required=True)

    grant = sub.add_parser("grant-demo", help="request development-only demo points")
    grant.add_argument("--owner", default="alice")
    grant.add_argument("--amount", type=int, default=10)

    balance = sub.add_parser("balance", help="show local MVP point balance")
    balance.add_argument("--owner", default="alice")

    sub.add_parser("workers", help="list local and federated workers")
    worker_balance=sub.add_parser("worker-balance",help="show this Worker identity's earned points and reputation")
    worker_balance.add_argument("--worker-id",required=True)
    worker_balance.add_argument("--owner",default="alice",help="client identity used to read the public Worker profile")

    ask = sub.add_parser("ask", help="submit one encrypted text question")
    ask.add_argument("--owner", default="alice")
    ask.add_argument("--prompt",help="free-form request; mutually exclusive with --template")
    ask.add_argument("--template",help="built-in template or signed plugin template plugin-id/template-name")
    ask.add_argument("--text",help="input text or code for a task template")
    ask.add_argument("--target-language",default="English",help="translation target language (default: English)")
    ask.add_argument("--privacy-mode", choices=("worker-visible", "tee", "confidential"), required=True,
                     help="must be explicit; tee is rejected, confidential requires fresh trusted attestation and currently fails before Worker decryption without a TEE runtime")
    ask.add_argument("--min-model-quality",choices=("basic","standard","high"),default="basic",help="require a self-reported Worker model tier")
    ask.add_argument("--timeout", type=float, default=600)
    ask.add_argument("--chunk-size", type=int, default=4000, help="split long prompts into client-side pieces of at most this many characters")
    ask.add_argument("--redact-sensitive", action="store_true", help="mask common email/phone/ID/card/address/secret patterns locally; heuristics can miss sensitive data")
    ask.add_argument("--merge-local-model",help="optional local Ollama model for chunk synthesis; requests are restricted to loopback")
    ask.add_argument("--merge-ollama-url",default="http://127.0.0.1:11434",help="loopback Ollama URL for local-only chunk synthesis")
    ask.add_argument("--merge-timeout",type=float,default=120)
    ask.add_argument("--poll-interval", type=float, default=0.4)

    status = sub.add_parser("status", help="show task status")
    status.add_argument("task_id")
    status.add_argument("--owner", default="alice")

    takeover=sub.add_parser("takeover",help="manually resume an unfinished task at a pinned replica after origin failure")
    takeover.add_argument("task_id")
    takeover.add_argument("--owner",default="alice")

    plugin=sub.add_parser("plugin",help="manage signed declarative task-template plugins")
    plugin_sub=plugin.add_subparsers(dest="plugin_action",required=True)
    plugin_install=plugin_sub.add_parser("install",help="verify and install a signed template manifest")
    plugin_install.add_argument("manifest",type=Path)
    plugin_install.add_argument("--trusted-key",type=Path,required=True,help="out-of-band trusted Ed25519 publisher public key")
    plugin_sub.add_parser("list",help="list installed signed plugins")
    plugin_remove=plugin_sub.add_parser("remove",help="remove an installed template plugin")
    plugin_remove.add_argument("plugin_id")

    export_data=sub.add_parser("export-and-delete",help="export all local data for an owner, then delete its local identity, audit history, and state")
    export_data.add_argument("--owner",default="alice")
    export_data.add_argument("--output",type=Path,help="destination ZIP (default: ./vai-export-<owner>.zip)")

    audit=sub.add_parser("audit",help="query or delete the local privacy audit history")
    audit_sub=audit.add_subparsers(dest="audit_action",required=True)
    audit_list=audit_sub.add_parser("list",help="show task IDs, assigned Workers, model tiers, and privacy flags")
    audit_list.add_argument("--owner",default="alice")
    audit_delete=audit_sub.add_parser("delete",help="delete the local privacy audit history")
    audit_delete.add_argument("--owner",default="alice")

    report=sub.add_parser("report",help="report a completed Worker result for coordinator review")
    report.add_argument("task_id")
    report.add_argument("--worker-id",required=True)
    report.add_argument("--reason",choices=("incorrect_result","unsafe_output","policy_violation","other"),required=True)
    report.add_argument("--details",default="")
    report.add_argument("--owner",default="alice")

    telemetry=sub.add_parser("telemetry",help="manage explicit anonymous crash-telemetry opt-in")
    telemetry_sub=telemetry.add_subparsers(dest="telemetry_action",required=True)
    telemetry_sub.add_parser("status",help="show whether crash telemetry is enabled")
    telemetry_enable=telemetry_sub.add_parser("enable",help="opt in and configure an HTTPS crash-report receiver")
    telemetry_enable.add_argument("--endpoint",required=True)
    telemetry_sub.add_parser("disable",help="turn off crash reporting immediately")

    args = parser.parse_args()
    configure_cli(args)
    try:
        if args.command=="telemetry":
            settings=TelemetrySettings(default_telemetry_path())
            if args.telemetry_action=="enable":
                try:
                    settings.enable(args.endpoint)
                except ValueError as exc:
                    raise SystemExit(f"VAI-1100 {translate('invalid_request',args.lang)} {exc}") from exc
                print(translate("telemetry_enabled",args.lang))
            elif args.telemetry_action=="disable":
                settings.disable()
                print(translate("telemetry_disabled_now",args.lang))
            else:
                print(translate("telemetry_enabled" if settings.load()["enabled"] else "telemetry_disabled",args.lang))
            return
        install_crash_reporter("client")
        if args.low_memory and args.command=="ask":
            apply_client_low_memory_profile(args)
            print(translate("low_memory_client",args.lang))
        if args.command=="plugin":
            registry=args.state_dir/"plugins"
            if args.plugin_action=="install":
                result=install_plugin(args.manifest,args.trusted_key,registry)
                print(json.dumps({"installed":result["plugin_id"],"version":result["version"],"templates":[t["name"] for t in result["templates"]]},indent=2))
            elif args.plugin_action=="list":
                print(json.dumps(list_plugins(registry),ensure_ascii=False,indent=2))
            elif args.plugin_action=="remove":
                print(json.dumps({"removed":remove_plugin(registry,args.plugin_id)}))
            return
        owner = getattr(args, "owner", "alice")
        if args.command=="export-and-delete":
            destination=args.output or Path(f"vai-export-{owner}.zip")
            try:
                result=export_and_delete_user_data(args.state_dir,owner,destination)
            except (OSError,ValueError) as exc:
                raise SystemExit(f"VAI-1200 {translate('state_error',args.lang)} {exc}") from exc
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return
        if args.command=="audit":
            audit_log=PrivacyAuditLog(args.state_dir/owner)
            if args.audit_action=="list":
                print(json.dumps(audit_log.read(),ensure_ascii=False,indent=2))
            else:
                print(json.dumps({"deleted":audit_log.delete_all()}))
            return
        args._allow_offline=(args.command=="ask")
        encryption_key, signing_key, identity = client_context(args, owner)
        if args.command == "grant-demo":
            _, result = request_any(args, "POST", "/v1/dev/grant", {"account_id": owner, "amount": args.amount}, identity)
            print(json.dumps(result, indent=2))
        elif args.command=="report":
            payload={"owner_id":owner,"worker_id":args.worker_id,"reason_code":args.reason,"details":args.details}
            _,result=request_any(args,"POST",f"/v1/tasks/{quote(args.task_id)}/report",payload,identity)
            print(json.dumps(result,ensure_ascii=False,indent=2))
        elif args.command == "balance":
            _, result = request_any(args, "GET", f"/v1/accounts/{quote(owner)}/balance", None, identity)
            print(json.dumps(result, indent=2))
        elif args.command == "workers":
            _, result = request_any(args, "GET", "/v1/workers", None, identity)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "worker-balance":
            _, result=request_any(args,"GET",f"/v1/workers/{quote(args.worker_id)}/balance",None,identity)
            print(json.dumps(result,indent=2))
        elif args.command == "ask":
            try:
                args.prompt=resolve_task_prompt(args)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            command_ask(args, encryption_key, signing_key, identity)
        elif args.command == "takeover":
            _,result=request_any(args,"POST",f"/v1/tasks/{quote(args.task_id)}/takeover",{"owner_id":owner},identity)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            if result.get("settlement_pending"):
                print("Takeover only resumes execution; it does not settle/refund points or reputation.")
        elif args.command == "status":
            _, status = get_status(args, args.task_id, owner, identity)
            print(json.dumps(status, ensure_ascii=False, indent=2))
    except (ApiClientError,FederationError) as exc:
        raise SystemExit(friendly_api_error(exc,args.lang)) from exc
    except (OSError,ValueError) as exc:
        raise SystemExit(f"VAI-1200 {translate('state_error',args.lang)} {exc}") from exc


if __name__ == "__main__":
    main()
