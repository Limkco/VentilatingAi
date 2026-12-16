"""Owner CLI: fund demo account, submit encrypted text tasks, verify/decrypt results."""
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


def get_status(base_url, task_id, owner):
    return request_json(base_url, "GET", f"/v1/tasks/{quote(task_id)}?owner={quote(owner)}")[1]


def command_ask(args):
    base_url = args.coordinator
    state_dir = args.state_dir / args.owner
    encryption_key = load_or_create_rsa(state_dir)
    signing_key = load_or_create_signing(state_dir)
    workers = request_json(base_url, "GET", "/v1/workers")[1]["workers"]
    if not workers:
        raise SystemExit("No online workers are registered. Start the three node processes first.")
    task_id = str(uuid.uuid4())
    plaintext = canonical_json({"prompt": args.prompt})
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
        "envelopes": envelopes,
    }
    task["signature"] = b64(signing_key.sign(canonical_json(task)))
    try:
        _, accepted = request_json(base_url, "POST", "/v1/tasks", task)
    except ApiClientError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Task: {task_id}")
    print(f"Assigned: {', '.join(accepted['assigned_workers'])}; audit={accepted['audit_required']}; escrow={accepted['fee']} point(s)")
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        status = get_status(base_url, task_id, args.owner)
        if status["status"] == "complete":
            result_record = status["result"]
            signer_id = result_record["worker_id"]
            if signer_id not in worker_keys:
                raise SystemExit("Result signer was not among the advertised workers")
            signed_fields = {k: result_record[k] for k in ("task_id", "worker_id", "result_digest", "encrypted_result")}
            try:
                load_ed25519_public(worker_keys[signer_id]).verify(unb64(result_record["signature"]), canonical_json(signed_fields))
            except (InvalidSignature, ValueError) as exc:
                raise SystemExit(f"Worker signature verification failed: {exc}") from exc
            result_bytes = decrypt_client_result(result_record["encrypted_result"], task_id, encryption_key)
            if digest(result_bytes) != result_record["result_digest"]:
                raise SystemExit("Result plaintext digest does not match signed digest")
            result = json.loads(result_bytes.decode("utf-8"))
            request_json(base_url, "POST", f"/v1/tasks/{quote(task_id)}/ack", {"owner_id": args.owner})
            print("Result:")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            print("Signature: verified; result decrypted locally")
            return
        if status["status"] in ("rejected", "failed"):
            raise SystemExit(f"Task {status['status']}: {status.get('error') or 'no result accepted'}")
        time.sleep(args.poll_interval)
    raise SystemExit(f"Timed out waiting for task {task_id}; inspect it with the status command")


def main():
    parser = argparse.ArgumentParser(description="VentilatingAI owner client")
    parser.add_argument("--coordinator", default="http://127.0.0.1:8787")
    parser.add_argument("--state-dir", type=Path, default=Path(".vai/clients"))
    sub = parser.add_subparsers(dest="command", required=True)

    grant = sub.add_parser("grant-demo", help="request development-only demo points")
    grant.add_argument("--owner", default="alice")
    grant.add_argument("--amount", type=int, default=10)

    balance = sub.add_parser("balance", help="show local MVP point balance")
    balance.add_argument("--owner", default="alice")

    ask = sub.add_parser("ask", help="submit one encrypted text question")
    ask.add_argument("--owner", default="alice")
    ask.add_argument("--prompt", required=True)
    ask.add_argument("--timeout", type=float, default=60)
    ask.add_argument("--poll-interval", type=float, default=0.4)

    status = sub.add_parser("status", help="show task status")
    status.add_argument("task_id")
    status.add_argument("--owner", default="alice")

    args = parser.parse_args()
    try:
        if args.command == "grant-demo":
            _, result = request_json(args.coordinator, "POST", "/v1/dev/grant", {"account_id": args.owner, "amount": args.amount})
            print(json.dumps(result, indent=2))
        elif args.command == "balance":
            _, result = request_json(args.coordinator, "GET", f"/v1/accounts/{quote(args.owner)}/balance")
            print(json.dumps(result, indent=2))
        elif args.command == "ask":
            command_ask(args)
        elif args.command == "status":
            print(json.dumps(get_status(args.coordinator, args.task_id, args.owner), ensure_ascii=False, indent=2))
    except ApiClientError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
