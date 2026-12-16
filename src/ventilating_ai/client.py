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
from .federation import read_seeds


def coordinator_urls(args):
    urls = read_seeds(args.seeds_file)
    primary = args.coordinator.rstrip("/") if args.coordinator else None
    if primary and primary in urls:
        urls.remove(primary)
    return ([primary] if primary else []) + urls


def client_context(args, owner):
    state_dir = args.state_dir / owner
    encryption_key = load_or_create_rsa(state_dir)
    signing_key = load_or_create_signing(state_dir)
    registration = {
        "owner_id": owner,
        "encryption_public_key": public_pem(encryption_key.public_key()),
        "signing_public_key": public_pem(signing_key.public_key()),
    }
    registration["proof"] = b64(signing_key.sign(canonical_json(registration)))
    registered = 0
    for url in coordinator_urls(args):
        try:
            request_json(url, "POST", "/v1/clients/register", registration, ca_cert=args.ca_cert)
            registered += 1
        except ApiClientError:
            continue
    if not registered:
        raise SystemExit("No seed coordinator is reachable for client registration")
    return encryption_key, signing_key, ("client", owner, signing_key)


def request_any(args, method, path, payload, identity):
    last_error = None
    for url in coordinator_urls(args):
        try:
            _, result = request_json(url, method, path, payload, identity=identity, ca_cert=args.ca_cert)
            return url, result
        except ApiClientError as exc:
            last_error = exc
    raise last_error or ApiClientError("no coordinator seeds configured")


def get_status(args, task_id, owner, identity):
    return request_any(args, "GET", f"/v1/tasks/{quote(task_id)}?owner={quote(owner)}", None, identity)


def command_ask(args, encryption_key, signing_key, identity):
    base_url = None
    workers = []
    for candidate_url in coordinator_urls(args):
        try:
            workers = request_json(candidate_url, "GET", "/v1/workers", identity=identity, ca_cert=args.ca_cert)[1]["workers"]
            base_url = candidate_url
            break
        except ApiClientError:
            continue
    if base_url is None:
        raise SystemExit("No coordinator seed is reachable")
    if not workers:
        raise SystemExit("No online workers are registered. Start worker processes first.")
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
        "privacy_mode": args.privacy_mode,
        "envelopes": envelopes,
    }
    task["signature"] = b64(signing_key.sign(canonical_json(task)))
    _, accepted = request_json(base_url, "POST", "/v1/tasks", task,
                               identity=identity, ca_cert=args.ca_cert)
    print(f"Task: {task_id}")
    print(f"Assigned: {', '.join(accepted['assigned_workers'])}; audit={accepted['audit_required']}; escrow={accepted['fee']} point(s)")
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            status_url, status = get_status(args, task_id, args.owner, identity)
        except ApiClientError:
            time.sleep(args.poll_interval)
            continue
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
            request_json(status_url, "POST", f"/v1/tasks/{quote(task_id)}/ack", {"owner_id": args.owner},
                         identity=identity, ca_cert=args.ca_cert)
            print("Result:")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            print("Signature: verified; result decrypted locally")
            return
        if status["status"] in ("rejected", "failed", "expired"):
            raise SystemExit(f"Task {status['status']}: {status.get('error') or 'no result accepted'}")
        time.sleep(args.poll_interval)
    raise SystemExit(f"Timed out waiting for task {task_id}; inspect it with the status command")


def main():
    parser = argparse.ArgumentParser(description="VentilatingAI owner client")
    parser.add_argument("--coordinator", default="http://127.0.0.1:8787")
    parser.add_argument("--seeds-file", type=Path, help="text file of coordinator URLs for failover/discovery")
    parser.add_argument("--state-dir", type=Path, default=Path(".vai/clients"))
    parser.add_argument("--ca-cert", type=Path, help="CA certificate for an HTTPS coordinator")
    sub = parser.add_subparsers(dest="command", required=True)

    grant = sub.add_parser("grant-demo", help="request development-only demo points")
    grant.add_argument("--owner", default="alice")
    grant.add_argument("--amount", type=int, default=10)

    balance = sub.add_parser("balance", help="show local MVP point balance")
    balance.add_argument("--owner", default="alice")

    sub.add_parser("workers", help="list local and federated workers")

    ask = sub.add_parser("ask", help="submit one encrypted text question")
    ask.add_argument("--owner", default="alice")
    ask.add_argument("--prompt", required=True)
    ask.add_argument("--privacy-mode", choices=("worker-visible", "tee", "confidential"), required=True,
                     help="must be explicit; tee/confidential fail closed until P2 is implemented")
    ask.add_argument("--timeout", type=float, default=600)
    ask.add_argument("--poll-interval", type=float, default=0.4)

    status = sub.add_parser("status", help="show task status")
    status.add_argument("task_id")
    status.add_argument("--owner", default="alice")

    args = parser.parse_args()
    try:
        owner = getattr(args, "owner", "alice")
        encryption_key, signing_key, identity = client_context(args, owner)
        if args.command == "grant-demo":
            _, result = request_any(args, "POST", "/v1/dev/grant", {"account_id": owner, "amount": args.amount}, identity)
            print(json.dumps(result, indent=2))
        elif args.command == "balance":
            _, result = request_any(args, "GET", f"/v1/accounts/{quote(owner)}/balance", None, identity)
            print(json.dumps(result, indent=2))
        elif args.command == "workers":
            _, result = request_any(args, "GET", "/v1/workers", None, identity)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "ask":
            command_ask(args, encryption_key, signing_key, identity)
        elif args.command == "status":
            _, status = get_status(args, args.task_id, owner, identity)
            print(json.dumps(status, ensure_ascii=False, indent=2))
    except ApiClientError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
