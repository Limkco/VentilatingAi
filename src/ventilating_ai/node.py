"""Worker node: signed registration/requests and pluggable local-model inference."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .crypto import (
    b64, canonical_json, decrypt_worker_envelope, digest, encrypt_for_client,
    load_or_create_rsa, load_or_create_signing, load_rsa_public, public_pem,
)
from .http_client import ApiClientError, request_json
from .model_adapter import run_local_model
from .federation import read_seeds


def process_one(base_url, worker_id, encryption_key, signing_key, ollama_model=None,
                ollama_url="http://127.0.0.1:11434", model_timeout=120, ca_cert=None):
    identity = ("node", worker_id, signing_key)
    _, response = request_json(base_url, "POST", "/v1/workers/claim", {"worker_id": worker_id},
                               identity=identity, ca_cert=ca_cert)
    task = response.get("task")
    if not task:
        return False
    task_id = task["task_id"]
    try:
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
    parser = argparse.ArgumentParser(description="VentilatingAI worker node")
    parser.add_argument("--coordinator", help="compatibility seed; prefer --seeds-file")
    parser.add_argument("--seeds-file", type=Path, help="text file containing one coordinator URL per line")
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--data-dir", type=Path, default=Path(".vai/nodes"))
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--ollama-model", help="local Ollama model tag; if unavailable, marked placeholder fallback is used")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model-timeout", type=float, default=120)
    parser.add_argument("--ca-cert", type=Path, help="CA certificate for an HTTPS coordinator")
    parser.add_argument("--once", action="store_true", help="register and process at most one task")
    args = parser.parse_args()
    seed_urls = read_seeds(args.seeds_file)
    if args.coordinator and args.coordinator.rstrip("/") not in seed_urls:
        seed_urls.insert(0, args.coordinator.rstrip("/"))
    if not seed_urls:
        parser.error("provide --seeds-file or --coordinator")
    node_dir = args.data_dir / args.worker_id
    encryption_key = load_or_create_rsa(node_dir)
    signing_key = load_or_create_signing(node_dir)
    register = {
        "worker_id": args.worker_id,
        "encryption_public_key": public_pem(encryption_key.public_key()),
        "signing_public_key": public_pem(signing_key.public_key()),
    }
    register["proof"] = b64(signing_key.sign(canonical_json(register)))
    home_seed = None
    for seed in seed_urls:
        try:
            request_json(seed, "POST", "/v1/workers/register", register, ca_cert=args.ca_cert)
            home_seed = seed
            print(f"[{args.worker_id}] registered at home coordinator {seed}", flush=True)
            break
        except ApiClientError as exc:
            print(f"[{args.worker_id}] seed unavailable ({type(exc).__name__}); trying next: {seed}", flush=True)
    if home_seed is None:
        raise SystemExit("No seed coordinator accepted node registration")
    last_heartbeat = 0.0
    identity = ("node", args.worker_id, signing_key)
    seed_cursor = 0
    try:
        while True:
            now = time.monotonic()
            if now - last_heartbeat >= 5:
                try:
                    request_json(home_seed, "POST", "/v1/workers/heartbeat", {"worker_id": args.worker_id},
                                 identity=identity, ca_cert=args.ca_cert)
                except ApiClientError:
                    for candidate in seed_urls:
                        if candidate == home_seed: continue
                        try:
                            request_json(candidate, "POST", "/v1/workers/register", register, ca_cert=args.ca_cert)
                            home_seed = candidate
                            print(f"[{args.worker_id}] changed home coordinator to {candidate}", flush=True)
                            break
                        except ApiClientError:
                            continue
                last_heartbeat = now
            worked = False
            for offset in range(len(seed_urls)):
                seed = seed_urls[(seed_cursor + offset) % len(seed_urls)]
                try:
                    worked = process_one(seed, args.worker_id, encryption_key, signing_key,
                                         args.ollama_model, args.ollama_url, args.model_timeout, args.ca_cert)
                except ApiClientError:
                    continue
                if worked:
                    seed_cursor = (seed_urls.index(seed) + 1) % len(seed_urls)
                    break
            if args.once:
                break
            if not worked:
                time.sleep(max(0.05, args.poll_interval))
    except KeyboardInterrupt:
        print(f"[{args.worker_id}] stopping", flush=True)
    except ApiClientError as exc:
        raise SystemExit(f"[{args.worker_id}] coordinator error: {exc}") from exc


if __name__ == "__main__":
    main()
