"""Local coordinator: signed API, persistent point ledger and task lifecycle."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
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
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import NoEncryption, PrivateFormat

from .crypto import (
    b64, canonical_json, digest, load_ed25519_public, load_or_create_signing,
    public_pem, unb64,
)
from .federation import (FederationError, load_or_create_federation_key, post_json,
                         public_key_fingerprint, read_seed_entries, verify_federation_request)
from .attestation import AttestationError, verify_attestation, load_pem_certificates
from .quality import QUALITY_RANK, meets_minimum, validate_profile
from .protocol import compatibility_error, PROTOCOL_VERSION
from .governance import DEFAULT_PARAMETERS, verify_governance_config, load_governance_file
from .error_codes import error_code_for_status
from .cli import VAIArgumentParser,add_accessibility_options,configure_cli
from .telemetry import install_crash_reporter
from .i18n import translate
from .idle_resources import apply_coordinator_low_memory_profile

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS workers (
 worker_id TEXT PRIMARY KEY, encryption_public_key TEXT NOT NULL,
 signing_public_key TEXT NOT NULL, last_seen REAL NOT NULL, reputation REAL NOT NULL DEFAULT 0.0,
 registration_ip TEXT NOT NULL DEFAULT '', device_fingerprint TEXT NOT NULL DEFAULT '',
 attested_until REAL, attestation_measurement TEXT, attestation_simulated INTEGER NOT NULL DEFAULT 0,
 model_name TEXT NOT NULL DEFAULT 'placeholder-v1', model_quantization TEXT NOT NULL DEFAULT 'unknown',
 model_quality_tier TEXT NOT NULL DEFAULT 'basic', model_profile_updated_at REAL,
 model_quality_downgraded INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS remote_workers (
 worker_id TEXT PRIMARY KEY, home_coord_id TEXT NOT NULL, home_coord_url TEXT NOT NULL,
 encryption_public_key TEXT NOT NULL, signing_public_key TEXT NOT NULL, last_seen REAL NOT NULL,
 reputation REAL NOT NULL DEFAULT 0.0, device_fingerprint TEXT NOT NULL DEFAULT '', network_group TEXT NOT NULL DEFAULT '',
 model_name TEXT NOT NULL DEFAULT 'placeholder-v1', model_quantization TEXT NOT NULL DEFAULT 'unknown',
 model_quality_tier TEXT NOT NULL DEFAULT 'basic'
);
CREATE TABLE IF NOT EXISTS peer_summaries (
 peer_id TEXT PRIMARY KEY, ledger_seq INTEGER NOT NULL, ledger_hash TEXT NOT NULL, seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS task_replicas (
 task_id TEXT NOT NULL, origin_coord_id TEXT NOT NULL, owner_id TEXT NOT NULL,
 snapshot_json TEXT NOT NULL, updated_at REAL NOT NULL, declaration_json TEXT NOT NULL DEFAULT '{}',
 PRIMARY KEY(task_id,origin_coord_id)
);
CREATE TABLE IF NOT EXISTS replica_takeovers (
 task_id TEXT NOT NULL, origin_coord_id TEXT NOT NULL, owner_id TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'active', activated_at REAL NOT NULL,
 PRIMARY KEY(task_id,origin_coord_id)
);
CREATE TABLE IF NOT EXISTS foreign_tasks (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, role TEXT NOT NULL,
 origin_coord_id TEXT NOT NULL, origin_coord_url TEXT NOT NULL, owner_id TEXT NOT NULL,
 client_public_key TEXT NOT NULL, client_signing_public_key TEXT NOT NULL,
 envelope_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
 deadline REAL NOT NULL, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
 result_json TEXT, result_digest TEXT, completed_at REAL,
 PRIMARY KEY(task_id,worker_id)
);
CREATE TABLE IF NOT EXISTS federation_outbox (
 id INTEGER PRIMARY KEY AUTOINCREMENT, destination TEXT NOT NULL, path TEXT NOT NULL,
 payload_json TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS federation_credits (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, amount INTEGER NOT NULL,
 PRIMARY KEY(task_id,worker_id)
);
CREATE TABLE IF NOT EXISTS federation_reputation (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, delta REAL NOT NULL,
 PRIMARY KEY(task_id,worker_id)
);
CREATE TABLE IF NOT EXISTS clients (
 owner_id TEXT PRIMARY KEY, encryption_public_key TEXT NOT NULL, signing_public_key TEXT NOT NULL,
 registered_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (
 task_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, client_public_key TEXT NOT NULL,
 client_signing_public_key TEXT NOT NULL, client_device_group TEXT NOT NULL DEFAULT '',
 client_network_group TEXT NOT NULL DEFAULT '', privacy_mode TEXT NOT NULL DEFAULT 'worker-visible',
 min_model_quality TEXT NOT NULL DEFAULT 'basic', price_per_worker INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL, escrow INTEGER NOT NULL, audit_required INTEGER NOT NULL,
 created_at REAL NOT NULL, deadline REAL NOT NULL, result_json TEXT, error TEXT,
 declaration_json TEXT
);
CREATE TABLE IF NOT EXISTS task_workers (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, role TEXT NOT NULL,
 worker_coord_url TEXT NOT NULL DEFAULT '', envelope_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued', lease_until REAL,
 attempts INTEGER NOT NULL DEFAULT 0, result_json TEXT, result_digest TEXT, reassign_checked_at REAL,
 reputation_eligible INTEGER NOT NULL DEFAULT 0,
 assigned_model_name TEXT NOT NULL DEFAULT 'placeholder-v1', assigned_quantization TEXT NOT NULL DEFAULT 'unknown',
 assigned_quality_tier TEXT NOT NULL DEFAULT 'basic',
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
CREATE TABLE IF NOT EXISTS identity_bindings (
 role TEXT NOT NULL, identity_id TEXT NOT NULL, device_fingerprint TEXT NOT NULL,
 registered_at REAL NOT NULL, PRIMARY KEY(role,identity_id), UNIQUE(role,device_fingerprint)
);
CREATE TABLE IF NOT EXISTS registration_attempts (
 source_ip TEXT NOT NULL, role TEXT NOT NULL, identity_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attestation_challenges (
 worker_id TEXT PRIMARY KEY, nonce TEXT NOT NULL UNIQUE, issued_at REAL NOT NULL, consumed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reputation_changes (
 worker_id TEXT NOT NULL, task_id TEXT NOT NULL, delta REAL NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS model_quality_audits (
 task_id TEXT NOT NULL, worker_id TEXT NOT NULL, claimed_model_name TEXT NOT NULL,
 claimed_quantization TEXT NOT NULL, claimed_quality_tier TEXT NOT NULL,
 observed_model_name TEXT NOT NULL, observed_quantization TEXT NOT NULL,
 observed_quality_tier TEXT NOT NULL, mismatch INTEGER NOT NULL, audited_at REAL NOT NULL,
 PRIMARY KEY(task_id,worker_id)
);
CREATE TABLE IF NOT EXISTS abuse_reports (
 report_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, owner_id TEXT NOT NULL, worker_id TEXT NOT NULL,
 reason_code TEXT NOT NULL, details TEXT NOT NULL, result_digest TEXT NOT NULL,
 reputation_delta REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at REAL NOT NULL,
 review_note TEXT, UNIQUE(task_id,owner_id,worker_id)
);
CREATE TABLE IF NOT EXISTS worker_appeals (
 appeal_id TEXT PRIMARY KEY, report_id TEXT NOT NULL UNIQUE, worker_id TEXT NOT NULL,
 statement TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at REAL NOT NULL,
 decision_at REAL, decision_note TEXT,
 FOREIGN KEY(report_id) REFERENCES abuse_reports(report_id)
);
CREATE TABLE IF NOT EXISTS federation_reputation_events (
 change_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, worker_id TEXT NOT NULL,
 delta REAL NOT NULL, created_at REAL NOT NULL
);
"""


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        self.code=error_code_for_status(status)


def select_independent_workers(candidates, workloads, needed, randomizer=None):
    """Randomly break equal-load ties, then choose workers with unique device/IP groups."""
    candidates=list(candidates)
    (randomizer or secrets.SystemRandom()).shuffle(candidates)
    candidates.sort(key=lambda candidate:workloads.get(candidate["worker_id"],0))
    selected=[]; devices=set(); networks=set()
    for candidate in candidates:
        device=candidate.get("device_group") or candidate["worker_id"]
        network=candidate.get("network_group") or candidate["worker_id"]
        if device in devices or network in networks:
            continue
        selected.append(candidate); devices.add(device); networks.add(network)
        if len(selected)>=needed:
            break
    return selected


