"""Worker node: register, heartbeat, claim encrypted tasks, run placeholder inference, sign result."""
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


def execute_placeholder(payload: dict) -> dict:
    """Deterministic demo-only inference. Replace with a sandboxed model runtime."""
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("task payload must contain a string 'prompt'")
    # Stable by design so independent audit executions can compare result digests.
    return {"answer": f"占位推理结果：{prompt}", "model": "placeholder-v1"}


def process_one(base_url, worker_id, encryption_key, signing_key):
    _, response = request_json(base_url, "POST", "/v1/workers/claim", {"worker_id": worker_id})
    task = response.get("task")
    if not task:
        return False
    task_id = task["task_id"]
    try:
        plaintext = decrypt_worker_envelope(task["envelope"], task_id, worker_id, encryption_key)
        payload = json.loads(plaintext.decode("utf-8"))
        result = execute_placeholder(payload)
        result_bytes = canonical_json(result)
        encrypted = encrypt_for_client(result_bytes, task_id, load_rsa_public(task["client_public_key"]))
        fields = {
            "task_id": task_id,
            "worker_id": worker_id,
            "result_digest": digest(result_bytes),
            "encrypted_result": encrypted,
        }
        signed = {**fields, "signature": b64(signing_key.sign(canonical_json(fields)))}
        request_json(base_url, "POST", f"/v1/tasks/{task_id}/result", signed)
        print(f"[{worker_id}] completed task {task_id}", flush=True)
    except Exception as exc:
        # Do not log prompts, decrypted payloads, result content or key material.
        print(f"[{worker_id}] task {task_id} failed ({type(exc).__name__})", flush=True)
        raise
    return True


def main():
    parser = argparse.ArgumentParser(description="VentilatingAI worker node")
    parser.add_argument("--coordinator", default="http://127.0.0.1:8787")
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--data-dir", type=Path, default=Path(".vai/nodes"))
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--once", action="store_true", help="register and process at most one task")
    args = parser.parse_args()
    node_dir = args.data_dir / args.worker_id
    encryption_key = load_or_create_rsa(node_dir)
    signing_key = load_or_create_signing(node_dir)
    register = {
        "worker_id": args.worker_id,
        "encryption_public_key": public_pem(encryption_key.public_key()),
        "signing_public_key": public_pem(signing_key.public_key()),
    }
    request_json(args.coordinator, "POST", "/v1/workers/register", register)
    print(f"[{args.worker_id}] registered", flush=True)
    last_heartbeat = 0.0
    try:
        while True:
            now = time.monotonic()
            if now - last_heartbeat >= 5:
                request_json(args.coordinator, "POST", "/v1/workers/heartbeat", {"worker_id": args.worker_id})
                last_heartbeat = now
            worked = process_one(args.coordinator, args.worker_id, encryption_key, signing_key)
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
