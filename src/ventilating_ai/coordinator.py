"""Single-process local coordinator for the VentilatingAI MVP.

This is a demonstration service, not an Internet-facing production coordinator.
"""
from __future__ import annotations

import argparse
import json
import random
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from cryptography.exceptions import InvalidSignature

from .crypto import (
    b64, canonical_json, digest, load_ed25519_public, load_or_create_signing,
    public_pem, unb64,
)


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS workers (
  worker_id TEXT PRIMARY KEY, encryption_public_key TEXT NOT NULL,
  signing_public_key TEXT NOT NULL, last_seen REAL NOT NULL,
  reputation REAL NOT NULL DEFAULT 1.0
);
CREATE TABLE IF NOT EXISTS accounts (
  account_id TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
  task_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, client_public_key TEXT NOT NULL,
  client_signing_public_key TEXT NOT NULL, status TEXT NOT NULL, escrow INTEGER NOT NULL, audit_required INTEGER NOT NULL,
  created_at REAL NOT NULL, result_json TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS task_workers (
  task_id TEXT NOT NULL, worker_id TEXT NOT NULL, role TEXT NOT NULL,
  envelope_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
  lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
  result_json TEXT, result_digest TEXT,
  PRIMARY KEY(task_id, worker_id),
  FOREIGN KEY(task_id) REFERENCES tasks(task_id)
);
CREATE TABLE IF NOT EXISTS ledger (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, event_json TEXT NOT NULL,
  signature TEXT NOT NULL, event_hash TEXT NOT NULL UNIQUE
);
"""


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


class Coordinator:
    def __init__(self, database: Path, data_dir: Path, allow_dev_faucet: bool, audit_probability: float):
        database.parent.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.database = database
        self.allow_dev_faucet = allow_dev_faucet
        self.audit_probability = audit_probability
        self.lock = threading.RLock()
        self.ledger_key = load_or_create_signing(data_dir / "ledger-key")
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=15, isolation_level="IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def add_event(self, db, event_type: str, payload: dict):
        previous = db.execute("SELECT event_hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        body = {
            "event_type": event_type,
            "payload": payload,
            "previous_hash": previous["event_hash"] if previous else "0" * 64,
            "timestamp": int(time.time()),
        }
        encoded = canonical_json(body)
        signature = self.ledger_key.sign(encoded)
        event_hash = digest(encoded + signature)
        db.execute("INSERT INTO ledger(event_json, signature, event_hash) VALUES(?,?,?)",
                   (encoded.decode(), b64(signature), event_hash))

    @staticmethod
    def ensure_account(db, account_id: str):
        db.execute("INSERT OR IGNORE INTO accounts(account_id,balance) VALUES(?,0)", (account_id,))

    def handle(self, method: str, path: str, query: dict, body: dict):
        with self.lock:
            with self.connect() as db:
                if method == "GET" and path == "/health":
                    return 200, {"ok": True, "service": "ventilating-ai-coordinator"}
                if method == "GET" and path == "/v1/ledger/public-key":
                    return 200, {"public_key": public_pem(self.ledger_key.public_key())}
                if method == "GET" and path == "/v1/ledger":
                    after = int((query.get("after") or ["0"])[0])
                    rows = db.execute("SELECT seq,event_json,signature,event_hash FROM ledger WHERE seq>? ORDER BY seq LIMIT 500", (after,)).fetchall()
                    return 200, {"events": [dict(r) for r in rows]}
                if method == "GET" and path == "/v1/workers":
                    now = time.time()
                    rows = db.execute("SELECT worker_id,encryption_public_key,signing_public_key,reputation,last_seen FROM workers WHERE last_seen>? ORDER BY reputation DESC,worker_id", (now - 30,)).fetchall()
                    return 200, {"workers": [dict(r) for r in rows]}
                if method == "POST" and path == "/v1/workers/register":
                    worker_id = self._id(body.get("worker_id"), "worker_id")
                    enc = body.get("encryption_public_key", "")
                    sig = body.get("signing_public_key", "")
                    try:
                        from .crypto import load_rsa_public
                        load_rsa_public(enc)
                        load_ed25519_public(sig)
                    except Exception as exc:
                        raise ApiError(400, f"invalid public key: {exc}")
                    db.execute("INSERT INTO workers(worker_id,encryption_public_key,signing_public_key,last_seen) VALUES(?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET encryption_public_key=excluded.encryption_public_key, signing_public_key=excluded.signing_public_key, last_seen=excluded.last_seen",
                               (worker_id, enc, sig, time.time()))
                    self.ensure_account(db, worker_id)
                    self.add_event(db, "worker_registered", {"worker_id": worker_id})
                    return 200, {"worker_id": worker_id, "registered": True}
                if method == "POST" and path == "/v1/workers/heartbeat":
                    worker_id = self._id(body.get("worker_id"), "worker_id")
                    changed = db.execute("UPDATE workers SET last_seen=? WHERE worker_id=?", (time.time(), worker_id)).rowcount
                    if not changed:
                        raise ApiError(404, "worker is not registered")
                    return 200, {"worker_id": worker_id, "alive": True}
                if method == "POST" and path == "/v1/dev/grant":
                    if not self.allow_dev_faucet:
                        raise ApiError(403, "development faucet is disabled")
                    account = self._id(body.get("account_id"), "account_id")
                    amount = body.get("amount")
                    if not isinstance(amount, int) or isinstance(amount, bool) or not 1 <= amount <= 10000:
                        raise ApiError(400, "amount must be an integer from 1 to 10000")
                    self.ensure_account(db, account)
                    db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?", (amount, account))
                    self.add_event(db, "dev_credit_grant", {"account_id": account, "amount": amount})
                    balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (account,)).fetchone()[0]
                    return 200, {"account_id": account, "balance": balance, "development_only": True}
                if method == "GET" and path.startswith("/v1/accounts/") and path.endswith("/balance"):
                    account = path.split("/")[3]
                    self.ensure_account(db, account)
                    row = db.execute("SELECT balance FROM accounts WHERE account_id=?", (account,)).fetchone()
                    return 200, {"account_id": account, "balance": row[0]}
                if method == "POST" and path == "/v1/tasks":
                    return self.submit_task(db, body)
                if method == "POST" and path == "/v1/workers/claim":
                    return self.claim_task(db, body)
                if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/result"):
                    task_id = path.split("/")[3]
                    return self.submit_result(db, task_id, body)
                if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/ack"):
                    task_id = path.split("/")[3]
                    return self.ack_result(db, task_id, body)
                if method == "GET" and path.startswith("/v1/tasks/"):
                    task_id = path.split("/")[3]
                    owner = (query.get("owner") or [""])[0]
                    row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                    if not row:
                        raise ApiError(404, "task not found")
                    if not secrets.compare_digest(owner, row["owner_id"]):
                        raise ApiError(403, "owner mismatch")
                    assignments = db.execute("SELECT worker_id,role,state,attempts,result_digest FROM task_workers WHERE task_id=? ORDER BY role", (task_id,)).fetchall()
                    response = {"task_id": task_id, "status": row["status"], "audit_required": bool(row["audit_required"]), "escrow": row["escrow"], "assignments": [dict(a) for a in assignments], "error": row["error"]}
                    if row["result_json"]:
                        response["result"] = json.loads(row["result_json"])
                    return 200, response
                raise ApiError(404, "route not found")

    @staticmethod
    def _id(value, field):
        if not isinstance(value, str) or not value or len(value) > 128 or any(ord(c) < 33 for c in value):
            raise ApiError(400, f"invalid {field}")
        return value

    def submit_task(self, db, body):
        task_id = self._id(body.get("task_id"), "task_id")
        owner = self._id(body.get("owner_id"), "owner_id")
        client_key = body.get("client_public_key", "")
        envelopes = body.get("envelopes")
        if not isinstance(envelopes, dict) or not envelopes:
            raise ApiError(400, "envelopes must map registered worker IDs to encrypted task envelopes")
        client_signing_key = body.get("client_signing_public_key", "")
        try:
            from .crypto import load_rsa_public
            load_rsa_public(client_key)
            signing_public = load_ed25519_public(client_signing_key)
            signed_fields = {k: body[k] for k in ("task_id", "owner_id", "client_public_key", "client_signing_public_key", "envelopes")}
            signing_public.verify(unb64(body.get("signature", "")), canonical_json(signed_fields))
        except (Exception, InvalidSignature) as exc:
            raise ApiError(401, f"invalid signed task envelope: {exc}")
        if db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
            raise ApiError(409, "task_id already exists")
        now = time.time()
        available = db.execute("SELECT worker_id FROM workers WHERE last_seen>?", (now - 30,)).fetchall()
        eligible = [r[0] for r in available if r[0] in envelopes]
        if not eligible:
            raise ApiError(409, "no online workers have an envelope for this task")
        # Favor the least-assigned online node; random tie-breaking avoids a fixed hot spot.
        workloads = {}
        for wid in eligible:
            workloads[wid] = db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status IN ('pending','running')", (wid,)).fetchone()[0]
        random.shuffle(eligible)
        eligible.sort(key=lambda wid: workloads[wid])
        primary = eligible[0]
        audit = len(eligible) > 1 and random.random() < self.audit_probability
        selected = [(primary, "primary")]
        if audit:
            verifier = next(w for w in eligible if w != primary)
            selected.append((verifier, "auditor"))
        fee = len(selected)
        self.ensure_account(db, owner)
        balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (owner,)).fetchone()[0]
        if balance < fee:
            raise ApiError(402, f"insufficient points: need {fee}, have {balance}")
        for wid, _ in selected:
            if not isinstance(envelopes.get(wid), dict):
                raise ApiError(400, f"missing encrypted envelope for assigned worker {wid}")
        db.execute("UPDATE accounts SET balance=balance-? WHERE account_id=?", (fee, owner))
        db.execute("INSERT INTO tasks(task_id,owner_id,client_public_key,client_signing_public_key,status,escrow,audit_required,created_at) VALUES(?,?,?,?,'pending',?,?,?)",
                   (task_id, owner, client_key, client_signing_key, fee, int(audit), now))
        for wid, role in selected:
            db.execute("INSERT INTO task_workers(task_id,worker_id,role,envelope_json) VALUES(?,?,?,?)",
                       (task_id, wid, role, json.dumps(envelopes[wid], separators=(",", ":"))))
        self.add_event(db, "task_escrowed", {"task_id": task_id, "owner_id": owner, "amount": fee, "workers": [wid for wid, _ in selected], "audit": audit})
        return 201, {"task_id": task_id, "status": "pending", "fee": fee, "audit_required": audit, "assigned_workers": [wid for wid, _ in selected]}

    def claim_task(self, db, body):
        worker_id = self._id(body.get("worker_id"), "worker_id")
        worker = db.execute("SELECT worker_id FROM workers WHERE worker_id=? AND last_seen>?", (worker_id, time.time() - 30)).fetchone()
        if not worker:
            raise ApiError(403, "worker is not registered or heartbeat expired")
        row = db.execute("SELECT tw.task_id,tw.role,tw.envelope_json,t.client_public_key FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status IN ('pending','running') AND (tw.state='queued' OR (tw.state='leased' AND tw.lease_until<?)) ORDER BY t.created_at LIMIT 1", (worker_id, time.time())).fetchone()
        if not row:
            return 200, {"task": None}
        db.execute("UPDATE task_workers SET state='leased',lease_until=?,attempts=attempts+1 WHERE task_id=? AND worker_id=?", (time.time() + 20, row["task_id"], worker_id))
        db.execute("UPDATE tasks SET status='running' WHERE task_id=? AND status='pending'", (row["task_id"],))
        return 200, {"task": {
            "task_id": row["task_id"], "worker_id": worker_id, "role": row["role"],
            "envelope": json.loads(row["envelope_json"]), "client_public_key": row["client_public_key"],
        }}

    def submit_result(self, db, task_id, body):
        worker_id = self._id(body.get("worker_id"), "worker_id")
        row = db.execute("SELECT tw.role,tw.state,t.status,t.owner_id,t.audit_required,t.escrow FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.task_id=? AND tw.worker_id=?", (task_id, worker_id)).fetchone()
        if not row:
            raise ApiError(403, "worker is not assigned to this task")
        if row["status"] not in ("pending", "running"):
            raise ApiError(409, f"task is already {row['status']}")
        result_digest = body.get("result_digest", "")
        package = body.get("encrypted_result")
        signature = body.get("signature", "")
        if not isinstance(result_digest, str) or len(result_digest) != 64 or not isinstance(package, dict):
            raise ApiError(400, "malformed result")
        worker = db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        signed_fields = {"task_id": task_id, "worker_id": worker_id, "result_digest": result_digest, "encrypted_result": package}
        try:
            load_ed25519_public(worker[0]).verify(unb64(signature), canonical_json(signed_fields))
        except (InvalidSignature, ValueError, TypeError) as exc:
            raise ApiError(401, f"invalid worker result signature: {exc}")
        if set(package) != {"nonce", "ciphertext", "wrapped_key"}:
            raise ApiError(400, "malformed encrypted result envelope")
        result_record = {**signed_fields, "signature": signature}
        db.execute("UPDATE task_workers SET state='submitted',result_json=?,result_digest=?,lease_until=NULL WHERE task_id=? AND worker_id=?",
                   (json.dumps(result_record, separators=(",", ":")), result_digest, task_id, worker_id))
        assignments = db.execute("SELECT worker_id,role,state,result_json,result_digest FROM task_workers WHERE task_id=?", (task_id,)).fetchall()
        if row["audit_required"]:
            if any(a["state"] != "submitted" for a in assignments):
                return 202, {"task_id": task_id, "status": "running", "message": "waiting for independent audit result"}
            if len({a["result_digest"] for a in assignments}) != 1:
                db.execute("UPDATE tasks SET status='rejected',error='independent result digests differ' WHERE task_id=?", (task_id,))
                db.execute("UPDATE task_workers SET envelope_json='{}',result_json=NULL WHERE task_id=?", (task_id,))
                db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?", (row["escrow"], row["owner_id"]))
                for a in assignments:
                    db.execute("UPDATE workers SET reputation=MAX(0.0,reputation-0.15) WHERE worker_id=?", (a["worker_id"],))
                self.add_event(db, "task_rejected", {"task_id": task_id, "reason": "audit_digest_mismatch", "refunded": row["escrow"]})
                return 200, {"task_id": task_id, "status": "rejected", "refunded": row["escrow"]}
            for assignment in assignments:
                db.execute("UPDATE workers SET reputation=MIN(5.0,reputation+0.02) WHERE worker_id=?", (assignment["worker_id"],))
                db.execute("UPDATE accounts SET balance=balance+1 WHERE account_id=?", (assignment["worker_id"],))
        else:
            db.execute("UPDATE workers SET reputation=MIN(5.0,reputation+0.02) WHERE worker_id=?", (worker_id,))
            db.execute("UPDATE accounts SET balance=balance+1 WHERE account_id=?", (worker_id,))
        primary = next(a for a in assignments if a["role"] == "primary")
        db.execute("UPDATE tasks SET status='complete',result_json=? WHERE task_id=?", (primary["result_json"], task_id))
        db.execute("UPDATE task_workers SET envelope_json='{}',result_json=NULL WHERE task_id=?", (task_id,))
        self.add_event(db, "task_settled", {"task_id": task_id, "workers": [a["worker_id"] for a in assignments], "amount": row["escrow"]})
        return 200, {"task_id": task_id, "status": "complete", "settled": row["escrow"]}

    def ack_result(self, db, task_id, body):
        owner = self._id(body.get("owner_id"), "owner_id")
        row = db.execute("SELECT owner_id,status,result_json FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not row:
            raise ApiError(404, "task not found")
        if not secrets.compare_digest(owner, row["owner_id"]):
            raise ApiError(403, "owner mismatch")
        if row["status"] != "complete":
            raise ApiError(409, "task has no completed result to acknowledge")
        db.execute("UPDATE tasks SET result_json=NULL WHERE task_id=?", (task_id,))
        self.add_event(db, "result_acknowledged_and_deleted", {"task_id": task_id, "owner_id": owner})
        return 200, {"task_id": task_id, "deleted": True}


class Handler(BaseHTTPRequestHandler):
    server_version = "VentilatingAI-MVP/0.1"

    def log_message(self, fmt, *args):
        # Avoid request bodies and prompt-derived values in logs.
        print(f"{self.client_address[0]} - {fmt % args}")

    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self):
        try:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            if length > 2_000_000:
                raise ApiError(413, "request too large")
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8"))
            if not isinstance(body, dict):
                raise ApiError(400, "JSON body must be an object")
            status, result = self.server.coordinator.handle(self.command, parsed.path, parse_qs(parsed.query), body)
            self._send(status, result)
        except ApiError as exc:
            self._send(exc.status, {"error": exc.message})
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"error": f"invalid request: {exc}"})
        except BrokenPipeError:
            pass
        except Exception as exc:
            print(f"request failed: {type(exc).__name__}: {exc}")
            self._send(500, {"error": "internal coordinator error"})

    do_GET = _handle
    do_POST = _handle


def main():
    parser = argparse.ArgumentParser(description="VentilatingAI local MVP coordinator")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--db", type=Path, default=Path(".vai/coordinator.sqlite3"))
    parser.add_argument("--data-dir", type=Path, default=Path(".vai/coordinator"))
    parser.add_argument("--allow-dev-faucet", action="store_true", help="enable demo-only point grants")
    parser.add_argument("--audit-probability", type=float, default=0.5)
    args = parser.parse_args()
    if not 0 <= args.audit_probability <= 1:
        parser.error("--audit-probability must be between 0 and 1")
    coordinator = Coordinator(args.db, args.data_dir, args.allow_dev_faucet, args.audit_probability)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.coordinator = coordinator
    print(f"Coordinator listening at http://{args.host}:{args.port} (local MVP; no client auth/TLS)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
