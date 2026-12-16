import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from ventilating_ai.coordinator import Coordinator, Handler
from ventilating_ai.crypto import (
    b64, canonical_json, encrypt_for_worker, load_or_create_rsa,
    load_or_create_signing, load_rsa_public, public_pem,
)
from ventilating_ai.http_client import request_json
from ventilating_ai.node import process_one
from ventilating_ai.federation import read_seeds


TOKEN = "test-federation-token-that-is-long-enough-0001"


class FederatedCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        root = Path(self.temp.name)
        self.root = root
        self.a = Coordinator(root / "a.sqlite3", root / "a-keys", True, 0.0, 120,
                             "coord-a", "http://127.0.0.1:0", [], TOKEN)
        self.b = Coordinator(root / "b.sqlite3", root / "b-keys", True, 0.0, 120,
                             "coord-b", "http://127.0.0.1:0", [], TOKEN)
        self.server_a = self._server(self.a)
        self.server_b = self._server(self.b)
        self.a.public_url = f"http://127.0.0.1:{self.server_a.server_port}"
        self.b.public_url = f"http://127.0.0.1:{self.server_b.server_port}"
        self.a.peers = [self.b.public_url]
        self.b.peers = [self.a.public_url]
        self.threads = []
        for server in (self.server_a, self.server_b):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.threads.append(thread)
        self.worker_enc = load_or_create_rsa(root / "worker" / "enc")
        self.worker_sign = load_or_create_signing(root / "worker" / "sign")
        registration = {"worker_id": "worker-b",
                        "encryption_public_key": public_pem(self.worker_enc.public_key()),
                        "signing_public_key": public_pem(self.worker_sign.public_key())}
        registration["proof"] = b64(self.worker_sign.sign(canonical_json(registration)))
        with self.b.connect() as db:
            self.b.register_worker(db, registration)
        # Simulate peer anti-entropy after the worker is registered at B.
        self.b.sync_snapshot()
        with self.a.connect() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM remote_workers WHERE worker_id='worker-b'").fetchone())
            summary = db.execute("SELECT peer_id,ledger_seq FROM peer_summaries WHERE peer_id='coord-b'").fetchone()
            self.assertIsNotNone(summary)
            self.assertGreater(summary["ledger_seq"], 0)

    @staticmethod
    def _server(coordinator, port=0):
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        server.coordinator = coordinator
        return server

    def tearDown(self):
        for server in (self.server_a, self.server_b):
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)
        self.temp.cleanup()

    def test_seed_file_is_configurable_and_deduplicated(self):
        path = self.root / "seeds.txt"
        path.write_text("# seed list\nhttp://one.invalid:8787\n\nhttp://two.invalid:8788 # backup\nhttp://one.invalid:8787\n", encoding="utf-8")
        self.assertEqual(read_seeds(path), ["http://one.invalid:8787", "http://two.invalid:8788"])

    def test_remote_worker_dispatch_forwards_result_and_settles_at_home(self):
        root = Path(self.temp.name)
        client_enc = load_or_create_rsa(root / "client" / "enc")
        client_sign = load_or_create_signing(root / "client" / "sign")
        owner = "federated-alice"
        client_reg = {"owner_id": owner,
                      "encryption_public_key": public_pem(client_enc.public_key()),
                      "signing_public_key": public_pem(client_sign.public_key())}
        client_reg["proof"] = b64(client_sign.sign(canonical_json(client_reg)))
        request_json(self.a.public_url, "POST", "/v1/clients/register", client_reg)
        identity = ("client", owner, client_sign)
        with self.a.connect() as db:
            self.a.ensure_account(db, owner)
            db.execute("UPDATE accounts SET balance=5 WHERE account_id=?", (owner,))

        workers = request_json(self.a.public_url, "GET", "/v1/workers", identity=identity)[1]["workers"]
        worker = next(w for w in workers if w["worker_id"] == "worker-b")
        task_id = "federated-task-001"
        envelopes = {"worker-b": encrypt_for_worker(
            canonical_json({"prompt": "cross coordinator test"}), task_id, "worker-b",
            load_rsa_public(worker["encryption_public_key"]))}
        declaration = {"task_id": task_id, "owner_id": owner,
                       "client_public_key": public_pem(client_enc.public_key()),
                       "client_signing_public_key": public_pem(client_sign.public_key()),
                       "privacy_mode": "worker-visible", "envelopes": envelopes}
        declaration["signature"] = b64(client_sign.sign(canonical_json(declaration)))
        accepted = request_json(self.a.public_url, "POST", "/v1/tasks", declaration,
                                identity=identity)[1]
        self.assertEqual(accepted["assigned_coordinators"], ["coord-b"])
        self.assertEqual(accepted["fee"], 1)

        # The remote Worker claims at B and posts its signed, client-encrypted result there.
        process_one(self.b.public_url, "worker-b", self.worker_enc, self.worker_sign)
        # A goes down after execution; B keeps its result in the durable outbox and retries.
        down_url = self.a.public_url
        self.server_a.shutdown(); self.server_a.server_close(); self.threads[0].join(timeout=2)
        self.b.deliver_outbox()
        with self.b.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM federation_outbox WHERE path='/v1/federation/result'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT state FROM foreign_tasks WHERE task_id=?", (task_id,)).fetchone()[0], "submitted")
        # Recreate coordinator A from its SQLite/key files, then restore the same URL.
        down_port = self.server_a.server_port
        self.a = Coordinator(self.root / "a.sqlite3", self.root / "a-keys", True, 0.0, 120,
                             "coord-a", down_url, [self.b.public_url], TOKEN)
        self.server_a = self._server(self.a, down_port)
        thread = threading.Thread(target=self.server_a.serve_forever, daemon=True)
        thread.start(); self.threads[0] = thread
        self.b.deliver_outbox()
        self.a.deliver_outbox()  # return verified worker credit to its home coordinator

        status = request_json(self.a.public_url, "GET", f"/v1/tasks/{task_id}?owner={owner}",
                              identity=identity)[1]
        self.assertEqual(status["status"], "complete")
        with self.a.connect() as db:
            owner_balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (owner,)).fetchone()[0]
        with self.b.connect() as db:
            worker_balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", ("worker-b",)).fetchone()[0]
            reputation = db.execute("SELECT reputation FROM workers WHERE worker_id=?", ("worker-b",)).fetchone()[0]
            replica = db.execute("SELECT snapshot_json FROM task_replicas WHERE task_id=?", (task_id,)).fetchone()
            summary = replica is not None
        self.assertEqual(owner_balance, 4)
        self.assertEqual(worker_balance, 1)
        self.assertAlmostEqual(reputation, 1.02)
        self.assertTrue(summary)
        replica_snapshot=json.loads(replica["snapshot_json"])
        self.assertEqual(replica_snapshot["status"],"complete")
        self.assertTrue(all(item["envelope_json"] == "{}" for item in replica_snapshot["assignments"]))

        # The client can acknowledge from a replica coordinator; deletion propagates home.
        request_json(self.b.public_url, "POST", f"/v1/tasks/{task_id}/ack", {"owner_id": owner},
                    identity=identity)
        self.b.deliver_outbox()
        with self.a.connect() as db:
            self.assertIsNone(db.execute("SELECT result_json FROM tasks WHERE task_id=?", (task_id,)).fetchone()[0])


if __name__ == "__main__":
    unittest.main()