class Coordinator:
    def __init__(self, database: Path, data_dir: Path, allow_dev_faucet=False,
                 audit_probability=1.0, task_timeout=300, coordinator_id="coord-local",
                 public_url="http://127.0.0.1:8787", peers=None, peer_fingerprints=None, peer_ids_by_url=None,
                 attestation_roots=None, allowed_measurements=None, allow_simulated_attestation=False,
                 admission_group_key=None, allow_shared_ip_demo=False, governance_config=None):
        database.parent.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.database = database
        self.allow_dev_faucet = allow_dev_faucet
        self.audit_probability = audit_probability
        self.task_timeout = task_timeout
        self.coordinator_id = coordinator_id
        self.public_url = public_url.rstrip("/")
        self.peers = [url.rstrip("/") for url in (peers or []) if url.rstrip("/") != self.public_url]
        self.peer_fingerprints = dict(peer_fingerprints or {})
        self.peer_ids_by_url = {url.rstrip("/"):peer_id for url,peer_id in (peer_ids_by_url or {}).items()}
        self.peer_urls_by_id = {peer_id:url for url,peer_id in self.peer_ids_by_url.items()}
        self.attestation_roots = list(attestation_roots or [])
        self.allowed_measurements = set(allowed_measurements or [])
        self.allow_simulated_attestation = bool(allow_simulated_attestation)
        self.admission_group_key = admission_group_key.encode("utf-8") if isinstance(admission_group_key,str) else admission_group_key
        if self.admission_group_key is not None and len(self.admission_group_key)<32:
            raise ValueError("admission group key must contain at least 32 bytes")
        self.allow_shared_ip_demo = bool(allow_shared_ip_demo)
        self.model_quality_audit_probability=0.2
        self.governance_config=governance_config
        self.base_network_parameters=DEFAULT_PARAMETERS.copy()
        self.base_network_parameters["audit_probability"]=float(audit_probability)
        self.base_network_parameters["task_timeout_seconds"]=int(task_timeout)
        self.network_parameters=self.base_network_parameters.copy()
        self.governance_version=0
        self.refresh_governance()
        self.federation_key = load_or_create_federation_key(data_dir)
        self.federation_fingerprint = public_key_fingerprint(public_pem(self.federation_key.public_key()))
        self.local_group_key=self.federation_key.private_bytes(serialization.Encoding.Raw,PrivateFormat.Raw,NoEncryption())
        self.lock = threading.RLock()
        self.ledger_key = load_or_create_signing(data_dir / "ledger-key")
        with self.connect() as db:
            db.executescript(SCHEMA)
            self._migrate(db)

    def refresh_governance(self,now=None):
        now=time.time() if now is None else now
        config=self.governance_config
        if config and config.get("effective_at",float("inf"))<=now:
            self.network_parameters=dict(config["parameters"])
            self.governance_version=config["version"]
        else:
            self.network_parameters=self.base_network_parameters.copy()
            self.governance_version=0
        self.audit_probability=self.network_parameters["audit_probability"]
        self.task_timeout=self.network_parameters["task_timeout_seconds"]

    def connect(self):
        db = sqlite3.connect(self.database, timeout=15, isolation_level="IMMEDIATE")
        if getattr(self,"low_memory",False):
            db.execute("PRAGMA cache_size=-8192")
            db.execute("PRAGMA temp_store=FILE")
            db.execute("PRAGMA mmap_size=0")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _migrate(db):
        # Upgrade databases created by the first local MVP without losing balances.
        columns = {r[1] for r in db.execute("PRAGMA table_info(tasks)")}
        for name, declaration in (("privacy_mode", "TEXT NOT NULL DEFAULT 'worker-visible'"),
                                  ("deadline", "REAL NOT NULL DEFAULT 0"),
                                  ("client_device_group", "TEXT NOT NULL DEFAULT ''"),
                                  ("client_network_group", "TEXT NOT NULL DEFAULT ''"),
                                  ("min_model_quality", "TEXT NOT NULL DEFAULT 'basic'"),
                                  ("price_per_worker", "INTEGER NOT NULL DEFAULT 1")):
            if name not in columns:
                db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {declaration}")
        db.execute("UPDATE tasks SET deadline=created_at+300 WHERE deadline=0")
        if "declaration_json" not in columns:
            db.execute("ALTER TABLE tasks ADD COLUMN declaration_json TEXT")
        task_worker_columns = {r[1] for r in db.execute("PRAGMA table_info(task_workers)")}
        if "worker_coord_url" not in task_worker_columns:
            db.execute("ALTER TABLE task_workers ADD COLUMN worker_coord_url TEXT NOT NULL DEFAULT ''")
        if "reassign_checked_at" not in task_worker_columns:
            db.execute("ALTER TABLE task_workers ADD COLUMN reassign_checked_at REAL")
        if "reputation_eligible" not in task_worker_columns:
            db.execute("ALTER TABLE task_workers ADD COLUMN reputation_eligible INTEGER NOT NULL DEFAULT 0")
        for name in ("assigned_model_name TEXT NOT NULL DEFAULT 'placeholder-v1'",
                     "assigned_quantization TEXT NOT NULL DEFAULT 'unknown'",
                     "assigned_quality_tier TEXT NOT NULL DEFAULT 'basic'"):
            column=name.split()[0]
            if column not in task_worker_columns:
                db.execute(f"ALTER TABLE task_workers ADD COLUMN {name}")
        replica_columns={r[1] for r in db.execute("PRAGMA table_info(task_replicas)")}
        if "declaration_json" not in replica_columns:
            db.execute("ALTER TABLE task_replicas ADD COLUMN declaration_json TEXT NOT NULL DEFAULT '{}'")
        foreign_columns = {r[1] for r in db.execute("PRAGMA table_info(foreign_tasks)")}
        if "completed_at" not in foreign_columns:
            db.execute("ALTER TABLE foreign_tasks ADD COLUMN completed_at REAL")
        worker_columns={r[1] for r in db.execute("PRAGMA table_info(workers)")}
        for name,declaration in (("registration_ip","TEXT NOT NULL DEFAULT ''"),
                                 ("device_fingerprint","TEXT NOT NULL DEFAULT ''"),
                                 ("attested_until","REAL"),("attestation_measurement","TEXT"),
                                 ("attestation_simulated","INTEGER NOT NULL DEFAULT 0"),
                                 ("model_name","TEXT NOT NULL DEFAULT 'placeholder-v1'"),
                                 ("model_quantization","TEXT NOT NULL DEFAULT 'unknown'"),
                                 ("model_quality_tier","TEXT NOT NULL DEFAULT 'basic'"),
                                 ("model_profile_updated_at","REAL"),
                                 ("model_quality_downgraded","INTEGER NOT NULL DEFAULT 0")):
            if name not in worker_columns: db.execute(f"ALTER TABLE workers ADD COLUMN {name} {declaration}")
        db.execute("UPDATE workers SET device_fingerprint=COALESCE((SELECT device_fingerprint FROM identity_bindings WHERE role='worker' AND identity_id=workers.worker_id),'') WHERE device_fingerprint=''")
        remote_columns={r[1] for r in db.execute("PRAGMA table_info(remote_workers)")}
        for name,declaration in (("device_fingerprint","TEXT NOT NULL DEFAULT ''"),
                                 ("network_group","TEXT NOT NULL DEFAULT ''"),
                                 ("model_name","TEXT NOT NULL DEFAULT 'placeholder-v1'"),
                                 ("model_quantization","TEXT NOT NULL DEFAULT 'unknown'"),
                                 ("model_quality_tier","TEXT NOT NULL DEFAULT 'basic'")):
            if name not in remote_columns: db.execute(f"ALTER TABLE remote_workers ADD COLUMN {name} {declaration}")
        # Legacy identities that never completed work must not inherit the old default reputation.
        for row in db.execute("SELECT worker_id FROM workers").fetchall():
            completed=db.execute("SELECT 1 FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status='complete' LIMIT 1",(row[0],)).fetchone()
            if not completed:
                db.execute("UPDATE workers SET reputation=0.0 WHERE worker_id=?",(row[0],))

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

    def network_group(self, source_ip, shared=False):
        if not source_ip:
            return ""
        key=self.admission_group_key
        if key is None:
            if shared:
                return ""  # cross-coordinator matching needs a common, out-of-band key
            key=self.local_group_key
        return hmac.new(key, source_ip.encode("utf-8"), hashlib.sha256).hexdigest()

    def local_snapshot(self, db):
        workers=[]
        for row in db.execute("SELECT worker_id,encryption_public_key,signing_public_key,reputation,last_seen,device_fingerprint,registration_ip,attested_until,attestation_measurement,attestation_simulated,model_name,model_quantization,model_quality_tier FROM workers WHERE last_seen>?", (time.time()-30,)):
            item=dict(row)
            item["network_group"]=self.network_group(item.pop("registration_ip", ""),shared=True)
            workers.append(item)
        ledger = db.execute("SELECT seq,event_hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        return {"coordinator_id": self.coordinator_id, "coordinator_url": self.public_url,
                "workers": workers, "ledger_seq": ledger["seq"] if ledger else 0,
                "ledger_hash": ledger["event_hash"] if ledger else "0" * 64}

    def sync_snapshot(self):
        with self.lock, self.connect() as db:
            snapshot = self.local_snapshot(db)
        succeeded = 0
        for url in self.peers:
            try:
                _, ack = post_json(url, "/v1/federation/snapshot", snapshot,
                                   self.federation_key, self.coordinator_id)
                if ack.get("ok"):
                    succeeded += 1
            except FederationError:
                continue
        return succeeded

    def accept_snapshot(self, db, body, peer_id):
        coordinator_id = self._id(body.get("coordinator_id"), "coordinator_id")
        coordinator_url = body.get("coordinator_url")
        if coordinator_id != peer_id or not isinstance(coordinator_url, str):
            raise ApiError(400, "federation identity mismatch")
        if coordinator_url.rstrip("/") != self.peer_urls_by_id.get(peer_id):
            raise ApiError(401,"peer advertised a URL outside its pinned configuration")
        if coordinator_url.rstrip("/") == self.public_url:
            raise ApiError(400, "peer snapshot points back to this coordinator")
        workers = body.get("workers", [])
        if not isinstance(workers, list) or len(workers) > 10000:
            raise ApiError(400, "invalid worker snapshot")
        for item in workers:
            worker_id = self._id(item.get("worker_id"), "worker_id")
            enc, signing = item.get("encryption_public_key", ""), item.get("signing_public_key", "")
            try:
                from .crypto import load_rsa_public
                load_rsa_public(enc); load_ed25519_public(signing)
            except Exception as exc:
                raise ApiError(400, "invalid public key in peer snapshot") from exc
            local = db.execute("SELECT encryption_public_key,signing_public_key,last_seen FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
            if local:
                if local["encryption_public_key"] != enc or local["signing_public_key"] != signing:
                    raise ApiError(409, "worker ID collision across coordinators")
                if local["last_seen"] > time.time()-30:
                    continue
            reputation = float(item.get("reputation", 0.0))
            device_fingerprint=item.get("device_fingerprint", "")
            network_group=item.get("network_group", "")
            try:
                model_profile=validate_profile(item.get("model_name","placeholder-v1"),item.get("model_quantization","unknown"),item.get("model_quality_tier","basic"))
            except ValueError as exc:
                raise ApiError(400,"invalid Worker model quality profile") from exc
            if not isinstance(device_fingerprint,str) or len(device_fingerprint)>256 or not isinstance(network_group,str) or len(network_group)>256:
                raise ApiError(400,"invalid anti-collusion group labels in peer snapshot")
            db.execute("INSERT INTO remote_workers(worker_id,home_coord_id,home_coord_url,encryption_public_key,signing_public_key,last_seen,reputation,device_fingerprint,network_group,model_name,model_quantization,model_quality_tier) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET home_coord_id=excluded.home_coord_id,home_coord_url=excluded.home_coord_url,encryption_public_key=excluded.encryption_public_key,signing_public_key=excluded.signing_public_key,last_seen=excluded.last_seen,reputation=excluded.reputation,device_fingerprint=excluded.device_fingerprint,network_group=excluded.network_group,model_name=excluded.model_name,model_quantization=excluded.model_quantization,model_quality_tier=excluded.model_quality_tier",
                       (worker_id, coordinator_id, coordinator_url.rstrip("/"), enc, signing, time.time(), reputation, device_fingerprint, network_group,model_profile["model_name"],model_profile["quantization"],model_profile["quality_tier"]))
        ledger_seq = body.get("ledger_seq", 0); ledger_hash = body.get("ledger_hash", "0" * 64)
        if not isinstance(ledger_seq, int) or not isinstance(ledger_hash, str):
            raise ApiError(400, "invalid peer ledger summary")
        db.execute("INSERT INTO peer_summaries(peer_id,ledger_seq,ledger_hash,seen_at) VALUES(?,?,?,?) ON CONFLICT(peer_id) DO UPDATE SET ledger_seq=excluded.ledger_seq,ledger_hash=excluded.ledger_hash,seen_at=excluded.seen_at",
                   (coordinator_id, ledger_seq, ledger_hash, time.time()))
        return 200, {"ok": True, "coordinator_id": self.coordinator_id,
                     "workers_received": len(workers), "ledger_seq": ledger_seq}

    def _verify_federated_declaration(self, declaration):
        owner = self._id(declaration.get("owner_id"), "owner_id")
        signing = declaration.get("client_signing_public_key", "")
        signed_keys=("task_id","owner_id","client_public_key","client_signing_public_key","privacy_mode","envelopes")
        if "min_model_quality" in declaration:
            signed_keys=signed_keys+("min_model_quality",)
        fields = {k: declaration[k] for k in signed_keys}
        try:
            load_ed25519_public(signing).verify(unb64(declaration.get("signature", "")), canonical_json(fields))
        except Exception as exc:
            raise ApiError(401, "invalid client task declaration from peer") from exc
        return owner, signing

    def accept_replica(self, db, body, peer_id):
        declaration = body.get("declaration")
        if not isinstance(declaration, dict): raise ApiError(400, "missing signed task declaration")
        snapshot = body.get("snapshot")
        if not isinstance(snapshot, dict): raise ApiError(400, "missing task snapshot")
        task_id = self._id(declaration.get("task_id"), "task_id")
        owner = self._id(declaration.get("owner_id"), "owner_id")
        origin_url=snapshot.get("origin_coord_url")
        if not isinstance(origin_url,str) or origin_url.rstrip("/")!=self.peer_urls_by_id.get(peer_id):
            raise ApiError(401,"replica origin URL does not match the pinned peer")
        if declaration.get("terminal_sanitized") is True:
            if snapshot.get("status") not in ("complete", "rejected", "expired") or declaration.get("envelopes") != {}:
                raise ApiError(400,"malformed sanitized terminal replica")
            prior=db.execute("SELECT owner_id FROM task_replicas WHERE task_id=? AND origin_coord_id=?",(task_id,peer_id)).fetchone()
            existing=db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?",(owner,)).fetchone()
            if not prior or prior["owner_id"]!=owner or not existing or existing["encryption_public_key"]!=declaration.get("client_public_key") or existing["signing_public_key"]!=declaration.get("client_signing_public_key"):
                raise ApiError(401,"sanitized replica lacks a previously verified declaration")
            signing=declaration["client_signing_public_key"]
        else:
            verified_owner,signing=self._verify_federated_declaration(declaration)
            if verified_owner!=owner: raise ApiError(401,"replica owner mismatch")
        existing=db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?",(owner,)).fetchone()
        if existing and (existing["encryption_public_key"]!=declaration["client_public_key"] or existing["signing_public_key"]!=signing):
            raise ApiError(409,"client identity key collision in replica")
        active_takeover=db.execute("SELECT state FROM replica_takeovers WHERE task_id=? AND origin_coord_id=?",
                                   (task_id,peer_id)).fetchone()
        if active_takeover and active_takeover["state"] in ("active","completed"):
            return 200,{"ok":True,"task_id":task_id,"takeover":active_takeover["state"],"snapshot_held":True}
        db.execute("INSERT OR IGNORE INTO clients(owner_id,encryption_public_key,signing_public_key,registered_at) VALUES(?,?,?,?)",
                   (owner,declaration["client_public_key"],signing,time.time()))
        self.ensure_account(db, owner)
        db.execute("INSERT INTO task_replicas(task_id,origin_coord_id,owner_id,snapshot_json,updated_at,declaration_json) VALUES(?,?,?,?,?,?) ON CONFLICT(task_id,origin_coord_id) DO UPDATE SET snapshot_json=excluded.snapshot_json,updated_at=excluded.updated_at,declaration_json=excluded.declaration_json",
                   (task_id,peer_id,owner,json.dumps(snapshot,separators=(",",":")),time.time(),json.dumps(declaration,separators=(",",":"))))
        return 200,{"ok":True,"task_id":task_id,"replicated":True}

    def activate_replica_takeover(self, db, task_id, owner_id):
        row=db.execute("SELECT origin_coord_id,owner_id,snapshot_json,declaration_json FROM task_replicas WHERE task_id=? ORDER BY updated_at DESC LIMIT 1",(task_id,)).fetchone()
        if not row or row["owner_id"]!=owner_id:
            raise ApiError(404,"task replica not found for this owner")
        snapshot=json.loads(row["snapshot_json"])
        declaration=json.loads(row["declaration_json"] or "{}")
        if snapshot.get("status") not in ("pending","running") or declaration.get("terminal_sanitized"):
            raise ApiError(409,"only an unfinished, non-sanitized replica can be taken over")
        origin_url=snapshot.get("origin_coord_url","").rstrip("/")
        if not origin_url or origin_url!=self.peer_urls_by_id.get(row["origin_coord_id"]):
            raise ApiError(403,"replica origin is not a configured pinned peer")
        if not declaration.get("envelopes"):
            raise ApiError(409,"replica does not contain envelopes needed to continue execution")
        deadline=snapshot.get("deadline")
        if not isinstance(deadline,(int,float)) or deadline<=time.time():
            raise ApiError(410,"replica task deadline has elapsed")
        takeover=db.execute("SELECT state FROM replica_takeovers WHERE task_id=? AND origin_coord_id=?",
                            (task_id,row["origin_coord_id"])).fetchone()
        if takeover and takeover["state"] in ("active","completed"):
            return 200,{"task_id":task_id,"takeover":takeover["state"],"idempotent":True}
        # Refuse takeover while the configured origin responds. This is a safety check,
        # not consensus: asymmetric partitions can still permit split brain.
        from urllib.error import HTTPError, URLError
        from urllib.request import urlopen
        try:
            with urlopen(origin_url+"/health",timeout=1.5) as response:
                if 200<=response.status<500:
                    raise ApiError(409,"origin Coordinator is reachable; takeover refused")
        except HTTPError:
            raise ApiError(409,"origin Coordinator is reachable; takeover refused")
        except ApiError:
            raise
        except (URLError,TimeoutError,OSError):
            pass
        assignments=snapshot.get("assignments",[])
        if not isinstance(assignments,list) or not assignments:
            raise ApiError(409,"replica has no recoverable Worker assignments")
        if any(a.get("worker_coord_url","").rstrip("/")!=self.public_url for a in assignments):
            raise ApiError(409,"takeover requires every assigned Worker to be homed at this recovery Coordinator")
        for assignment in assignments:
            lease_until=assignment.get("lease_until") or 0
            if assignment.get("state")=="submitted":
                continue
            if assignment.get("state")=="leased" and lease_until>time.time():
                continue
            assignment["state"]="queued"
            assignment["lease_until"]=None
        snapshot["status"]="running"
        snapshot["takeover_active"]=True
        snapshot["settlement_pending"]=True
        snapshot["recovery_note"]="worker execution may resume here; escrow and reputation remain owned by origin"
        db.execute("INSERT INTO replica_takeovers(task_id,origin_coord_id,owner_id,state,activated_at) VALUES(?,?,?,'active',?) "
                   "ON CONFLICT(task_id,origin_coord_id) DO UPDATE SET state='active',activated_at=excluded.activated_at",
                   (task_id,row["origin_coord_id"],owner_id,time.time()))
        db.execute("UPDATE task_replicas SET snapshot_json=?,updated_at=? WHERE task_id=? AND origin_coord_id=?",
                   (json.dumps(snapshot,separators=(",",":")),time.time(),task_id,row["origin_coord_id"]))
        return 202,{"task_id":task_id,"takeover":"active","origin_coord_id":row["origin_coord_id"],
                    "settlement_pending":True,"escrow_changed":False}

    def claim_replica_takeover(self, db, worker_id, now=None):
        now=time.time() if now is None else now
        rows=db.execute("SELECT r.task_id,r.origin_coord_id,r.snapshot_json,r.declaration_json "
                        "FROM task_replicas r JOIN replica_takeovers x ON x.task_id=r.task_id AND x.origin_coord_id=r.origin_coord_id "
                        "WHERE x.state='active' ORDER BY r.updated_at").fetchall()
        for row in rows:
            snapshot=json.loads(row["snapshot_json"])
            if snapshot.get("deadline",0)<=now:
                continue
            for assignment in snapshot.get("assignments",[]):
                if assignment.get("worker_id")!=worker_id or assignment.get("state") not in ("queued","leased"):
                    continue
                if assignment.get("worker_coord_url","").rstrip("/")!=self.public_url:
                    continue
                if assignment.get("state")=="leased" and assignment.get("lease_until") and assignment["lease_until"]>now:
                    continue
                declaration=json.loads(row["declaration_json"] or "{}")
                envelope=assignment.get("envelope_json")
                if isinstance(envelope,str):
                    envelope=json.loads(envelope)
                if not isinstance(envelope,dict) or not envelope:
                    continue
                assignment["state"]="leased"
                assignment["lease_until"]=now+300
                db.execute("UPDATE task_replicas SET snapshot_json=?,updated_at=? WHERE task_id=? AND origin_coord_id=?",
                           (json.dumps(snapshot,separators=(",",":")),now,row["task_id"],row["origin_coord_id"]))
                return {"task_id":row["task_id"],"worker_id":worker_id,"role":assignment["role"],
                        "envelope":envelope,"client_public_key":declaration["client_public_key"],
                        "privacy_mode":declaration.get("privacy_mode","worker-visible"),
                        "attestation_simulated":False,"replica_takeover":True}
        return None

    def submit_takeover_result(self, db, task_id, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        row=db.execute("SELECT r.origin_coord_id,r.snapshot_json,x.state FROM task_replicas r "
                       "JOIN replica_takeovers x ON x.task_id=r.task_id AND x.origin_coord_id=r.origin_coord_id "
                       "WHERE r.task_id=? ORDER BY r.updated_at DESC LIMIT 1",(task_id,)).fetchone()
        if not row or row["state"]!="active":
            raise ApiError(404,"active replica takeover not found")
        snapshot=json.loads(row["snapshot_json"])
        if snapshot.get("deadline",0)<=time.time():
            raise ApiError(410,"replica takeover deadline elapsed")
        assignment=next((a for a in snapshot.get("assignments",[]) if a.get("worker_id")==worker_id),None)
        if not assignment or assignment.get("state")!="leased":
            raise ApiError(403,"Worker has no active lease for this replica task")
        result_digest=body.get("result_digest","")
        package=body.get("encrypted_result")
        signature=body.get("signature","")
        if not isinstance(result_digest,str) or len(result_digest)!=64 or not isinstance(package,dict) or set(package)!={"nonce","ciphertext","wrapped_key"}:
            raise ApiError(400,"malformed takeover result")
        worker=db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
        if not worker:
            worker=db.execute("SELECT signing_public_key FROM remote_workers WHERE worker_id=?",(worker_id,)).fetchone()
        if not worker:
            raise ApiError(401,"Worker signing key is not known to the takeover Coordinator")
        fields={"task_id":task_id,"worker_id":worker_id,"result_digest":result_digest,"encrypted_result":package}
        profile_keys=("model_name","quantization","quality_tier")
        if any(key in body for key in profile_keys):
            if not all(key in body for key in profile_keys): raise ApiError(400,"incomplete runtime model profile")
            try: observed=validate_profile(body["model_name"],body["quantization"],body["quality_tier"])
            except ValueError as exc: raise ApiError(400,"invalid runtime model profile") from exc
            fields.update({"model_name":observed["model_name"],"quantization":observed["quantization"],"quality_tier":observed["quality_tier"]})
        else:
            observed=None
        try:
            load_ed25519_public(worker[0]).verify(unb64(signature),canonical_json(fields))
        except Exception as exc:
            raise ApiError(401,"invalid takeover result signature") from exc
        if observed and random.random()<self.model_quality_audit_probability and assignment.get("assigned_quality_tier"):
            mismatch=(observed["model_name"]!=assignment.get("assigned_model_name") or
                      observed["quantization"]!=assignment.get("assigned_quantization") or
                      observed["quality_tier"]!=assignment.get("assigned_quality_tier"))
            if mismatch:
                db.execute("UPDATE workers SET model_quality_tier='basic',model_quality_downgraded=1,model_profile_updated_at=? WHERE worker_id=?",(time.time(),worker_id))
                db.execute("UPDATE remote_workers SET model_quality_tier='basic' WHERE worker_id=?",(worker_id,))
                self.add_event(db,"worker_model_quality_downgraded",{"task_id":task_id,"worker_id":worker_id,"takeover_audit":True})
        assignment.update({"state":"submitted","result_digest":result_digest,
                           "result_json":json.dumps({**fields,"signature":signature},separators=(",",":")),
                           "lease_until":None,"envelope_json":"{}"})
        active=[a for a in snapshot.get("assignments",[]) if a.get("state")!="expired"]
        if all(a.get("state")=="submitted" for a in active):
            if snapshot.get("audit_required"):
                from collections import Counter
                counts=Counter(a.get("result_digest") for a in active)
                winning_digest,count=counts.most_common(1)[0]
                if count>len(active)//2:
                    winners=[a for a in active if a.get("result_digest")==winning_digest]
                    chosen=next((a for a in winners if a.get("role")=="primary"),winners[0])
                    snapshot["status"]="complete"
                    snapshot["result"]=json.loads(chosen["result_json"])
                else:
                    snapshot["status"]="rejected"
                    snapshot["error"]="no majority result during replica takeover"
            else:
                primary=next((a for a in active if a.get("role")=="primary"),active[0])
                snapshot["status"]="complete"
                snapshot["result"]=json.loads(primary["result_json"])
            snapshot["settlement_pending"]=True
            snapshot["recovered_by"]=self.coordinator_id
            snapshot["recovery_note"]="result recovered; point escrow and reputation require origin reconciliation"
            db.execute("UPDATE replica_takeovers SET state='completed' WHERE task_id=? AND origin_coord_id=?",
                       (task_id,row["origin_coord_id"]))
        db.execute("UPDATE task_replicas SET snapshot_json=?,updated_at=? WHERE task_id=? AND origin_coord_id=?",
                   (json.dumps(snapshot,separators=(",",":")),time.time(),task_id,row["origin_coord_id"]))
        return 202 if snapshot.get("status")=="running" else 200,{"task_id":task_id,"status":snapshot.get("status"),
                                                                      "settlement_pending":snapshot.get("settlement_pending",False)}

    def delete_replica(self, db, body, peer_id):
        """Delete only the replica owned by the authenticated origin coordinator."""
        task_id=self._id(body.get("task_id"),"task_id")
        db.execute("DELETE FROM task_replicas WHERE task_id=? AND origin_coord_id=?",(task_id,peer_id))
        deleted=db.execute("SELECT changes()").fetchone()[0] > 0
        db.execute("DELETE FROM replica_takeovers WHERE task_id=? AND origin_coord_id=?",(task_id,peer_id))
        return 200,{"ok":True,"deleted":deleted}

    def accept_federated_ack(self, db, body, peer_id):
        task_id=self._id(body.get("task_id"),"task_id")
        owner=self._id(body.get("owner_id"),"owner_id")
        row=db.execute("SELECT owner_id,status FROM tasks WHERE task_id=?",(task_id,)).fetchone()
        if not row or row["owner_id"]!=owner or row["status"]!="complete":
            raise ApiError(404,"completed task not found for federated acknowledgement")
        db.execute("UPDATE tasks SET result_json=NULL WHERE task_id=?",(task_id,))
        db.execute("DELETE FROM task_replicas WHERE task_id=?",(task_id,))
        for url in self.peers:
            self.enqueue_federation(db,url,"/v1/federation/replica-delete",{"task_id":task_id})
        self.add_event(db,"federated_result_acknowledged",{"task_id":task_id,"owner_id":owner,"peer_id":peer_id})
        return 200,{"ok":True,"deleted":True}

    def accept_dispatch(self, db, body, peer_id):
        declaration=body.get("declaration")
        if not isinstance(declaration,dict): raise ApiError(400,"missing signed task declaration")
        owner,signing=self._verify_federated_declaration(declaration)
        if declaration.get("privacy_mode")!="worker-visible": raise ApiError(422,"unsupported privacy mode in federation dispatch")
        task_id=self._id(declaration.get("task_id"),"task_id")
        origin_url=body.get("origin_coord_url")
        deadline=body.get("deadline")
        assignments=body.get("assignments")
        if not isinstance(origin_url,str) or not isinstance(deadline,(int,float)) or not isinstance(assignments,list) or not assignments:
            raise ApiError(400,"malformed federated dispatch")
        if origin_url.rstrip("/") != self.peer_urls_by_id.get(peer_id):
            raise ApiError(401,"dispatch origin URL does not match the pinned peer")
        existing_client=db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?",(owner,)).fetchone()
        if existing_client and (existing_client["encryption_public_key"]!=declaration["client_public_key"] or existing_client["signing_public_key"]!=signing):
            raise ApiError(409,"client identity key collision in federation")
        minimum=declaration.get("min_model_quality","basic")
        if minimum not in QUALITY_RANK:
            raise ApiError(400,"invalid minimum model quality")
        seen_worker_ids=set(); seen_devices=set(); seen_networks=set(); hosted_workers=[]
        for item in assignments:
            worker_id=self._id(item.get("worker_id"),"worker_id")
            hosted=db.execute("SELECT reputation,device_fingerprint,registration_ip,model_name,model_quantization,model_quality_tier FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
            if hosted and not meets_minimum(hosted["model_quality_tier"],minimum):
                raise ApiError(409,"assigned Worker does not meet the requested model quality")
            if not hosted:
                raise ApiError(404,"dispatch names a worker not hosted by this coordinator")
            device=hosted["device_fingerprint"] or worker_id
            network=("demo:"+worker_id) if self.allow_shared_ip_demo else (self.network_group(hosted["registration_ip"]) if self.admission_group_key else (hosted["registration_ip"] or worker_id))
            if worker_id in seen_worker_ids or device in seen_devices or network in seen_networks:
                raise ApiError(409,"federated assignment contains same-device or same-IP workers")
            seen_worker_ids.add(worker_id); seen_devices.add(device); seen_networks.add(network)
            hosted_workers.append((item,worker_id,hosted))
        db.execute("INSERT OR IGNORE INTO clients(owner_id,encryption_public_key,signing_public_key,registered_at) VALUES(?,?,?,?)",
                   (owner,declaration["client_public_key"],signing,time.time()))
        for item,worker_id,hosted in hosted_workers:
            if not self.worker_has_capacity(db,worker_id,hosted["reputation"]):
                raise ApiError(429,"worker admission limit reached; retry after current work or the hourly quota")
            if declaration.get("envelopes",{}).get(worker_id)!=item.get("envelope"):
                raise ApiError(400,"dispatch envelope is not covered by owner signature")
            db.execute("INSERT OR IGNORE INTO foreign_tasks(task_id,worker_id,role,origin_coord_id,origin_coord_url,owner_id,client_public_key,client_signing_public_key,envelope_json,deadline) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (task_id,worker_id,item["role"],peer_id,origin_url,owner,declaration["client_public_key"],signing,json.dumps(item["envelope"],separators=(",",":")),deadline))
        return 200,{"ok":True,"task_id":task_id,"assigned":len(assignments)}

    def accept_federated_result(self, db, body, peer_id):
        result=body.get("result")
        if not isinstance(result,dict): raise ApiError(400,"missing signed worker result")
        row=db.execute("SELECT home_coord_id FROM remote_workers WHERE worker_id=?",(result.get("worker_id"),)).fetchone()
        if not row or row["home_coord_id"]!=peer_id: raise ApiError(403,"result did not arrive from worker home coordinator")
        try:
            code,payload=self.submit_result(db,result["task_id"],result)
        except ApiError as exc:
            if exc.status==409: return 200,{"ok":True,"duplicate":True}
            raise
        return code,{"ok":True,"result":payload}

    def accept_federated_credit(self, db, body, peer_id):
        task_id=self._id(body.get("task_id"),"task_id")
        worker_id=self._id(body.get("worker_id"),"worker_id")
        amount=body.get("amount")
        if isinstance(amount,bool) or not isinstance(amount,int) or not 1<=amount<=100 or not db.execute("SELECT 1 FROM workers WHERE worker_id=?",(worker_id,)).fetchone():
            raise ApiError(400,"invalid remote worker credit")
        earned=db.execute("SELECT 1 FROM foreign_tasks WHERE task_id=? AND worker_id=? AND origin_coord_id=? AND state='complete' AND completed_at IS NOT NULL",(task_id,worker_id,peer_id)).fetchone()
        if not earned:
            raise ApiError(403,"points are credited only after this coordinator confirms a completed task")
        try: db.execute("INSERT INTO federation_credits(task_id,worker_id,amount) VALUES(?,?,?)",(task_id,worker_id,amount))
        except sqlite3.IntegrityError: return 200,{"ok":True,"duplicate":True}
        self.ensure_account(db,worker_id)
        db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?",(amount,worker_id))
        self.add_event(db,"federated_worker_credit",{"task_id":task_id,"worker_id":worker_id,"amount":amount,"origin":peer_id})
        return 200,{"ok":True,"credited":amount}

    def accept_federated_reputation(self, db, body, peer_id):
        task_id=self._id(body.get("task_id"),"task_id")
        worker_id=self._id(body.get("worker_id"),"worker_id")
        delta=body.get("delta")
        if delta not in (-0.15,-0.1,0.02) or not db.execute("SELECT 1 FROM workers WHERE worker_id=?",(worker_id,)).fetchone():
            raise ApiError(400,"invalid federated reputation update")
        earned=db.execute("SELECT 1 FROM foreign_tasks WHERE task_id=? AND worker_id=? AND origin_coord_id=? AND state='complete' AND completed_at IS NOT NULL",(task_id,worker_id,peer_id)).fetchone()
        if not earned: raise ApiError(403,"reputation changes require a completed task confirmed by this coordinator")
        try: db.execute("INSERT INTO federation_reputation(task_id,worker_id,delta) VALUES(?,?,?)",(task_id,worker_id,delta))
        except sqlite3.IntegrityError: return 200,{"ok":True,"duplicate":True}
        db.execute("UPDATE workers SET reputation=MIN(5.0,MAX(0.0,reputation+?)) WHERE worker_id=?",(delta,worker_id))
        db.execute("INSERT INTO reputation_changes(worker_id,task_id,delta,created_at) VALUES(?,?,?,?)",(worker_id,task_id,delta,time.time()))
        self.add_event(db,"federated_reputation_update",{"task_id":task_id,"worker_id":worker_id,"delta":delta,"origin":peer_id})
        return 200,{"ok":True,"reputation_updated":True}

    def accept_federated_quality_downgrade(self,db,body,peer_id):
        task_id=self._id(body.get("task_id"),"task_id")
        worker_id=self._id(body.get("worker_id"),"worker_id")
        if body.get("quality_tier")!="basic":
            raise ApiError(400,"only a downgrade to basic is accepted through this route")
        assignment=db.execute("SELECT state FROM foreign_tasks WHERE task_id=? AND worker_id=? AND origin_coord_id=?",
                              (task_id,worker_id,peer_id)).fetchone()
        if not assignment or assignment["state"] not in ("submitted","complete"):
            raise ApiError(403,"quality downgrade must reference a completed/forwarded foreign result")
        db.execute("UPDATE workers SET model_quality_tier='basic',model_quality_downgraded=1,model_profile_updated_at=? WHERE worker_id=?",(time.time(),worker_id))
        self.add_event(db,"federated_worker_model_quality_downgraded",{"task_id":task_id,"worker_id":worker_id,"origin":peer_id})
        return 200,{"worker_id":worker_id,"quality_tier":"basic","updated":True}

    def enqueue_federation(self, db, destination, path, payload):
        db.execute("INSERT INTO federation_outbox(destination,path,payload_json,created_at) VALUES(?,?,?,?)",
                   (destination,path,json.dumps(payload,separators=(",",":")),time.time()))

    def deliver_outbox(self):
        with self.lock, self.connect() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM federation_outbox ORDER BY id LIMIT 50")]
        for row in rows:
            try:
                payload=json.loads(row["payload_json"])
                post_json(row["destination"],row["path"],payload,
                          self.federation_key,self.coordinator_id,timeout=2.0)
                with self.lock, self.connect() as db:
                    if row["path"]=="/v1/federation/result":
                        result=payload.get("result",{})
                        db.execute("UPDATE foreign_tasks SET state='complete',envelope_json='{}',result_json=NULL,completed_at=? WHERE task_id=? AND worker_id=?",
                                   (time.time(),result.get("task_id"),result.get("worker_id")))
                    db.execute("DELETE FROM federation_outbox WHERE id=?",(row["id"],))
            except FederationError:
                with self.lock, self.connect() as db:
                    db.execute("UPDATE federation_outbox SET attempts=attempts+1 WHERE id=?",(row["id"],))

    def replicate_task(self, db, task_id, declaration=None):
        if not self.peers: return 0
        task=db.execute("SELECT owner_id,status,escrow,audit_required,deadline,result_json,error,client_device_group,client_network_group,min_model_quality,price_per_worker FROM tasks WHERE task_id=?",(task_id,)).fetchone()
        if not task: return
        assignments=[dict(r) for r in db.execute("SELECT worker_id,role,worker_coord_url,state,lease_until,envelope_json,result_digest,reputation_eligible,assigned_model_name,assigned_quantization,assigned_quality_tier FROM task_workers WHERE task_id=?",(task_id,))]
        if declaration is None:
            # Task declaration remains stored in local encrypted task fields only until ACK;
            # callers that need replication pass the original signed declaration.
            return
        snapshot={"task_id":task_id,"owner_id":task["owner_id"],"origin_coord_url":self.public_url,"status":task["status"],"escrow":task["escrow"],
                  "audit_required":bool(task["audit_required"]),"deadline":task["deadline"],"assignments":assignments,
                  "client_device_group":task["client_device_group"],"client_network_group":task["client_network_group"],
                  "min_model_quality":task["min_model_quality"],"price_per_worker":task["price_per_worker"],
                  "result":json.loads(task["result_json"]) if task["result_json"] else None,"error":task["error"]}
        replica_declaration=declaration
        if task["status"] in ("complete","rejected","expired"):
            replica_declaration={**declaration,"envelopes":{},"terminal_sanitized":True}
        return self.broadcast_replica(db,{"declaration":replica_declaration,"snapshot":snapshot})

    def broadcast_replica(self, db, payload):
        if not self.peers: return 0
        delivered=0
        for url in self.peers:
            try:
                post_json(url,"/v1/federation/replica",payload,self.federation_key,self.coordinator_id)
                delivered+=1
            except FederationError:
                self.enqueue_federation(db,url,"/v1/federation/replica",payload)
        return delivered

    @staticmethod
    def _id(value, field):
        if not isinstance(value, str) or not value or len(value) > 128 or any(ord(c) < 33 for c in value):
            raise ApiError(400, f"invalid {field}")
        return value

    def authorize(self, method, target, headers, raw_body):
        """Verify replay-protected request signature. Only health/key bootstrap are public."""
        path = urlparse(target).path
        if (method == "GET" and path in ("/health", "/v1/network/health", "/v1/ledger/public-key", "/v1/coordinator/public-key", "/v1/network/parameters", "/v1/protocol")) or path in (
                "/v1/workers/register", "/v1/clients/register"):
            return None
        if path.startswith("/v1/federation/"):
            peer_id = headers.get("X-VAI-Federation-ID", "")
            expected_fingerprint = self.peer_fingerprints.get(peer_id)
            if not expected_fingerprint:
                raise ApiError(401, "coordinator is not in the pinned peer list")
            try:
                _, nonce = verify_federation_request(method, target, headers, raw_body, expected_fingerprint)
            except FederationError as exc:
                raise ApiError(401, str(exc)) from exc
            if not peer_id or peer_id == self.coordinator_id:
                raise ApiError(401, "invalid federation peer identity")
            with self.lock, self.connect() as db:
                db.execute("DELETE FROM auth_nonces WHERE seen_at<?",(time.time()-180,))
                try:
                    db.execute("INSERT INTO auth_nonces(role,key_id,nonce,seen_at) VALUES('federation',?,?,?)",
                               (peer_id, nonce, time.time()))
                except sqlite3.IntegrityError as exc:
                    raise ApiError(401, "federation request nonce was already used") from exc
            return "federation", peer_id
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
                if not row:
                    row = db.execute("SELECT signing_public_key FROM remote_workers WHERE worker_id=?", (key_id,)).fetchone()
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

    def _verify_registration_binding(self, db, role, identity_id, body, identity_signing, source_ip):
        device_pem=body.get("device_public_key","")
        fields={k:body[k] for k in body if k not in ("proof","device_proof")}
        try:
            device=load_ed25519_public(device_pem)
            device_message={"role":role,"identity_id":identity_id,"device_public_key":device_pem}
            device.verify(unb64(body.get("device_proof","")),canonical_json(device_message))
            identity_signing.verify(unb64(body.get("proof","")),canonical_json(fields))
        except Exception as exc:
            raise ApiError(401,"identity/device binding proof is invalid") from exc
        fingerprint=public_key_fingerprint(device_pem)
        binding=db.execute("SELECT device_fingerprint FROM identity_bindings WHERE role=? AND identity_id=?",(role,identity_id)).fetchone()
        if binding and binding["device_fingerprint"]!=fingerprint:
            raise ApiError(409,"identity is already bound to a different device key")
        claimed=db.execute("SELECT identity_id FROM identity_bindings WHERE role=? AND device_fingerprint=?",(role,fingerprint)).fetchone()
        if claimed and claimed["identity_id"]!=identity_id:
            raise ApiError(409,"this device is already bound to another identity; identity rotation requires an explicit recovery process")
        if not binding:
            cutoff=time.time()-3600
            db.execute("DELETE FROM registration_attempts WHERE created_at<?",(cutoff,))
            count=db.execute("SELECT COUNT(*) FROM registration_attempts WHERE source_ip=? AND role=? AND created_at>?",(source_ip,role,cutoff)).fetchone()[0]
            if count>=5:
                raise ApiError(429,"registration limit reached for this network; try again later")
            db.execute("INSERT INTO registration_attempts(source_ip,role,identity_id,created_at) VALUES(?,?,?,?)",(source_ip,role,identity_id,time.time()))
            db.execute("INSERT INTO identity_bindings(role,identity_id,device_fingerprint,registered_at) VALUES(?,?,?,?)",(role,identity_id,fingerprint,time.time()))
        return fingerprint

    def accept_worker_attestation(self, db, worker_id, proof):
        if not db.execute("SELECT 1 FROM workers WHERE worker_id=?",(worker_id,)).fetchone():
            raise ApiError(404,"worker is not registered")
        if not self.attestation_roots or not self.allowed_measurements:
            raise ApiError(403,"attestation roots and measurement allowlist are not configured")
        challenge=db.execute("SELECT nonce,issued_at,consumed FROM attestation_challenges WHERE worker_id=?",(worker_id,)).fetchone()
        if not challenge or challenge["consumed"] or time.time()-challenge["issued_at"]>120:
            raise ApiError(401,"attestation challenge is missing, expired or already consumed")
        try:
            verified=verify_attestation(proof,self.attestation_roots,self.allowed_measurements,challenge["nonce"],
                                        allow_simulated=self.allow_simulated_attestation,max_age_seconds=120)
        except AttestationError as exc:
            raise ApiError(401,f"worker attestation rejected: {exc}") from exc
        db.execute("UPDATE attestation_challenges SET consumed=1 WHERE worker_id=?",(worker_id,))
        db.execute("UPDATE workers SET attested_until=?,attestation_measurement=?,attestation_simulated=? WHERE worker_id=?",
                   (time.time()+120,verified.measurement,int(verified.simulated),worker_id))
        self.add_event(db,"worker_attested",{"worker_id":worker_id,"measurement":verified.measurement,"simulated":verified.simulated})
        return 200,{"worker_id":worker_id,"attested":True,"measurement":verified.measurement,
                    "simulated":verified.simulated,"valid_for_seconds":120}

    def register_worker(self, db, body, source_ip="local"):
        worker_id = self._id(body.get("worker_id"), "worker_id")
        enc, signing = body.get("encryption_public_key", ""), body.get("signing_public_key", "")
        fields = {k: body[k] for k in body if k not in ("proof","device_proof")}
        try:
            from .crypto import load_rsa_public
            load_rsa_public(enc)
            pub = load_ed25519_public(signing)
            device_fingerprint=self._verify_registration_binding(db,"worker",worker_id,body,pub,source_ip)
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(401, "worker registration proof is invalid") from exc
        existing = db.execute("SELECT encryption_public_key,signing_public_key FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        if existing and (existing["encryption_public_key"] != enc or existing["signing_public_key"] != signing):
            raise ApiError(409, "worker key rotation is not supported; refusing key replacement")
        db.execute("INSERT INTO workers(worker_id,encryption_public_key,signing_public_key,last_seen,reputation,registration_ip,device_fingerprint) VALUES(?,?,?,?,0.0,?,?) ON CONFLICT(worker_id) DO UPDATE SET last_seen=excluded.last_seen,registration_ip=excluded.registration_ip,device_fingerprint=excluded.device_fingerprint",
                   (worker_id, enc, signing, time.time(),source_ip,device_fingerprint))
        self.ensure_account(db, worker_id)
        self.add_event(db, "worker_registered", {"worker_id": worker_id,"device_fingerprint":device_fingerprint})
        return 200, {"worker_id": worker_id, "registered": True, "reputation":0.0 if not existing else None}

    def register_client(self, db, body, source_ip="local"):
        owner = self._id(body.get("owner_id"), "owner_id")
        enc, signing = body.get("encryption_public_key", ""), body.get("signing_public_key", "")
        fields = {k:body[k] for k in body if k not in ("proof","device_proof")}
        try:
            from .crypto import load_rsa_public
            load_rsa_public(enc)
            pub = load_ed25519_public(signing)
            device_fingerprint=self._verify_registration_binding(db,"client",owner,body,pub,source_ip)
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(401, "client registration proof is invalid") from exc
        existing = db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?", (owner,)).fetchone()
        if existing and (existing["encryption_public_key"] != enc or existing["signing_public_key"] != signing):
            raise ApiError(409, "client key rotation is not supported; refusing key replacement")
        db.execute("INSERT INTO clients(owner_id,encryption_public_key,signing_public_key,registered_at) VALUES(?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET registered_at=excluded.registered_at",
                   (owner, enc, signing, time.time()))
        self.ensure_account(db, owner)
        return 200, {"owner_id": owner, "registered": True,"device_fingerprint":device_fingerprint}

    def reassign_offline_assignments(self, db, now=None):
        """Replace stale queued/leased assignees with unused local Workers without changing escrow."""
        now=time.time() if now is None else now
        rows=db.execute("SELECT tw.task_id,tw.worker_id,tw.role,t.owner_id,t.client_device_group,t.client_network_group,t.privacy_mode,t.deadline,t.declaration_json "
                        "FROM task_workers tw JOIN tasks t USING(task_id) "
                        "LEFT JOIN workers w ON w.worker_id=tw.worker_id "
                        "LEFT JOIN remote_workers rw ON rw.worker_id=tw.worker_id "
                        "WHERE tw.state IN ('queued','leased') AND t.status IN ('pending','running') AND t.deadline>? "
                        "AND COALESCE(w.last_seen,rw.last_seen,0)<=? "
                        "AND (tw.reassign_checked_at IS NULL OR tw.reassign_checked_at<=?) ORDER BY t.created_at",
                        (now,now-30,now-5)).fetchall()
        reassigned=0
        for item in rows:
            declaration=json.loads(item["declaration_json"] or "{}")
            envelopes=declaration.get("envelopes",{})
            if not isinstance(envelopes,dict):
                continue
            prior=db.execute("SELECT worker_id FROM task_workers WHERE task_id=?",(item["task_id"],)).fetchall()
            used_ids={row["worker_id"] for row in prior}
            devices=set(); networks=set()
            for row in prior:
                local=db.execute("SELECT device_fingerprint,registration_ip FROM workers WHERE worker_id=?",(row["worker_id"],)).fetchone()
                if local:
                    device=local["device_fingerprint"] or row["worker_id"]
                    if self.allow_shared_ip_demo:
                        network="demo:"+row["worker_id"]
                    elif self.admission_group_key:
                        network=self.network_group(local["registration_ip"])
                    else:
                        network=local["registration_ip"] or row["worker_id"]
                else:
                    remote=db.execute("SELECT device_fingerprint,network_group FROM remote_workers WHERE worker_id=?",(row["worker_id"],)).fetchone()
                    device=(remote["device_fingerprint"] if remote else "") or row["worker_id"]
                    network=(remote["network_group"] if remote else "") or row["worker_id"]
                devices.add(device); networks.add(network)
            candidates=[]
            for worker in db.execute("SELECT worker_id,reputation,registration_ip,device_fingerprint,attested_until,attestation_measurement,attestation_simulated FROM workers WHERE last_seen>?",(now-30,)):
                worker_id=worker["worker_id"]
                if worker_id in used_ids or worker_id not in envelopes or not self.worker_has_capacity(db,worker_id,worker["reputation"],now):
                    continue
                if item["privacy_mode"]=="confidential" and (not worker["attested_until"] or worker["attested_until"]<=now or (worker["attestation_simulated"] and not self.allow_simulated_attestation)):
                    continue
                device=worker["device_fingerprint"] or worker_id
                if self.allow_shared_ip_demo:
                    network="demo:"+worker_id
                elif self.admission_group_key:
                    network=self.network_group(worker["registration_ip"])
                else:
                    network=worker["registration_ip"] or worker_id
                if device in devices or network in networks:
                    continue
                affinity_network=self.network_group(worker["registration_ip"]) if worker["registration_ip"] else ""
                associated=(worker_id==item["owner_id"] or
                            bool(item["client_device_group"] and device==item["client_device_group"]) or
                            bool(item["client_network_group"] and affinity_network==item["client_network_group"]))
                affinity_known=bool(item["client_device_group"] or item["client_network_group"])
                candidates.append((worker,device,network,int(not associated and affinity_known)))
            if not candidates:
                db.execute("UPDATE task_workers SET reassign_checked_at=? WHERE task_id=? AND worker_id=? AND state IN ('queued','leased')",
                           (now,item["task_id"],item["worker_id"]))
                continue
            secrets.SystemRandom().shuffle(candidates)
            candidates.sort(key=lambda entry:entry[0]["reputation"])
            worker,device,network,reputation_eligible=candidates[0]
            old_id=item["worker_id"]
            db.execute("UPDATE task_workers SET state='expired',envelope_json='{}',lease_until=NULL,result_json=NULL WHERE task_id=? AND worker_id=? AND state IN ('queued','leased')",
                       (item["task_id"],old_id))
            if db.execute("SELECT changes()").fetchone()[0]!=1:
                continue
            db.execute("INSERT INTO task_workers(task_id,worker_id,role,worker_coord_url,envelope_json,reputation_eligible) VALUES(?,?,?,?,?,?)",
                       (item["task_id"],worker["worker_id"],item["role"],self.public_url,
                        json.dumps(envelopes[worker["worker_id"]],separators=(",",":")),reputation_eligible))
            self.add_event(db,"task_worker_reassigned",{"task_id":item["task_id"],"old_worker_id":old_id,
                                                           "new_worker_id":worker["worker_id"],"role":item["role"]})
            self.replicate_task(db,item["task_id"],declaration)
            reassigned+=1
        return reassigned

    def expire_tasks(self, db, now=None):
        now = time.time() if now is None else now
        self.reassign_offline_assignments(db,now)
        rows = db.execute("SELECT task_id,owner_id,escrow FROM tasks WHERE status IN ('pending','running') AND deadline<=?", (now,)).fetchall()
        for row in rows:
            db.execute("UPDATE tasks SET status='expired',error='task deadline elapsed',result_json=NULL,declaration_json=NULL WHERE task_id=?", (row["task_id"],))
            db.execute("UPDATE task_workers SET state='expired',envelope_json='{}',result_json=NULL,lease_until=NULL WHERE task_id=?", (row["task_id"],))
            db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?", (row["escrow"], row["owner_id"]))
            self.add_event(db, "task_timeout_refund", {"task_id": row["task_id"], "owner_id": row["owner_id"], "amount": row["escrow"]})
            for url in self.peers:
                self.enqueue_federation(db,url,"/v1/federation/replica-delete",{"task_id":row["task_id"]})
        expired_foreign=db.execute("SELECT task_id,worker_id FROM foreign_tasks WHERE deadline<=? AND state IN ('queued','leased')",(now,)).fetchall()
        for item in expired_foreign:
            db.execute("UPDATE foreign_tasks SET state='expired',envelope_json='{}',result_json=NULL WHERE task_id=? AND worker_id=?",(item["task_id"],item["worker_id"]))
        return len(rows)

    def handle(self, method, path, query, body, auth, source_ip="unknown"):
        self.refresh_governance()
        with self.lock, self.connect() as db:
            self.expire_tasks(db)
            role, principal = auth if auth else (None, None)
            if method == "GET" and path == "/health":
                return 200, {"ok": True, "service": "ventilating-ai-coordinator"}
            if method=="GET" and path=="/v1/protocol":
                from . import __version__
                return 200,{"protocol_version":PROTOCOL_VERSION,"software_version":__version__,"coordinator_id":self.coordinator_id}
            if method=="GET" and path=="/v1/network/parameters":
                active_config=self.governance_config if self.governance_version else None
                if active_config:
                    active_config={key:active_config[key] for key in ("format_version","version","effective_at","parameters","signature")}
                return 200,{"active_version":self.governance_version,"governance":active_config,
                            "parameters":self.network_parameters,"effective_at":active_config.get("effective_at") if active_config else None}
            if method == "GET" and path == "/v1/network/health":
                local_online=db.execute("SELECT COUNT(*) FROM workers WHERE last_seen>?",(time.time()-30,)).fetchone()[0]
                remote_online=db.execute("SELECT COUNT(*) FROM remote_workers WHERE last_seen>?",(time.time()-45,)).fetchone()[0]
                since=time.time()-24*3600
                completed=db.execute("SELECT COUNT(*) FROM tasks WHERE status='complete' AND created_at>=?",(since,)).fetchone()[0]
                failed=db.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('expired','rejected') AND created_at>=?",(since,)).fetchone()[0]
                terminal=completed+failed
                return 200,{"online_nodes":local_online+remote_online,"tasks_succeeded":completed,
                            "tasks_failed":failed,"tasks_total":terminal,
                            "success_rate":round(completed/terminal,4) if terminal else None,
                            "task_metrics_scope":"this coordinator; no task content or identities",
                            "window_hours":24,"generated_at":int(time.time())}
            if method == "GET" and path == "/v1/coordinator/public-key":
                return 200, {"coordinator_id":self.coordinator_id,
                              "public_key":public_pem(self.federation_key.public_key()),
                              "fingerprint":self.federation_fingerprint}
            if method == "GET" and path == "/v1/ledger/public-key":
                return 200, {"public_key": public_pem(self.ledger_key.public_key())}
            if path == "/v1/federation/snapshot" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_snapshot(db, body, principal)
            if path == "/v1/federation/dispatch" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_dispatch(db, body, principal)
            if path == "/v1/federation/replica" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_replica(db, body, principal)
            if path == "/v1/federation/replica-delete" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.delete_replica(db, body, principal)
            if path == "/v1/federation/ack" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_federated_ack(db, body, principal)
            if path == "/v1/federation/result" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_federated_result(db, body, principal)
            if path == "/v1/federation/credit" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_federated_credit(db, body, principal)
            if path == "/v1/federation/reputation" and method == "POST":
                if role != "federation": raise ApiError(403, "federation authentication required")
                return self.accept_federated_reputation(db, body, principal)
            if path == "/v1/federation/model-quality" and method == "POST":
                if role != "federation": raise ApiError(403,"federation authentication required")
                return self.accept_federated_quality_downgrade(db,body,principal)
            if method == "GET" and path == "/v1/ledger":
                after = int((query.get("after") or ["0"])[0])
                rows = db.execute("SELECT seq,event_json,signature,event_hash FROM ledger WHERE seq>? ORDER BY seq LIMIT 500", (after,)).fetchall()
                return 200, {"events": [dict(r) for r in rows]}
            if method == "GET" and path == "/v1/workers":
                if role != "client": raise ApiError(403, "client signature required")
                now = time.time()
                local = [dict(r) for r in db.execute("SELECT worker_id,encryption_public_key,signing_public_key,reputation,last_seen,device_fingerprint,registration_ip,attested_until,attestation_measurement,attestation_simulated,model_name,model_quantization,model_quality_tier FROM workers WHERE last_seen>?", (now-30,))]
                for item in local:
                    registration_ip=item.pop("registration_ip","")
                    item["network_group"]=("demo:"+item["worker_id"]) if self.allow_shared_ip_demo else (self.network_group(registration_ip) or item["worker_id"])
                    item["home_coord_id"] = self.coordinator_id
                    item["home_coord_url"] = self.public_url
                remote = [dict(r) for r in db.execute("SELECT worker_id,encryption_public_key,signing_public_key,reputation,last_seen,home_coord_id,home_coord_url,device_fingerprint,network_group,model_name,model_quantization,model_quality_tier FROM remote_workers WHERE last_seen>?", (now-45,))]
                ids = {w["worker_id"] for w in local}
                merged = local + [w for w in remote if w["worker_id"] not in ids]
                return 200, {"workers": sorted(merged, key=lambda w: (-w["reputation"], w["worker_id"]))}
            if method == "POST" and path == "/v1/workers/model-profile":
                if role!="node" or body.get("worker_id")!=principal:
                    raise ApiError(403,"registered Worker identity required")
                try:
                    profile=validate_profile(body.get("model_name"),body.get("quantization"),body.get("quality_tier"))
                except ValueError as exc:
                    raise ApiError(400,str(exc)) from exc
                existing=db.execute("SELECT model_quality_downgraded FROM workers WHERE worker_id=?",(principal,)).fetchone()
                if not existing:
                    raise ApiError(404,"Worker must register before publishing a model profile")
                effective_tier="basic" if existing["model_quality_downgraded"] else profile["quality_tier"]
                changed=db.execute("UPDATE workers SET model_name=?,model_quantization=?,model_quality_tier=?,model_profile_updated_at=?,last_seen=? WHERE worker_id=?",
                                   (profile["model_name"],profile["quantization"],effective_tier,time.time(),time.time(),principal)).rowcount
                if not changed:
                    raise ApiError(404,"Worker must register before publishing a model profile")
                profile["quality_tier"]=effective_tier
                self.add_event(db,"worker_model_profile_updated",{"worker_id":principal,"model_name":profile["model_name"],
                                                                    "quantization":profile["quantization"],"quality_tier":effective_tier})
                return 200,{"worker_id":principal,**profile,"self_reported":True}
            if method == "POST" and path == "/v1/workers/attestation/challenge":
                if role!="node" or not db.execute("SELECT 1 FROM workers WHERE worker_id=?",(principal,)).fetchone():
                    raise ApiError(403,"registered worker identity required")
                nonce=secrets.token_urlsafe(32)
                db.execute("INSERT INTO attestation_challenges(worker_id,nonce,issued_at,consumed) VALUES(?,?,?,0) ON CONFLICT(worker_id) DO UPDATE SET nonce=excluded.nonce,issued_at=excluded.issued_at,consumed=0",
                           (principal,nonce,time.time()))
                return 200,{"worker_id":principal,"nonce":nonce,"expires_in":120}
            if method == "POST" and path == "/v1/workers/attestation":
                if role!="node" or body.get("worker_id")!=principal:
                    raise ApiError(403,"attestation signer must be the registered worker")
                return self.accept_worker_attestation(db,principal,body.get("proof"))
            if method == "POST" and path == "/v1/workers/register":
                return self.register_worker(db, body, source_ip)
            if method == "POST" and path == "/v1/clients/register":
                return self.register_client(db, body, source_ip)
            if method == "POST" and path == "/v1/workers/heartbeat":
                worker_id = self._id(body.get("worker_id"), "worker_id")
                if role != "node" or principal != worker_id: raise ApiError(403, "node identity mismatch")
                changed = db.execute("UPDATE workers SET last_seen=?,registration_ip=? WHERE worker_id=?", (time.time(),source_ip, worker_id)).rowcount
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
            if method == "GET" and path.startswith("/v1/workers/") and path.endswith("/stats"):
                worker_id=path.split("/")[3]
                if role!="node" or principal!=worker_id: raise ApiError(403,"worker stats are available only to that signed-in node")
                worker=db.execute("SELECT reputation,last_seen FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
                if not worker: raise ApiError(404,"worker is not registered")
                self.ensure_account(db,worker_id)
                balance=db.execute("SELECT balance FROM accounts WHERE account_id=?",(worker_id,)).fetchone()[0]
                local_tasks=db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status='complete'",(worker_id,)).fetchone()[0]
                foreign_tasks=db.execute("SELECT COUNT(*) FROM foreign_tasks WHERE worker_id=? AND state='complete'",(worker_id,)).fetchone()[0]
                delta=db.execute("SELECT COALESCE(SUM(delta),0) FROM reputation_changes WHERE worker_id=? AND created_at>?",(worker_id,time.time()-30*86400)).fetchone()[0]
                return 200,{"worker_id":worker_id,"online":worker["last_seen"]>time.time()-30,
                            "completed_tasks":local_tasks+foreign_tasks,"points_earned":balance,
                            "reputation":worker["reputation"],"reputation_change_30d":round(delta,4),
                            "reputation_history_since":"0.4.0 upgrade"}
            if method == "GET" and path.startswith("/v1/workers/") and path.endswith("/balance"):
                worker_id=path.split("/")[3]
                if role not in ("node","client") or (role=="node" and principal!=worker_id): raise ApiError(403,"worker balance is available only to participants")
                self.ensure_account(db,worker_id)
                account=db.execute("SELECT balance FROM accounts WHERE account_id=?",(worker_id,)).fetchone()
                worker=db.execute("SELECT reputation FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
                if not worker: raise ApiError(404,"worker is not registered")
                return 200,{"account_id":worker_id,"balance":account[0],"reputation":worker[0]}
            if method == "GET" and path.startswith("/v1/accounts/") and path.endswith("/balance"):
                account = path.split("/")[3]
                if role != "client" or principal != account: raise ApiError(403, "client identity/account mismatch")
                self.ensure_account(db, account)
                row = db.execute("SELECT balance FROM accounts WHERE account_id=?", (account,)).fetchone()
                return 200, {"account_id": account, "balance": row[0]}
            if method == "POST" and path == "/v1/tasks":
                if role != "client" or body.get("owner_id") != principal: raise ApiError(403, "task owner does not match authenticated client")
                return self.submit_task(db, body, source_ip)
            if method == "POST" and path == "/v1/workers/claim":
                if role != "node" or body.get("worker_id") != principal: raise ApiError(403, "worker does not match authenticated node")
                return self.claim_task(db, body)
            if method=="POST" and path.startswith("/v1/tasks/") and path.endswith("/report"):
                if role!="client": raise ApiError(403,"client signature required to report a result")
                task_id=path.split("/")[3]
                if body.get("owner_id")!=principal: raise ApiError(403,"report owner does not match authenticated client")
                return self.report_worker_result(db,task_id,body,principal)
            if method=="POST" and path.startswith("/v1/workers/") and path.endswith("/appeals"):
                worker_id=path.split("/")[3]
                if role!="node" or principal!=worker_id: raise ApiError(403,"Worker signature required to appeal")
                return self.submit_worker_appeal(db,worker_id,body)
            if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/takeover"):
                task_id=path.split("/")[3]
                if role!="client" or principal!=body.get("owner_id"):
                    raise ApiError(403,"task owner signature required for failover activation")
                return self.activate_replica_takeover(db,task_id,principal)
            if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/result"):
                if role != "node": raise ApiError(403, "node signature required")
                task_id = path.split("/")[3]
                if body.get("worker_id") != principal: raise ApiError(403, "result signer does not match authenticated node")
                takeover=db.execute("SELECT state FROM replica_takeovers WHERE task_id=? ORDER BY activated_at DESC LIMIT 1",(task_id,)).fetchone()
                if takeover and takeover["state"]=="active": return self.submit_takeover_result(db,task_id,body)
                foreign = db.execute("SELECT 1 FROM foreign_tasks WHERE task_id=? AND worker_id=?", (task_id, principal)).fetchone()
                if foreign: return self.submit_foreign_result(db, task_id, body)
                return self.submit_result(db, task_id, body)
            if method == "POST" and path.startswith("/v1/tasks/") and path.endswith("/ack"):
                if role != "client": raise ApiError(403, "client signature required")
                return self.ack_result(db, path.split("/")[3], body, principal)
            if method == "GET" and path.startswith("/v1/tasks/"):
                if role != "client": raise ApiError(403, "client signature required")
                task_id = path.split("/")[3]
                owner = (query.get("owner") or [""])[0]
                row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if not row:
                    replica=db.execute("SELECT owner_id,snapshot_json FROM task_replicas WHERE task_id=? ORDER BY updated_at DESC LIMIT 1",(task_id,)).fetchone()
                    if not replica or replica["owner_id"]!=owner or owner!=principal: raise ApiError(404,"task or replica not found")
                    snap=json.loads(replica["snapshot_json"])
                    response={"task_id":task_id,"status":snap.get("status","replica_pending"),"audit_required":snap.get("audit_required",False),"escrow":snap.get("escrow",0),"assignments":snap.get("assignments",[]),"min_model_quality":snap.get("min_model_quality","basic"),"error":snap.get("error"),"replica":True,"takeover_active":snap.get("takeover_active",False),"settlement_pending":snap.get("settlement_pending",False),"recovered_by":snap.get("recovered_by"),"recovery_note":snap.get("recovery_note")}
                    if snap.get("result"): response["result"]=snap["result"]
                    return 200,response
                if owner != row["owner_id"] or owner != principal: raise ApiError(403, "owner mismatch")
                assignments = db.execute("SELECT worker_id,role,state,attempts,result_digest,worker_coord_url,assigned_model_name,assigned_quantization,assigned_quality_tier FROM task_workers WHERE task_id=? ORDER BY role", (task_id,)).fetchall()
                response = {"task_id":task_id,"status":row["status"],"privacy_mode":row["privacy_mode"],"audit_required":bool(row["audit_required"]),"escrow":row["escrow"],"min_model_quality":row["min_model_quality"],"assignments":[dict(a) for a in assignments],"error":row["error"]}
                if row["result_json"]: response["result"] = json.loads(row["result_json"])
                return 200, response
            raise ApiError(404, "route not found")

    def worker_has_capacity(self, db, worker_id, reputation, now=None):
        now=time.time() if now is None else now
        active_local=db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status IN ('pending','running')",(worker_id,)).fetchone()[0]
        active_foreign=db.execute("SELECT COUNT(*) FROM foreign_tasks WHERE worker_id=? AND state IN ('queued','leased') AND deadline>?",(worker_id,now)).fetchone()[0]
        if reputation<0.5:
            concurrent_limit=self.network_parameters["low_reputation_concurrent_limit"]
            hourly_limit=self.network_parameters["low_reputation_hourly_limit"]
        elif reputation<1.0:
            concurrent_limit=self.network_parameters["standard_reputation_concurrent_limit"]
            hourly_limit=self.network_parameters["standard_reputation_hourly_limit"]
        else:
            concurrent_limit=self.network_parameters["high_reputation_concurrent_limit"]
            hourly_limit=self.network_parameters["high_reputation_hourly_limit"]
        if active_local+active_foreign>=concurrent_limit:
            return False
        completed_local=db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND t.status='complete' AND t.created_at>?",(worker_id,now-3600)).fetchone()[0]
        completed_foreign=db.execute("SELECT COUNT(*) FROM foreign_tasks WHERE worker_id=? AND state='complete' AND completed_at>?",(worker_id,now-3600)).fetchone()[0]
        return completed_local+completed_foreign<hourly_limit

    def submit_task(self, db, body, source_ip=""):
        task_id = self._id(body.get("task_id"), "task_id")
        owner = self._id(body.get("owner_id"), "owner_id")
        client_key = body.get("client_public_key", "")
        client_signing_key = body.get("client_signing_public_key", "")
        privacy_mode = body.get("privacy_mode")
        if privacy_mode not in ("worker-visible","confidential"):
            raise ApiError(422, "unsupported privacy mode; task rejected without downgrade")
        minimum_quality=body.get("min_model_quality","basic")
        if not isinstance(minimum_quality,str) or minimum_quality not in QUALITY_RANK:
            raise ApiError(400,"min_model_quality must be basic, standard, or high")
        client = db.execute("SELECT encryption_public_key,signing_public_key FROM clients WHERE owner_id=?", (owner,)).fetchone()
        if not client or client["encryption_public_key"] != client_key or client["signing_public_key"] != client_signing_key:
            raise ApiError(401, "task keys do not match registered client keys")
        binding=db.execute("SELECT device_fingerprint FROM identity_bindings WHERE role='client' AND identity_id=?",(owner,)).fetchone()
        client_device_group=binding["device_fingerprint"] if binding else ""
        client_network_group=self.network_group(source_ip) if source_ip and source_ip!="unknown" else ""
        envelopes = body.get("envelopes")
        if not isinstance(envelopes, dict) or not envelopes: raise ApiError(400, "envelopes must map worker IDs to encrypted task envelopes")
        signed_keys=("task_id","owner_id","client_public_key","client_signing_public_key","privacy_mode","envelopes")
        if "min_model_quality" in body:
            signed_keys=signed_keys+("min_model_quality",)
        task_fields = {k: body[k] for k in signed_keys}
        try:
            load_ed25519_public(client_signing_key).verify(unb64(body.get("signature", "")), canonical_json(task_fields))
        except Exception as exc:
            raise ApiError(401, "invalid signed task declaration") from exc
        if db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone(): raise ApiError(409, "task_id already exists")
        now=time.time()
        candidates=[]
        for row in db.execute("SELECT worker_id,reputation,registration_ip,device_fingerprint,attested_until,attestation_measurement,attestation_simulated,model_name,model_quantization,model_quality_tier FROM workers WHERE last_seen>?",(now-30,)):
            if row["worker_id"] not in envelopes or not self.worker_has_capacity(db,row["worker_id"],row["reputation"],now):
                continue
            if not meets_minimum(row["model_quality_tier"],minimum_quality):
                continue
            if privacy_mode=="confidential" and (not row["attested_until"] or row["attested_until"]<=now or (row["attestation_simulated"] and not self.allow_simulated_attestation)):
                continue
            candidates.append({"worker_id":row["worker_id"],"reputation":row["reputation"],"home_coord_id":self.coordinator_id,
                               "home_coord_url":self.public_url,"device_group":row["device_fingerprint"] or row["worker_id"],
                               "network_group":("demo:"+row["worker_id"]) if self.allow_shared_ip_demo else (self.network_group(row["registration_ip"]) if self.admission_group_key else (row["registration_ip"] or row["worker_id"])),
                               "affinity_network_group":self.network_group(row["registration_ip"]) if row["registration_ip"] else "",
                               "attestation_measurement":row["attestation_measurement"],"attestation_simulated":bool(row["attestation_simulated"]),
                               "model_name":row["model_name"],"model_quantization":row["model_quantization"],"model_quality_tier":row["model_quality_tier"]})
        if privacy_mode=="worker-visible":
            for row in db.execute("SELECT worker_id,reputation,home_coord_id,home_coord_url,device_fingerprint,network_group,model_name,model_quantization,model_quality_tier FROM remote_workers WHERE last_seen>?",(now-45,)):
                if row["worker_id"] in envelopes and row["worker_id"] not in {c["worker_id"] for c in candidates} and meets_minimum(row["model_quality_tier"],minimum_quality):
                    candidates.append({**dict(row),"device_group":row["device_fingerprint"] or row["worker_id"],
                                       "network_group":row["network_group"] or row["worker_id"],
                                       "affinity_network_group":row["network_group"],"attestation_simulated":False})
        if not candidates:
            if privacy_mode=="confidential":
                raise ApiError(409,"no online worker has a fresh, trusted attestation for the requested measurement")
            raise ApiError(409,f"no eligible online workers meet minimum model quality '{minimum_quality}'; check declarations, availability, envelopes, and capacity")
        workloads={c["worker_id"]:db.execute("SELECT COUNT(*) FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.worker_id=? AND (t.status IN ('pending','running') OR (t.status='complete' AND t.created_at>?))",(c["worker_id"],now-3600)).fetchone()[0] for c in candidates}
        if self.audit_probability >= 1.0:
            chosen=select_independent_workers(candidates,workloads,3)
            if len(chosen)<3:
                raise ApiError(409,"default majority verification requires three workers on distinct devices and network addresses")
            selected=[(chosen[0],"primary"),(chosen[1],"auditor_1"),(chosen[2],"auditor_2")]
            audit=True
        else:
            chosen=select_independent_workers(candidates,workloads,1)
            if not chosen:
                raise ApiError(409,"no independent eligible worker available")
            selected=[(chosen[0],"primary")]
            audit=False
            if len(candidates)>1 and random.random()<self.audit_probability:
                chosen_two=select_independent_workers(candidates,workloads,2)
                if len(chosen_two)==2:
                    selected.append((chosen_two[1],"auditor")); audit=True
        price_per_worker=self.network_parameters["worker_point_price"]
        fee=len(selected)*price_per_worker
        self.ensure_account(db,owner)
        balance=db.execute("SELECT balance FROM accounts WHERE account_id=?",(owner,)).fetchone()[0]
        if balance<fee: raise ApiError(402,f"insufficient points: need {fee}, have {balance}")
        if any(not isinstance(envelopes.get(c["worker_id"]),dict) for c,_ in selected): raise ApiError(400,"missing assigned worker envelope")
        deadline=now+self.task_timeout
        db.execute("UPDATE accounts SET balance=balance-? WHERE account_id=?",(fee,owner))
        db.execute("INSERT INTO tasks(task_id,owner_id,client_public_key,client_signing_public_key,client_device_group,client_network_group,privacy_mode,min_model_quality,price_per_worker,status,escrow,audit_required,created_at,deadline,declaration_json) VALUES(?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?)",
                   (task_id,owner,client_key,client_signing_key,client_device_group,client_network_group,privacy_mode,minimum_quality,price_per_worker,fee,int(audit),now,deadline,json.dumps(body,separators=(",",":"))))
        for candidate,role_name in selected:
            associated=(candidate["worker_id"]==owner or
                        bool(client_device_group and candidate.get("device_group")==client_device_group) or
                        bool(client_network_group and candidate.get("affinity_network_group")==client_network_group))
            db.execute("INSERT INTO task_workers(task_id,worker_id,role,worker_coord_url,envelope_json,reputation_eligible,assigned_model_name,assigned_quantization,assigned_quality_tier) VALUES(?,?,?,?,?,?,?,?,?)",
                       (task_id,candidate["worker_id"],role_name,candidate["home_coord_url"],
                        json.dumps(envelopes[candidate["worker_id"]],separators=(",",":")),int(not associated),
                        candidate["model_name"],candidate["model_quantization"],candidate["model_quality_tier"]))
        self.add_event(db,"task_escrowed",{"task_id":task_id,"owner_id":owner,"amount":fee,"workers":[c["worker_id"] for c,_ in selected],"audit":audit,"deadline":deadline})
        remote_groups={}
        for candidate,role_name in selected:
            if candidate["home_coord_url"].rstrip("/")==self.public_url: continue
            remote_groups.setdefault(candidate["home_coord_url"].rstrip("/"),[]).append({"worker_id":candidate["worker_id"],"role":role_name,"envelope":envelopes[candidate["worker_id"]]})
        dispatched_replicas=0
        for url,assignments in remote_groups.items():
            try:
                post_json(url,"/v1/federation/dispatch",{"origin_coord_url":self.public_url,"declaration":body,"deadline":deadline,"assignments":assignments},self.federation_key,self.coordinator_id)
                dispatched_replicas+=1
            except FederationError as exc:
                raise ApiError(503,"assigned peer unavailable; escrow transaction rolled back") from exc
        replicas=self.replicate_task(db,task_id,body)
        if self.peers and replicas+dispatched_replicas<1:
            raise ApiError(503,"no peer acknowledged durable task replica; escrow transaction rolled back")
        return 201,{"task_id":task_id,"status":"pending","fee":fee,"worker_point_price":price_per_worker,"audit_required":audit,"privacy_mode":privacy_mode,
                    "attestation_simulated":any(c.get("attestation_simulated",False) for c,_ in selected),
                    "assigned_workers":[c["worker_id"] for c,_ in selected],"assigned_coordinators":[c["home_coord_id"] for c,_ in selected],"deadline":deadline}

    def report_worker_result(self,db,task_id,body,owner_id):
        reason=body.get("reason_code")
        details=body.get("details","")
        worker_id=self._id(body.get("worker_id"),"worker_id")
        if reason not in ("incorrect_result","unsafe_output","policy_violation","other"):
            raise ApiError(400,"reason_code must be incorrect_result, unsafe_output, policy_violation, or other")
        if not isinstance(details,str) or len(details)>1000:
            raise ApiError(400,"report details must be at most 1000 characters")
        task=db.execute("SELECT owner_id,status FROM tasks WHERE task_id=?",(task_id,)).fetchone()
        if not task or task["owner_id"]!=owner_id or task["status"]!="complete":
            raise ApiError(404,"completed task owned by this client not found")
        assignment=db.execute("SELECT result_digest FROM task_workers WHERE task_id=? AND worker_id=?",(task_id,worker_id)).fetchone()
        if not assignment or not assignment["result_digest"]:
            raise ApiError(404,"Worker has no recorded result for this task")
        report_id=secrets.token_urlsafe(18)
        try:
            db.execute("INSERT INTO abuse_reports(report_id,task_id,owner_id,worker_id,reason_code,details,result_digest,reputation_delta,status,created_at) VALUES(?,?,?,?,?,?,?,-0.1,'pending',?)",
                       (report_id,task_id,owner_id,worker_id,reason,details,assignment["result_digest"],time.time()))
        except sqlite3.IntegrityError as exc:
            raise ApiError(409,"this client already reported this Worker result") from exc
        self.adjust_reputation(db,worker_id,-0.1,task_id)
        self.add_event(db,"worker_result_reported",{"report_id":report_id,"task_id":task_id,"worker_id":worker_id,"owner_id":owner_id,"delta":-0.1})
        return 201,{"report_id":report_id,"status":"pending","worker_id":worker_id,"reputation_delta":-0.1}

    def submit_worker_appeal(self,db,worker_id,body):
        report_id=self._id(body.get("report_id"),"report_id")
        statement=body.get("statement")
        if not isinstance(statement,str) or not statement.strip() or len(statement)>2000:
            raise ApiError(400,"appeal statement must be 1..2000 characters")
        report=db.execute("SELECT worker_id,status,task_id FROM abuse_reports WHERE report_id=?",(report_id,)).fetchone()
        if not report or report["worker_id"]!=worker_id:
            raise ApiError(404,"appealable report not found for this Worker")
        if report["status"]!="pending":
            raise ApiError(409,"report is not awaiting an appeal")
        appeal_id=secrets.token_urlsafe(18)
        db.execute("INSERT INTO worker_appeals(appeal_id,report_id,worker_id,statement,created_at) VALUES(?,?,?,?,?)",
                   (appeal_id,report_id,worker_id,statement.strip(),time.time()))
        db.execute("UPDATE abuse_reports SET status='appealed' WHERE report_id=?",(report_id,))
        self.add_event(db,"worker_appeal_submitted",{"appeal_id":appeal_id,"report_id":report_id,"worker_id":worker_id})
        return 201,{"appeal_id":appeal_id,"report_id":report_id,"status":"pending_review"}

    def claim_task(self, db, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        worker=db.execute("SELECT worker_id FROM workers WHERE worker_id=? AND last_seen>?",(worker_id,time.time()-30)).fetchone()
        if not worker: raise ApiError(403,"worker is not registered or heartbeat expired")
        now=time.time()
        row=db.execute("SELECT tw.task_id,tw.role,tw.envelope_json,t.client_public_key,t.privacy_mode,w.attested_until,w.attestation_measurement,w.attestation_simulated FROM task_workers tw JOIN tasks t USING(task_id) JOIN workers w ON w.worker_id=tw.worker_id WHERE tw.worker_id=? AND t.status IN ('pending','running') AND (tw.state='queued' OR (tw.state='leased' AND tw.lease_until<?)) AND (t.privacy_mode!='confidential' OR (w.attested_until>? AND (w.attestation_simulated=0 OR ?=1))) ORDER BY t.created_at LIMIT 1",(worker_id,now,now,int(self.allow_simulated_attestation))).fetchone()
        if row:
            db.execute("UPDATE task_workers SET state='leased',lease_until=?,attempts=attempts+1 WHERE task_id=? AND worker_id=?",(now+300,row["task_id"],worker_id))
            db.execute("UPDATE tasks SET status='running' WHERE task_id=? AND status='pending'",(row["task_id"],))
            return 200,{"task":{"task_id":row["task_id"],"worker_id":worker_id,"role":row["role"],"envelope":json.loads(row["envelope_json"]),"client_public_key":row["client_public_key"],"privacy_mode":row["privacy_mode"],"attestation_simulated":bool(row["attestation_simulated"]),"attestation_measurement":row["attestation_measurement"]}}
        takeover_task=self.claim_replica_takeover(db,worker_id,time.time())
        if takeover_task:
            return 200,{"task":takeover_task}
        foreign = db.execute("SELECT task_id,role,envelope_json,client_public_key,deadline FROM foreign_tasks WHERE worker_id=? AND state IN ('queued','leased') AND deadline>? AND (state='queued' OR lease_until<?) ORDER BY rowid LIMIT 1",(worker_id,time.time(),time.time())).fetchone()
        if not foreign: return 200,{"task":None}
        db.execute("UPDATE foreign_tasks SET state='leased',lease_until=?,attempts=attempts+1 WHERE task_id=? AND worker_id=?",(time.time()+300,foreign["task_id"],worker_id))
        return 200,{"task":{"task_id":foreign["task_id"],"worker_id":worker_id,"role":foreign["role"],"envelope":json.loads(foreign["envelope_json"]),"client_public_key":foreign["client_public_key"],"privacy_mode":"worker-visible","attestation_simulated":False}}

    def submit_foreign_result(self, db, task_id, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        row=db.execute("SELECT * FROM foreign_tasks WHERE task_id=? AND worker_id=?",(task_id,worker_id)).fetchone()
        if not row: raise ApiError(403,"foreign worker assignment not found")
        if row["state"]=="submitted" or row["state"]=="complete": raise ApiError(409,"foreign result already submitted")
        if row["deadline"]<=time.time(): raise ApiError(410,"federated task deadline elapsed")
        result_digest=body.get("result_digest",""); package=body.get("encrypted_result"); signature=body.get("signature","")
        if not isinstance(result_digest,str) or len(result_digest)!=64 or not isinstance(package,dict): raise ApiError(400,"malformed result")
        worker=db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
        fields={"task_id":task_id,"worker_id":worker_id,"result_digest":result_digest,"encrypted_result":package}
        profile_keys=("model_name","quantization","quality_tier")
        if any(key in body for key in profile_keys):
            if not all(key in body for key in profile_keys): raise ApiError(400,"incomplete runtime model profile")
            try: observed=validate_profile(body["model_name"],body["quantization"],body["quality_tier"])
            except ValueError as exc: raise ApiError(400,"invalid runtime model profile") from exc
            fields.update({"model_name":observed["model_name"],"quantization":observed["quantization"],"quality_tier":observed["quality_tier"]})
        try: load_ed25519_public(worker[0]).verify(unb64(signature),canonical_json(fields))
        except Exception as exc: raise ApiError(401,"invalid worker result signature") from exc
        record={**fields,"signature":signature}
        db.execute("UPDATE foreign_tasks SET state='submitted',result_json=?,result_digest=?,lease_until=NULL WHERE task_id=? AND worker_id=?",
                   (json.dumps(record,separators=(",",":")),result_digest,task_id,worker_id))
        self.enqueue_federation(db,row["origin_coord_url"],"/v1/federation/result",
                                {"result":record,"origin_coord_id":row["origin_coord_id"]})
        self.add_event(db,"federated_result_queued",{"task_id":task_id,"worker_id":worker_id,"origin":row["origin_coord_id"]})
        return 202,{"task_id":task_id,"status":"forward_pending"}

    def award_worker(self, db, task_id, worker_id, coord_url, amount=1):
        if coord_url and coord_url.rstrip("/") != self.public_url:
            self.enqueue_federation(db,coord_url,"/v1/federation/credit",{"task_id":task_id,"worker_id":worker_id,"amount":amount,"origin_coord_id":self.coordinator_id})
        else:
            self.ensure_account(db,worker_id)
            db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?",(amount,worker_id))

    def adjust_reputation(self, db, worker_id, delta, task_id):
        db.execute("INSERT INTO reputation_changes(worker_id,task_id,delta,created_at) VALUES(?,?,?,?)",
                   (worker_id,task_id,delta,time.time()))
        local = db.execute("SELECT 1 FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        if local:
            if delta < 0:
                db.execute("UPDATE workers SET reputation=MAX(0.0,reputation+?) WHERE worker_id=?", (delta,worker_id))
            else:
                db.execute("UPDATE workers SET reputation=MIN(5.0,reputation+?) WHERE worker_id=?", (delta,worker_id))
        else:
            remote=db.execute("SELECT home_coord_url FROM remote_workers WHERE worker_id=?",(worker_id,)).fetchone()
            if remote:
                db.execute("UPDATE remote_workers SET reputation=MIN(5.0,MAX(0.0,reputation+?)) WHERE worker_id=?", (delta,worker_id))
                self.enqueue_federation(db,remote["home_coord_url"],"/v1/federation/reputation",
                                        {"task_id":task_id,"worker_id":worker_id,"delta":delta,"origin_coord_id":self.coordinator_id})

    def submit_result(self, db, task_id, body):
        worker_id=self._id(body.get("worker_id"),"worker_id")
        row=db.execute("SELECT tw.role,tw.state,tw.worker_coord_url,tw.reputation_eligible,tw.assigned_model_name,tw.assigned_quantization,tw.assigned_quality_tier,t.status,t.owner_id,t.audit_required,t.escrow,t.declaration_json,t.min_model_quality,t.price_per_worker FROM task_workers tw JOIN tasks t USING(task_id) WHERE tw.task_id=? AND tw.worker_id=?",(task_id,worker_id)).fetchone()
        if not row: raise ApiError(403,"worker is not assigned to this task")
        remote_assignment=row["worker_coord_url"] and row["worker_coord_url"].rstrip("/")!=self.public_url
        valid_lease=row["state"]=="leased" or (remote_assignment and row["state"]=="queued")
        if row["status"] not in ("pending","running") or not valid_lease: raise ApiError(409,"task result is no longer acceptable")
        result_digest=body.get("result_digest",""); package=body.get("encrypted_result"); signature=body.get("signature","")
        if not isinstance(result_digest,str) or len(result_digest)!=64 or not isinstance(package,dict): raise ApiError(400,"malformed result")
        worker=db.execute("SELECT signing_public_key FROM workers WHERE worker_id=?",(worker_id,)).fetchone()
        if not worker: worker=db.execute("SELECT signing_public_key FROM remote_workers WHERE worker_id=?",(worker_id,)).fetchone()
        if not worker: raise ApiError(401,"worker signing key is not known to this coordinator")
        fields={"task_id":task_id,"worker_id":worker_id,"result_digest":result_digest,"encrypted_result":package}
        profile_keys=("model_name","quantization","quality_tier")
        if any(key in body for key in profile_keys):
            if not all(key in body for key in profile_keys):
                raise ApiError(400,"incomplete runtime model profile")
            try:
                observed=validate_profile(body["model_name"],body["quantization"],body["quality_tier"])
            except ValueError as exc:
                raise ApiError(400,"invalid runtime model profile") from exc
            fields.update({"model_name":observed["model_name"],"quantization":observed["quantization"],"quality_tier":observed["quality_tier"]})
        else:
            observed=None
        try: load_ed25519_public(worker[0]).verify(unb64(signature),canonical_json(fields))
        except Exception as exc: raise ApiError(401,"invalid worker result signature") from exc
        if set(package)!={"nonce","ciphertext","wrapped_key"}: raise ApiError(400,"malformed encrypted result envelope")
        record={**fields,"signature":signature}
        if observed and random.random()<self.model_quality_audit_probability:
            mismatch=(observed["model_name"]!=row["assigned_model_name"] or
                      observed["quantization"]!=row["assigned_quantization"] or
                      observed["quality_tier"]!=row["assigned_quality_tier"])
            db.execute("INSERT OR REPLACE INTO model_quality_audits(task_id,worker_id,claimed_model_name,claimed_quantization,claimed_quality_tier,observed_model_name,observed_quantization,observed_quality_tier,mismatch,audited_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (task_id,worker_id,row["assigned_model_name"],row["assigned_quantization"],row["assigned_quality_tier"],observed["model_name"],observed["quantization"],observed["quality_tier"],int(mismatch),time.time()))
            if mismatch:
                db.execute("UPDATE task_workers SET reputation_eligible=0 WHERE task_id=? AND worker_id=?",(task_id,worker_id))
                db.execute("UPDATE workers SET model_quality_tier='basic',model_quality_downgraded=1,model_profile_updated_at=? WHERE worker_id=?",(time.time(),worker_id))
                db.execute("UPDATE remote_workers SET model_quality_tier='basic' WHERE worker_id=?",(worker_id,))
                if remote_assignment:
                    remote=db.execute("SELECT home_coord_url FROM remote_workers WHERE worker_id=?",(worker_id,)).fetchone()
                    if remote:
                        self.enqueue_federation(db,remote["home_coord_url"],"/v1/federation/model-quality",
                                                {"task_id":task_id,"worker_id":worker_id,"quality_tier":"basic","origin_coord_id":self.coordinator_id})
                self.add_event(db,"worker_model_quality_downgraded",{"task_id":task_id,"worker_id":worker_id,
                                                                       "claimed_model":row["assigned_model_name"],
                                                                       "observed_model":observed["model_name"]})
        db.execute("UPDATE task_workers SET state='submitted',result_json=?,result_digest=?,lease_until=NULL WHERE task_id=? AND worker_id=?",(json.dumps(record,separators=(",",":")),result_digest,task_id,worker_id))
        assignments=db.execute("SELECT worker_id,role,state,result_json,result_digest,worker_coord_url,reputation_eligible FROM task_workers WHERE task_id=? AND state!='expired'",(task_id,)).fetchall()
        declaration=json.loads(row["declaration_json"]) if row["declaration_json"] else None
        winners=[]
        settled_amount=1
        if row["audit_required"]:
            if any(a["state"]!="submitted" for a in assignments):
                self.replicate_task(db,task_id,declaration)
                return 202,{"task_id":task_id,"status":"running","message":"waiting for independent results"}
            from collections import Counter
            counts=Counter(a["result_digest"] for a in assignments)
            winning_digest,count=counts.most_common(1)[0]
            if count <= len(assignments)//2:
                db.execute("UPDATE tasks SET status='rejected',error='no majority result digest' WHERE task_id=?",(task_id,))
                db.execute("UPDATE task_workers SET state='rejected',envelope_json='{}',result_json=NULL WHERE task_id=?",(task_id,))
                db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?",(row["escrow"],row["owner_id"]))
                for assignment in assignments: self.adjust_reputation(db,assignment["worker_id"],-0.15,task_id)
                self.add_event(db,"task_rejected",{"task_id":task_id,"reason":"no_majority_digest","refunded":row["escrow"]})
                self.replicate_task(db,task_id,declaration)
                for url in self.peers:
                    self.enqueue_federation(db,url,"/v1/federation/replica-delete",{"task_id":task_id})
                db.execute("UPDATE tasks SET declaration_json=NULL WHERE task_id=?",(task_id,))
                return 200,{"task_id":task_id,"status":"rejected","refunded":row["escrow"]}
            winners=[a for a in assignments if a["result_digest"]==winning_digest]
            losers=[a for a in assignments if a["result_digest"]!=winning_digest]
            for assignment in winners:
                if assignment["reputation_eligible"]:
                    self.adjust_reputation(db,assignment["worker_id"],0.02,task_id)
                self.award_worker(db,task_id,assignment["worker_id"],assignment["worker_coord_url"],row["price_per_worker"])
            for assignment in losers:
                self.adjust_reputation(db,assignment["worker_id"],-0.15,task_id)
            settled_amount=len(winners)*row["price_per_worker"]
            refund=max(0,row["escrow"]-settled_amount)
            if refund:
                db.execute("UPDATE accounts SET balance=balance+? WHERE account_id=?",(refund,row["owner_id"]))
            primary=next((a for a in winners if a["role"]=="primary"),winners[0])
        else:
            primary=next(a for a in assignments if a["role"]=="primary")
            # Reputation is earned only on an audited majority result; this one-worker mode has no majority.
            settled_amount=row["price_per_worker"]
            self.award_worker(db,task_id,worker_id,row["worker_coord_url"],settled_amount)
        db.execute("UPDATE tasks SET status='complete',result_json=? WHERE task_id=?",(primary["result_json"],task_id))
        db.execute("UPDATE task_workers SET envelope_json='{}',result_json=NULL WHERE task_id=?",(task_id,))
        self.add_event(db,"task_settled",{"task_id":task_id,"workers":[a["worker_id"] for a in assignments],"amount":settled_amount,"refund":max(0,row["escrow"]-settled_amount),"majority":bool(row["audit_required"])})
        self.replicate_task(db,task_id,declaration)
        db.execute("UPDATE tasks SET declaration_json=NULL WHERE task_id=?",(task_id,))
        return 200,{"task_id":task_id,"status":"complete","settled":settled_amount,"refunded":max(0,row["escrow"]-settled_amount)}

    def ack_result(self, db, task_id, body, principal):
        row=db.execute("SELECT owner_id,status FROM tasks WHERE task_id=?",(task_id,)).fetchone()
        if not row:
            replica=db.execute("SELECT owner_id,origin_coord_id,snapshot_json FROM task_replicas WHERE task_id=? LIMIT 1",(task_id,)).fetchone()
            if not replica or replica["owner_id"]!=principal or body.get("owner_id")!=principal: raise ApiError(404,"task replica not found")
            snapshot=json.loads(replica["snapshot_json"])
            takeover=db.execute("SELECT state FROM replica_takeovers WHERE task_id=? AND origin_coord_id=?",
                                (task_id,replica["origin_coord_id"])).fetchone()
            if takeover:
                # Keep the recovery receipt for manual origin reconciliation; do not ACK
                # a task that the origin still considers pending or mutate its escrow.
                snapshot["client_acknowledged"]=True
                db.execute("UPDATE task_replicas SET snapshot_json=?,updated_at=? WHERE task_id=? AND origin_coord_id=?",
                           (json.dumps(snapshot,separators=(",",":")),time.time(),task_id,replica["origin_coord_id"]))
                return 200,{"task_id":task_id,"deleted":False,"replica":True,"settlement_pending":True}
            origin_url=snapshot.get("origin_coord_url")
            if origin_url:
                self.enqueue_federation(db,origin_url,"/v1/federation/ack",{"task_id":task_id,"owner_id":principal})
            db.execute("DELETE FROM task_replicas WHERE task_id=?",(task_id,))
            return 200,{"task_id":task_id,"deleted":True,"replica":True}
        if row["owner_id"]!=principal or body.get("owner_id")!=principal: raise ApiError(403,"owner mismatch")
        if row["status"]!="complete": raise ApiError(409,"task has no completed result to acknowledge")
        db.execute("UPDATE tasks SET result_json=NULL WHERE task_id=?",(task_id,))
        db.execute("DELETE FROM task_replicas WHERE task_id=?",(task_id,))
        for url in self.peers:
            self.enqueue_federation(db,url,"/v1/federation/replica-delete",{"task_id":task_id})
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
            parsed=urlparse(self.path)
            if parsed.path.startswith("/v1/"):
                mismatch=compatibility_error(self.headers.get("X-VAI-Protocol"))
                if mismatch:
                    mismatch["error_code"]="VAI-1426"
                    self._send(426,mismatch)
                    return
            length=int(self.headers.get("Content-Length","0"))
            if length>2_000_000: raise ApiError(413,"request too large")
            raw=self.rfile.read(length) if length else b""
            body=json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(body,dict): raise ApiError(400,"JSON body must be an object")
            auth=self.server.coordinator.authorize(self.command,self.path,self.headers,raw)
            query=parse_qs(parsed.query)
            source_ip=self.client_address[0]
            status,result=self.server.coordinator.handle(self.command,parsed.path,query,body,auth,source_ip)
            if self.command=="POST" and parsed.path=="/v1/workers/claim" and not result.get("task"):
                wait_seconds=min(20.0,max(0.0,float(body.get("wait_seconds",0))))
                deadline=time.monotonic()+wait_seconds
                while wait_seconds and time.monotonic()<deadline:
                    time.sleep(min(0.5,deadline-time.monotonic()))
                    status,result=self.server.coordinator.handle(self.command,parsed.path,query,body,auth,source_ip)
                    if result.get("task"):
                        break
            self._send(status,result)
        except ApiError as exc: self._send(exc.status,{"error_code":exc.code,"error":exc.message})
        except (ValueError,json.JSONDecodeError) as exc: self._send(400,{"error_code":"VAI-1400","error":f"invalid request: {exc}"})
        except BrokenPipeError: pass
        except Exception as exc:
            print(f"request failed: {type(exc).__name__}: {exc}"); self._send(500,{"error_code":"VAI-1500","error":"internal coordinator error"})
    do_GET=_handle
    do_POST=_handle


def maintenance(coordinator, stop):
    last_sync=0.0
    while not stop.wait(0.5):
        try:
            with coordinator.lock,coordinator.connect() as db:
                coordinator.expire_tasks(db)
            coordinator.deliver_outbox()
            if coordinator.peers and time.monotonic()-last_sync>=2.0:
                coordinator.sync_snapshot()
                last_sync=time.monotonic()
        except Exception as exc: print(f"maintenance error: {type(exc).__name__}",flush=True)


def main():
    import os
    from . import __version__
    parser=VAIArgumentParser(description=f"VentilatingAI {__version__} coordinator")
    add_accessibility_options(parser,low_memory=True)
    parser.add_argument("--version",action="version",version=f"VentilatingAI {__version__}")
    parser.add_argument("--host",default="127.0.0.1"); parser.add_argument("--port",type=int,default=8787)
    parser.add_argument("--db",type=Path,default=Path(".vai/coordinator.sqlite3")); parser.add_argument("--data-dir",type=Path,default=Path(".vai/coordinator"))
    parser.add_argument("--allow-dev-faucet",action="store_true",default=os.environ.get("VAI_ALLOW_DEV_FAUCET","0")=="1"); parser.add_argument("--audit-probability",type=float,default=1.0,help="default 1.0 requires three workers and a majority; lower values explicitly opt into weaker/cheaper verification")
    parser.add_argument("--task-timeout",type=float,default=300); parser.add_argument("--tls-cert",type=Path); parser.add_argument("--tls-key",type=Path)
    parser.add_argument("--coordinator-id",default="coord-local"); parser.add_argument("--public-url")
    parser.add_argument("--peers-file",type=Path,help="lines: URL COORDINATOR_ID sha256:PUBLIC_KEY_FINGERPRINT")
    parser.add_argument("--show-federation-fingerprint",action="store_true",help="create/load coordinator key and print its SHA-256 fingerprint")
    parser.add_argument("--attestation-roots",type=Path,help="PEM bundle of trusted attestation CA roots")
    parser.add_argument("--allowed-measurements-file",type=Path,help="one SHA-256 measurement per line")
    parser.add_argument("--allow-simulated-attestation",action="store_true",default=os.environ.get("VAI_ALLOW_SIMULATED_ATTESTATION","0")=="1",help="DANGER: explicit loopback-only demo mode; production rejects simulated proofs")
    parser.add_argument("--admission-group-key-file",type=Path,help="shared secret file used by peers to compare pseudonymous worker IP groups")
    parser.add_argument("--allow-shared-ip-demo",action="store_true",help="DANGER: loopback demo only; ignores shared-IP worker conflicts")
    parser.add_argument("--governance-config",type=Path,help="signed versioned network parameter file")
    parser.add_argument("--governance-public-key",type=Path,help="pinned Ed25519 governance authority public key")
    args=parser.parse_args()
    configure_cli(args)
    install_crash_reporter("coordinator")
    if bool(args.governance_config)!=bool(args.governance_public_key):
        parser.error("--governance-config and --governance-public-key must be provided together")
    governance_config=None
    if args.governance_config:
        try:
            governance_config=load_governance_file(args.governance_config,args.governance_public_key)
        except (OSError,ValueError) as exc:
            parser.error(f"signed network-governance config rejected: {exc}")
    if not 0<=args.audit_probability<=1: parser.error("--audit-probability must be between 0 and 1")
    if args.task_timeout<=0: parser.error("--task-timeout must be positive")
    if bool(args.tls_cert)!=bool(args.tls_key): parser.error("--tls-cert and --tls-key must be provided together")
    if (args.allow_simulated_attestation or args.allow_shared_ip_demo) and (not args.allow_dev_faucet or args.host not in ("127.0.0.1","::1","localhost")):
        parser.error("simulated attestation and shared-IP bypass require development faucet plus loopback bind")
    if args.show_federation_fingerprint:
        coordinator=Coordinator(args.db,args.data_dir,coordinator_id=args.coordinator_id)
        print(f"{coordinator.coordinator_id} sha256:{coordinator.federation_fingerprint}")
        return
    try:
        entries=read_seed_entries(args.peers_file)
        if any(not e.coordinator_id or not e.fingerprint for e in entries):
            parser.error("every peer entry must include URL, coordinator ID, and SHA-256 fingerprint")
        if len({e.coordinator_id for e in entries})!=len(entries):
            parser.error("peer coordinator IDs must be unique")
        peers=[e.url for e in entries]
        peer_fingerprints={e.coordinator_id:e.fingerprint for e in entries}
        peer_ids_by_url={e.url:e.coordinator_id for e in entries}
    except (OSError,ValueError) as exc: parser.error(str(exc))
    public_url=args.public_url or f"http://127.0.0.1:{args.port}"
    try:
        roots=[]
        if args.attestation_roots:
            roots=[cert.public_bytes(serialization.Encoding.PEM).decode("ascii") for cert in load_pem_certificates([args.attestation_roots.read_bytes()])]
        measurements=set()
        if args.allowed_measurements_file:
            measurements={line.strip() for line in args.allowed_measurements_file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")}
        group_key=args.admission_group_key_file.read_bytes() if args.admission_group_key_file else None
    except (OSError,AttestationError) as exc:
        parser.error(f"invalid attestation/admission configuration: {exc}")
    coordinator=Coordinator(args.db,args.data_dir,args.allow_dev_faucet,args.audit_probability,args.task_timeout,
                            args.coordinator_id,public_url,peers,peer_fingerprints,peer_ids_by_url,
                            roots,measurements,args.allow_simulated_attestation,group_key,args.allow_shared_ip_demo,governance_config)
    if args.low_memory:
        apply_coordinator_low_memory_profile(coordinator)
    if args.low_memory:
        print("Low-memory Coordinator mode: SQLite cache capped at 8 MiB; temp storage uses disk.",flush=True)
    if coordinator.allow_dev_faucet:
        print("\n!!! "+translate("coordinator_faucet_on",args.lang)+" Set VAI_ALLOW_DEV_FAUCET=0 to disable.\n",flush=True)
    else:
        print(translate("coordinator_faucet_off",args.lang),flush=True)
    if coordinator.allow_simulated_attestation:
        print("\n!!! SIMULATED ATTESTATION DEMO ENABLED: NOT TEE SECURITY !!!\n",flush=True)
    if coordinator.allow_shared_ip_demo:
        print("\n!!! SAME-IP ANTI-COLLUSION DISABLED FOR LOOPBACK DEMO ONLY !!!\n",flush=True)
    server=ThreadingHTTPServer((args.host,args.port),Handler); server.coordinator=coordinator
    scheme="http"
    if args.tls_cert:
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(args.tls_cert,args.tls_key)
        server.socket=context.wrap_socket(server.socket,server_side=True); scheme="https"
    stop=threading.Event(); sweeper=threading.Thread(target=maintenance,args=(coordinator,stop),daemon=True); sweeper.start()
    print(translate("coordinator_listening",args.lang,url=f"{scheme}://{args.host}:{args.port}"),flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        stop.set(); server.server_close(); sweeper.join(timeout=2)

if __name__=="__main__": main()
