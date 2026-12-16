"""Local coordinator: signed API, persistent point ledger and task lifecycle."""
from __future__ import annotations

import argparse
import json
import random
import secrets
import sqlite3
import ssl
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
 signing_public_key TEXT NOT NULL, last_seen REAL NOT NULL, reputation REAL NOT NULL DEFAULT 1.0
);
CREATE TABLE IF NOT EXISTS clients (
 owner_id TEXT PRIMARY KEY, encryption_public_key TEXT NOT NULL, signing_public_key TEXT NOT NULL,
 registered_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (
 task_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, client_public_key TEXT NOT NULL,
 client_signing_public_key TEXT NOT NULL, privacy_mode TEXT NOT NULL DEFAULT 'worker-visible',
 status TEXT NOT NULL, escrow INTEGER NOT NULL, audit_required INTEGER NOT NULL,
 created_at REAL NOT NULL, deadline REAL NOT NULL, result_json TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS task_workers (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, role TEXT NOT NULL,
 envelope_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued', lease_until REAL,
 attempts INTEGER NOT NULL DEFAULT 0, result_json TEXT, result_digest TEXT,
 PRIMARY KEY(task_id,worker_id), FOREIGN KEY(task_id) REFERENCES tasks(task_id)
);
CREATE TABLE IF NOT EXISTS ledger (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, event_json TEXT NOT NULL,
 signature TEXT NOT NULL, event_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS auth_nonces (
 role TEXT NOT NULL, key_id TEXT NOT NULL, nonce TEXT NOT NULL, seen_at REAL NOT NULL,
 PRIMARY KEY(role,key_id,nonce)
);
"""


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


class Coordinator:
    def __init__(self, database: Path, data_dir: Path, allow_dev_faucet=False,
                 audit_probability=0.5, task_timeout=300):
        database.parent.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.database = database
        self.allow_dev_faucet = allow_dev_faucet
        self.audit_probability = audit_probability
        self.task_timeout = task_timeout
        self.lock = threading.RLock()
        self.ledger_key = load_or_create_signing(data_dir / "ledger-key")
        with self.connect() as db:
            db.executescript(SCHEMA)
            self._migrate(db)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=15, isolation_level="IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _migrate(db):
        # Upgrade databases created by the first local MVP without losing balances.
        columns = {r[1] for r in db.execute("PRAGMA table_info(tasks)")}
        for name, declaration in (("privacy_mode", "TEXT NOT NULL DEFAULT 'worker-visible'"),
                                  ("deadline", "REAL NOT NULL DEFAULT 0")):
            if name not in columns:
                db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {declaration}")
        db.execute("UPDATE tasks SET deadline=created_at+300 WHERE deadline=0")

    def add_event(self, db, event_type, payload):
        previous = db.execute("SELECT event_hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        body = {"event_type": event_type, "payload": payload,
                "previous_hash": previous[0] if previous else "0" * 64,
                "timestamp": int(time.time())}
        encoded = canonical_json(body)
        signature = self.ledger_key.sign(encoded)
        event_hash = digest(encoded + signature)
        db.execute("INSERT INTO ledger(event_json,signature,event_hash) VALUES(?,?,?)",
                   (encoded.decode(), b64(signature), event_hash))

    @staticmethod
    def ensure_account(db, account_id):
        db.execute("INSERT OR IGNORE INTO accounts(account_id,balance) VALUES(?,0)", (account_id,))

    @staticmethod
    def _id(value, field):
        if not isinstance(value, str) or not value or len(value) > 128 or any(ord(c) < 33 for c in value):
            raise ApiError(400, f"invalid {field}")
        return value

    def authorize(self, method, target, headers, raw_body):
        """Verify replay-protected request signature. Only health/key bootstrap are public."""
        path = urlparse(target).path
        if (method == "GET" and path in ("/health", "/v1/ledger/public-key")) or path in (
                "/v1/workers/register", "/v1/clients/register"):
            return None
        role = headers.get("X-VAI-Role", "")
        key_id = headers.get("X-VAI-Key-Id", "")
        timestamp = headers.get("X-VAI-Timestamp", "")
        nonce = headers.get("X-VAI-Nonce", "")
        signature = headers.get("X-VAI-Signature", "")
        if role not in ("node", "client") or not key_id or not nonce or len(nonce) > 128:
            raise ApiError(401, "signed request headers are required")
        try:
            ts = int(timestamp)
        except ValueError as exc:
            raise ApiError(401, "invalid request timestamp") from exc
        if abs(time.time() - ts) > 90:
            raise ApiError(401, "request timestamp is outside the acceptance window")
        with self.lock, self.connect() as db:
            db.execute("DELETE FROM auth_nonces WHERE seen_at<?", (time.time() - 180,))
            if role == "node":
                row = db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?", (key_id,)).fetchone()
            else:
                row = db.execute("SELECT signing_public_key FROM clients WHERE owner_id=?", (key_id,)).fetchone()
            if not row:
                raise ApiError(401, "identity is not registered")
            fields = {"role": role, "key_id": key_id, "method": method.upper(), "target": target,
                      "timestamp": timestamp, "nonce": nonce, "body_digest": digest(raw_body)}
            try:
                load_ed25519_public(row[0]).verify(unb64(signature), canonical_json(fields))
            except (InvalidSignature, ValueError, TypeError) as exc:
                raise ApiError(401, "request signature verification failed") from exc
            try:
                db.execute("INSERT INTO auth_nonces(role,key_id,nonce,seen_at) VALUES(?,?,?,?)",
                           (role, key_id, nonce, time.time()))
            except sqlite3.IntegrityError as exc:
                raise ApiError(401, "request nonce was already used") from exc
        return role, key_id

    def register_worker(self, db, body):
        worker_id = self._id(body.get("worker_id"), "worker_id")
        enc, signing = body.get("encryption_public_key", ""), body.get("signing_public_key", "")
        fields = {k: body[k] for k in ("worker_id", "encryption_public_key", "signing_public_key") if k in body}
        try:
            from .crypto import load_rsa_public
            load_rsa_public(enc)
            pub = load_ed25519_public(signing)
            pub.verify(unb64(body.get("proof", "")), canonical_json(fields))
        except Exception as exc:
            raise ApiError(401, "worker registration proof is invalid") from exc
        existing = db.execute("SELECT encryption_public_key,signing_public_key FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        if existing and (existing["encryption_public_key"] != enc or existing["signing_public_key"] != signing):
            raise ApiError(409, "worker key rotation is not supported; refusing key replacement")
        db.execute("INSERT INTO workers(worker_id,encryption_public_key,signing_public_key,last_seen) VALUES(?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET last_seen=excluded.last_seen",
                   (worker_id, enc, signing, time.time()))
        self.ensure_account(db, worker_id)
        self.add_event(db, "worker_registered", {"worker_id": worker_id})
        return 200, {"worker_id": worker_id, "registered": True}

    def register_client(self, db, body):
        owner = self._id(body.get("owner_id"), "owner_id")
        enc, signing = body.get("encryption_public_key", ""), body.get("signing_public_key", "")
        fields = {k: body[k] for k in ("owner_id", "encryption_public_key", "signing_public_key") if k in body}
        try:
            from .crypto import load_rsa_public
            load_rsa_public(enc)
            pub = load_ed25519_public(signing)
            pub.verify(unb64(body.get("proof", "")), canonical_json(fields))
        except Exception as exc:
            raise ApiError(401, "client registration proof is invalid") from exc
        existing = db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?", (owner,)).fetchone()
        if existing and (existing["encryption_public_key"] != enc or existing["signing_public_key"] != signing):
            raise ApiError(409, "client key rotation is not supported; refusing key replacement")
        db.execute("INSERT INTO clients(owner_id,encryption_public_key,signing_public_key,registered_at) VALUES(?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET registered_at=excluded.registered_at",
                   (owner, enc, signing, time.time()))
        self.ensure_account(db, owner)
        return 200, {"owner_id": owner, "registered": True}

    def expire_tasks(self, db, now=None):
        now = time.time() if now is None else now
        rows = db.execute("SELECT task_id,owner_id,escrow FROM tasks WHERE status IN ('pending','running') AND deadline<=?", (now,)).fetchall()
        for row in rows:
            db.execute("UPDATE tasks SET status='expired',error='task deadline elapsed',result_json=NULL WHERE task_id=?", (row["task_id"],))
            db.execute("UPDATE task_workers SET state='expired',envelope_json='{}',result_json=NULL,lease_until=NULL WHERE task_id=?", (row["task_id"],))
            db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?", (row["escrow"], row["owner_id"]))
            self.add_event(db, "task_timeout_refund", {"task_id": row["task_id"], "owner_id": row["owner_id"], "amount": row["escrow"]})
        return len(rows)

    def handle(self, method, path, query, body, auth):
        with self.lock, self.connect() as db:
            self.expire_tasks(db)
            role, principal = auth if auth else (None, None)
            if method == "GET" and path == "/health":
                return 200, {"ok": True, "service": "ventilating-ai-coordinator"}
            if method == "GET" and path == "/v1/ledger/public-key":
                return 200, {"public_key": public_pem(self.ledger_key.public_key())}
            if method == "GET" and path == "/v1/ledger":
                after = int((query.get("after") or ["0"])[0])
                rows = db.execute("SELECT seq,event_json,signature,event_hash FROM ledger WHERE seq>? ORDER BY seq LIMIT 500", (after,)).fetchall()
                return 200, {"events": [dict(r) for r in rows]}
            if method == "GET" and path == "/v1/workers":
                if role != "client": raise ApiError(403, "client signature required")
                rows = db.execute("SELECT worker_id,encryption_public_key,signing_public_key,reputation,last_seen FROM workers WHERE last_seen>? ORDER BY reputation DESC,worker_id", (time.time()-30,)).fetchall()
                return 200, {"workers": [dict(r) for r in rows]}
            if method == "POST" and path == "/v1/workers/register":
                return self.register_worker(db, body)
            if method == "POST" and path == "/v1/clients/register":
                return self.register_client(db, body)
            if method == "POST" and path == "/v1/workers/heartbeat":
                worker_id = self._id(body.get("worker_id"), "worker_id")
                if role != "node" or principal != worker_id: raise ApiError(403, "node identity mismatch")
                changed = db.execute("UPDATE workers SET last_seen=? WHERE worker_id=?", (time.time(), worker_id)).rowcount
                if not changed: raise ApiError(404, "worker is not registered")
                return 200, {"worker_id": worker_id, "alive": True}
            if method == "POST" and path == "/v1/dev/grant":
                account = self._id(body.get("account_id"), "account_id")
                amount = body.get("amount")
                if not self.allow_dev_faucet: raise ApiError(403, "development faucet is disabled")
                if role != "client" or principal != account: raise ApiError(403, "client identity/account mismatch")
                if not isinstance(amount, int) or isinstance(amount, bool) or not 1 <= amount <= 10000:
                    raise ApiError(400, "amount must be an integer from 1 to 10000")
                self.ensure_account(db, account)
                db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?", (amount, account))
                self.add_event(db, "dev_credit_grant", {"account_id": account, "amount": amount})
                balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (account,)).fetchone()[0]
                return 200, {"account_id": account, "balance": balance, "development_only": True}
            if method == "GET" and path.startswith("/v1/accounts/") and path.endswith("/balance"):
                account = path.split("/")[3]
                if role != "client" or principal != account: raise ApiError(403, "client identity/account mismatch")
                self.ensure_account(db, account)
                row = db.execute("SELECT balance FROM accounts WHERE account_id=?", (account,)).fetchone()
                return 200, {"account_id": account, "balance": row[0]}
            if method == "POST" and path == "/v1/tasks":
                if role != "client" or body.get("owner_id") != principal: raise ApiError(403, "task owner does not match authenticated client")
                return self.submit_task(db, body)
            if method == "POST" and path == "/v1/workers/claim":
                if role != "node" or body.get("worker_id") != principal: raise ApiError(403, "worker does not match authenticated node")
                return self.claim_task(db, body)
            if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/result"):
                if role != "node": raise ApiError(403, "node signature required")
                task_id = path.split("/")[3]
                if body.get("worker_id") != principal: raise ApiError(403, "result signer does not match authenticated node")
                return self.submit_result(db, task_id, body)
            if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/ack"):
                if role != "client": raise ApiError(403, "client signature required")
                return self.ack_result(db, path.split("/")[3], body, principal)
            if method == "GET" and path.startswith("/v1/tasks/"):
                if role != "client": raise ApiError(403, "client signature required")
                task_id = path.split("/")[3]
                owner = (query.get("owner") or [""])[0]
                row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if not row: raise ApiError(404, "task not found")
                if owner != row["owner_id"] or owner != principal: raise ApiError(403, "owner mismatch")
                assignments = db.execute("SELECT worker_id,role,state,attempts,result_digest FROM task_workers WHERE task_id=? ORDER BY role", (task_id,)).fetchall()
                response = {"task_id":task_id,"status":row["status"],"audit_required":bool(row["audit_required"]),"escrow":row["escrow"],"assignments":[dict(a) for a in assignments],"error":row["error"]}
                if row["result_json"]: response["result"] = json.loads(row["result_json"])
                return 200, response
            raise ApiError(404, "route not found")

    def submit_task(self, db, body):
        task_id = self._id(body.get("task_id"), "task_id")
        owner = self._id(body.get("owner_id"), "owner_id")
        client_key = body.get("client_public_key", "")
        client_signing_key = body.get("client_signing_public_key", "")
        privacy_mode = body.get("privacy_mode")
        if privacy_mode != "worker-visible":
            raise ApiError(422, "confidential execution is unsupported; task rejected without downgrade")
        client = db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?", (owner,)).fetchone()
        if not client or client["encryption_public_key"] != client_key or client["signing_public_key"] != client_signing_key:
            raise ApiError(401, "task keys do not match registered client keys")
        envelopes = body.get("envelopes")
        if not isinstance(envelopes, dict) or not envelopes: raise ApiError(400, "envelopes must map worker IDs to encrypted task envelopes")
        task_fields = {k: body[k] for k in ("task_id","owner_id","client_public_key","client_signing_public_key","privacy_mode","envelopes")}
        try:
            load_ed25519_public(client_signing_key).verify(unb64(body.get("signature", "")), canonical_json(task_fields))
        except Exception as exc:
            raise ApiError(401, "invalid signed task declaration") from exc
        if db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone(): raise ApiError(409, "task_id already exists")
        candidates = db.execute("SELECT worker_id FROM workers WHERE last_seen>?", (time.time()-30,)).fetchall()
        eligible = [r[0] for r in candidates if r[0] in envelopes]
        if not eligible: raise ApiError(409, "no online workers have an envelope for this task")
        workloads = {wid: db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status IN ('pending','running')", (wid,)).fetchone()[0] for wid in eligible}
        random.shuffle(eligible)
        eligible.sort(key=lambda wid: workloads[wid])
        primary = eligible[0]
        audit = len(eligible)>1 and random.random()<self.audit_probability
        selected = [(primary,"primary")]
        if audit: selected.append((next(w for w in eligible if w!=primary),"auditor"))
        fee = len(selected)
        self.ensure_account(db, owner)
        balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (owner,)).fetchone()[0]
        if balance < fee: raise ApiError(402, f"insufficient points: need {fee}, have {balance}")
        if any(not isinstance(envelopes.get(wid),dict) for wid,_ in selected): raise ApiError(400,"missing assigned worker envelope")
        now=time.time(); deadline=now+self.task_timeout
        db.execute("UPDATE accounts SET balance=balance-? WHERE account_id=?",(fee,owner))
        db.execute("INSERT INTO tasks(task_id,owner_id,client_public_key,client_signing_public_key,privacy_mode,status,escrow,audit_required,created_at,deadline) VALUES(?,?,?,?,?,'pending',?,?,?,?)",
                   (task_id,owner,client_key,client_signing_key,privacy_mode,fee,int(audit),now,deadline))
        for wid,role_name in selected:
            db.execute("INSERT INTO task_workers(task_id,worker_id,role,envelope_json) VALUES(?,?,?,?)",(task_id,wid,role_name,json.dumps(envelopes[wid],separators=(",",":"))))
        self.add_event(db,"task_escrowed",{"task_id":task_id,"owner_id":owner,"amount":fee,"workers":[w for w,_ in selected],"audit":audit,"deadline":deadline})
        return 201,{"task_id":task_id,"status":"pending","fee":fee,"audit_required":audit,"assigned_workers":[w for w,_ in selected],"deadline":deadline}

    def claim_task(self, db, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        worker=db.execute("SELECT worker_id FROM workers WHERE worker_id=? AND last_seen>?",(worker_id,time.time()-30)).fetchone()
        if not worker: raise ApiError(403,"worker is not registered or heartbeat expired")
        row=db.execute("SELECT tw.task_id,tw.role,tw.envelope_json,t.client_public_key FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status IN ('pending','running') AND (tw.state='queued' OR (tw.state='leased' AND tw.lease_until<?)) ORDER BY t.created_at LIMIT 1",(worker_id,time.time())).fetchone()
        if not row: return 200,{"task":None}
        db.execute("UPDATE task_workers SET state='leased',lease_until=?,attempts=attempts+1 WHERE task_id=? AND worker_id=?",(time.time()+300,row["task_id"],worker_id))
        db.execute("UPDATE tasks SET status='running' WHERE task_id=? AND status='pending'",(row["task_id"],))
        return 200,{"task":{"task_id":row["task_id"],"worker_id":worker_id,"role":row["role"],"envelope":json.loads(row["envelope_json"]),"client_public_key":row["client_public_key"]}}

    def submit_result(self, db, task_id, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        row=db.execute("SELECT tw.role,tw.state,t.status,t.owner_id,t.audit_required,t.escrow FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.task_id=? AND tw.worker_id=?",(task_id,worker_id)).fetchone()
        if not row: raise ApiError(403,"worker is not assigned to this task")
        if row["status"] not in ("pending","running") or row["state"]=="submitted": raise ApiError(409,"task result is no longer acceptable")
        result_digest=body.get("result_digest",""); package=body.get("encrypted_result"); signature=body.get("signature","")
        if not isinstance(result_digest,str) or len(result_digest)!=64 or not isinstance(package,dict): raise ApiError(400,"malformed result")
        worker=db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
        fields={"task_id":task_id,"worker_id":worker_id,"result_digest":result_digest,"encrypted_result":package}
        try: load_ed25519_public(worker[0]).verify(unb64(signature),canonical_json(fields))
        except Exception as exc: raise ApiError(401,"invalid worker result signature") from exc
        if set(package)!={"nonce","ciphertext","wrapped_key"}: raise ApiError(400,"malformed encrypted result envelope")
        record={**fields,"signature":signature}
        db.execute("UPDATE task_workers SET state='submitted',result_json=?,result_digest=?,lease_until=NULL WHERE task_id=? AND worker_id=?",(json.dumps(record,separators=(",",":")),result_digest,task_id,worker_id))
        assignments=db.execute("SELECT worker_id,role,state,result_json,result_digest FROM task_workers WHERE task_id=?",(task_id,)).fetchall()
        if row["audit_required"]:
            if any(a["state"]!="submitted" for a in assignments): return 202,{"task_id":task_id,"status":"running","message":"waiting for audit result"}
            if len({a["result_digest"] for a in assignments})!=1:
                db.execute("UPDATE tasks SET status='rejected',error='independent result digests differ' WHERE task_id=?",(task_id,))
                db.execute("UPDATE task_workers SET state='rejected',envelope_json='{}',result_json=NULL WHERE task_id=?",(task_id,))
                db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?",(row["escrow"],row["owner_id"]))
                for a in assignments: db.execute("UPDATE workers SET reputation=MAX(0.0,reputation-0.15) WHERE worker_id=?",(a["worker_id"],))
                self.add_event(db,"task_rejected",{"task_id":task_id,"reason":"audit_digest_mismatch","refunded":row["escrow"]})
                return 200,{"task_id":task_id,"status":"rejected","refunded":row["escrow"]}
            for a in assignments:
                db.execute("UPDATE workers SET reputation=MIN(5.0,reputation+0.02) WHERE worker_id=?",(a["worker_id"],))
                db.execute("UPDATE accounts SET balance=balance+1 WHERE account_id=?",(a["worker_id"],))
        else:
            db.execute("UPDATE workers SET reputation=MIN(5.0,reputation+0.02) WHERE worker_id=?",(worker_id,))
            db.execute("UPDATE accounts SET balance=balance+1 WHERE account_id=?",(worker_id,))
        primary=next(a for a in assignments if a["role"]=="primary")
        db.execute("UPDATE tasks SET status='complete',result_json=? WHERE task_id=?",(primary["result_json"],task_id))
        db.execute("UPDATE task_workers SET envelope_json='{}',result_json=NULL WHERE task_id=?",(task_id,))
        self.add_event(db,"task_settled",{"task_id":task_id,"workers":[a["worker_id"] for a in assignments],"amount":row["escrow"]})
        return 200,{"task_id":task_id,"status":"complete","settled":row["escrow"]}

    def ack_result(self, db, task_id, body, principal):
        row=db.execute("SELECT owner_id,status FROM tasks WHERE task_id=?",(task_id,)).fetchone()
        if not row: raise ApiError(404,"task not found")
        if row["owner_id"]!=principal or body.get("owner_id")!=principal: raise ApiError(403,"owner mismatch")
        if row["status"]!="complete": raise ApiError(409,"task has no completed result to acknowledge")
        db.execute("UPDATE tasks SET result_json=NULL WHERE task_id=?",(task_id,))
        self.add_event(db,"result_acknowledged_and_deleted",{"task_id":task_id,"owner_id":principal})
        return 200,{"task_id":task_id,"deleted":True}


class Handler(BaseHTTPRequestHandler):
    server_version="VentilatingAI-MVP/0.2"
    def log_message(self,fmt,*args): print(f"{self.client_address[0]} - {fmt % args}")
    def _send(self,status,payload):
        data=json.dumps(payload,ensure_ascii=False).encode("utf-8")
        self.send_response(status); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(data))); self.send_header("Cache-Control","no-store"); self.end_headers()
        self.wfile.write(data)
    def _handle(self):
        try:
            parsed=urlparse(self.path); length=int(self.headers.get("Content-Length","0"))
            if length>2_000_000: raise ApiError(413,"request too large")
            raw=self.rfile.read(length) if length else b""
            body=json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(body,dict): raise ApiError(400,"JSON body must be an object")
            auth=self.server.coordinator.authorize(self.command,self.path,self.headers,raw)
            status,result=self.server.coordinator.handle(self.command,parsed.path,parse_qs(parsed.query),body,auth)
            self._send(status,result)
        except ApiError as exc: self._send(exc.status,{"error":exc.message})
        except (ValueError,json.JSONDecodeError) as exc: self._send(400,{"error":f"invalid request: {exc}"})
        except BrokenPipeError: pass
        except Exception as exc:
            print(f"request failed: {type(exc).__name__}: {exc}"); self._send(500,{"error":"internal coordinator error"})
    do_GET=_handle
    do_POST=_handle


def maintenance(coordinator, stop):
    while not stop.wait(0.5):
        try:
            with coordinator.lock,coordinator.connect() as db: coordinator.expire_tasks(db)
        except Exception as exc: print(f"maintenance error: {type(exc).__name__}",flush=True)


def main():
    parser=argparse.ArgumentParser(description="VentilatingAI local coordinator")
    parser.add_argument("--host",default="127.0.0.1"); parser.add_argument("--port",type=int,default=8787)
    parser.add_argument("--db",type=Path,default=Path(".vai/coordinator.sqlite3")); parser.add_argument("--data-dir",type=Path,default=Path(".vai/coordinator"))
    parser.add_argument("--allow-dev-faucet",action="store_true"); parser.add_argument("--audit-probability",type=float,default=0.5)
    parser.add_argument("--task-timeout",type=float,default=300); parser.add_argument("--tls-cert",type=Path); parser.add_argument("--tls-key",type=Path)
    args=parser.parse_args()
    if not 0<=args.audit_probability<=1: parser.error("--audit-probability must be between 0 and 1")
    if args.task_timeout<=0: parser.error("--task-timeout must be positive")
    if bool(args.tls_cert)!=bool(args.tls_key): parser.error("--tls-cert and --tls-key must be provided together")
    coordinator=Coordinator(args.db,args.data_dir,args.allow_dev_faucet,args.audit_probability,args.task_timeout)
    server=ThreadingHTTPServer((args.host,args.port),Handler); server.coordinator=coordinator
    scheme="http"
    if args.tls_cert:
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(args.tls_cert,args.tls_key)
        server.socket=context.wrap_socket(server.socket,server_side=True); scheme="https"
    stop=threading.Event(); sweeper=threading.Thread(target=maintenance,args=(coordinator,stop),daemon=True); sweeper.start()
    print(f"Coordinator listening at {scheme}://{args.host}:{args.port}; request signatures required (except health/bootstrap)",flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        stop.set(); server.server_close(); sweeper.join(timeout=2)

if __name__=="__main__": main()
