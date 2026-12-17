import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from ventilating_ai.coordinator import Coordinator, Handler
from ventilating_ai.crypto import (
    b64, canonical_json, encrypt_for_worker, load_or_create_rsa,
    load_or_create_signing, load_rsa_public, public_pem,
)
from ventilating_ai.http_client import ApiClientError, request_json
from ventilating_ai.node import process_one
from ventilating_ai.federation import (FederationError, read_seeds, post_json,
                                         verify_coordinator_pin)


class FederatedCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        root = Path(self.temp.name)
        self.root = root
        self.a = Coordinator(root / "a.sqlite3", root / "a-keys", True, 0.0, 120,
                             "coord-a", "http://127.0.0.1:0", [])
        self.b = Coordinator(root / "b.sqlite3", root / "b-keys", True, 0.0, 120,
                             "coord-b", "http://127.0.0.1:0", [])
        self.server_a = self._server(self.a)
        self.server_b = self._server(self.b)
        self.a.public_url = f"http://127.0.0.1:{self.server_a.server_port}"
        self.b.public_url = f"http://127.0.0.1:{self.server_b.server_port}"
        self.a.peers = [self.b.public_url]
        self.b.peers = [self.a.public_url]
        self.a.peer_fingerprints = {"coord-b":self.b.federation_fingerprint}
        self.b.peer_fingerprints = {"coord-a":self.a.federation_fingerprint}
        self.a.peer_ids_by_url = {self.b.public_url:"coord-b"}; self.a.peer_urls_by_id={"coord-b":self.b.public_url}
        self.b.peer_ids_by_url = {self.a.public_url:"coord-a"}; self.b.peer_urls_by_id={"coord-a":self.a.public_url}
        self.threads = []
        for server in (self.server_a, self.server_b):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.threads.append(thread)
        self.worker_enc = load_or_create_rsa(root / "worker" / "enc")
        self.worker_sign = load_or_create_signing(root / "worker" / "sign")
        self.worker_device = load_or_create_signing(root / "worker" / "device")
        registration = {"worker_id": "worker-b",
                        "encryption_public_key": public_pem(self.worker_enc.public_key()),
                        "signing_public_key": public_pem(self.worker_sign.public_key()),
                        "device_public_key":public_pem(self.worker_device.public_key())}
        registration["proof"] = b64(self.worker_sign.sign(canonical_json(registration)))
        registration["device_proof"] = b64(self.worker_device.sign(canonical_json({"role":"worker","identity_id":"worker-b","device_public_key":registration["device_public_key"]})))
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

    def test_protocol_mismatch_returns_upgrade_required_and_supported_protocols(self):
        request=Request(self.a.public_url+"/v1/protocol",headers={"X-VAI-Protocol":"99"})
        with self.assertRaises(HTTPError) as caught:
            urlopen(request,timeout=2)
        self.assertEqual(caught.exception.code,426)
        payload=json.loads(caught.exception.read().decode("utf-8"))
        self.assertEqual(payload["code"],"protocol_incompatible")
        self.assertEqual(payload["error_code"],"VAI-1426")
        self.assertIn(1,payload["supported_protocols"])
        self.assertEqual(payload["required_protocol"],1)

    def test_http_errors_include_stable_user_facing_code(self):
        request=Request(self.a.public_url+"/v1/tasks/task-1?owner=alice",headers={"X-VAI-Protocol":"1"})
        with self.assertRaises(HTTPError) as caught:
            urlopen(request,timeout=2)
        payload=json.loads(caught.exception.read().decode("utf-8"))
        self.assertEqual(caught.exception.code,401)
        self.assertEqual(payload["error_code"],"VAI-1401")
        self.assertIn("error",payload)

    def test_replica_delete_is_scoped_to_authenticated_origin(self):
        with self.b.connect() as db:
            db.execute("INSERT INTO task_replicas(task_id,origin_coord_id,owner_id,snapshot_json,updated_at) VALUES(?,?,?,?,?)",
                       ("task-owned-by-a", "coord-a", "owner-a", "{}", 1.0))
            _, denied = self.b.delete_replica(db, {"task_id": "task-owned-by-a"}, "coord-c")
            self.assertFalse(denied["deleted"])
            self.assertIsNotNone(db.execute("SELECT 1 FROM task_replicas WHERE task_id='task-owned-by-a'").fetchone())
            _, deleted = self.b.delete_replica(db, {"task_id": "task-owned-by-a"}, "coord-a")
            self.assertTrue(deleted["deleted"])
            self.assertIsNone(db.execute("SELECT 1 FROM task_replicas WHERE task_id='task-owned-by-a'").fetchone())

    def test_seed_file_is_configurable_and_deduplicated(self):
        path = self.root / "seeds.txt"
        path.write_text("# url id fingerprint\nhttp://one.invalid:8787 coord-a " + "a"*64 + "\n\nhttp://two.invalid:8788 coord-b sha256:" + "b"*64 + " # backup\nhttp://one.invalid:8787 coord-a " + "a"*64 + "\n", encoding="utf-8")
        self.assertEqual(read_seeds(path), ["http://one.invalid:8787", "http://two.invalid:8788"])

    def test_seed_fingerprint_mismatch_is_rejected(self):
        with self.assertRaises(FederationError):
            verify_coordinator_pin(self.a.public_url,self.b.federation_fingerprint,expected_id="coord-a")

    def test_coordinator_impersonation_with_unpinned_key_is_rejected(self):
        attacker=load_or_create_signing(self.root / "attacker")
        with self.assertRaises(FederationError):
            post_json(self.a.public_url,"/v1/federation/snapshot",{"coordinator_id":"coord-b"},attacker,"coord-b")

    def test_worker_model_profile_is_signed_validated_and_federated(self):
        _,profile=request_json(self.b.public_url,"POST","/v1/workers/model-profile",
                                {"worker_id":"worker-b","model_name":"llama-3","quantization":"Q4_K_M","quality_tier":"high"},
                                identity=("node","worker-b",self.worker_sign))
        self.assertEqual(profile["quality_tier"],"high")
        self.assertTrue(profile["self_reported"])
        with self.b.connect() as db:
            db.execute("UPDATE workers SET model_quality_tier='basic',model_quality_downgraded=1 WHERE worker_id='worker-b'")
        _,locked=request_json(self.b.public_url,"POST","/v1/workers/model-profile",
                              {"worker_id":"worker-b","model_name":"llama-3","quantization":"Q4_K_M","quality_tier":"high"},
                              identity=("node","worker-b",self.worker_sign))
        self.assertEqual(locked["quality_tier"],"basic")
        self.b.sync_snapshot()
        with self.a.connect() as db:
            remote=db.execute("SELECT model_name,model_quantization,model_quality_tier FROM remote_workers WHERE worker_id='worker-b'").fetchone()
        self.assertEqual(tuple(remote),("llama-3","Q4_K_M","basic"))
        with self.assertRaises(ApiClientError):
            request_json(self.b.public_url,"POST","/v1/workers/model-profile",
                         {"worker_id":"worker-b","model_name":"bad","quantization":"Q4","quality_tier":"admin"},
                         identity=("node","worker-b",self.worker_sign))

    def test_worker_claim_uses_bounded_outbound_long_poll(self):
        import time
        started=time.monotonic()
        _,response=request_json(self.b.public_url,"POST","/v1/workers/claim",
                                {"worker_id":"worker-b","wait_seconds":0.25},
                                identity=("node","worker-b",self.worker_sign))
        elapsed=time.monotonic()-started
        self.assertIsNone(response["task"])
        self.assertGreaterEqual(elapsed,0.2)
        self.assertLess(elapsed,1.5)

    def test_replica_takeover_resumes_execution_but_keeps_settlement_pending(self):
        root=Path(self.temp.name)
        client_enc=load_or_create_rsa(root/"takeover-client"/"enc")
        client_sign=load_or_create_signing(root/"takeover-client"/"sign")
        client_device=load_or_create_signing(root/"takeover-client"/"device")
        owner="takeover-owner"
        registration={"owner_id":owner,"encryption_public_key":public_pem(client_enc.public_key()),
                      "signing_public_key":public_pem(client_sign.public_key()),
                      "device_public_key":public_pem(client_device.public_key())}
        registration["proof"]=b64(client_sign.sign(canonical_json(registration)))
        registration["device_proof"]=b64(client_device.sign(canonical_json({"role":"client","identity_id":owner,"device_public_key":registration["device_public_key"]})))
        request_json(self.a.public_url,"POST","/v1/clients/register",registration)
        identity=("client",owner,client_sign)
        with self.a.connect() as db:
            self.a.ensure_account(db,owner)
            db.execute("UPDATE accounts SET balance=5 WHERE account_id=?",(owner,))
        worker=request_json(self.a.public_url,"GET","/v1/workers",identity=identity)[1]["workers"][0]
        task_id="takeover-pending-task"
        envelope=encrypt_for_worker(canonical_json({"prompt":"failover exercise"}),task_id,"worker-b",
                                    load_rsa_public(worker["encryption_public_key"]))
        declaration={"task_id":task_id,"owner_id":owner,"client_public_key":public_pem(client_enc.public_key()),
                     "client_signing_public_key":public_pem(client_sign.public_key()),"privacy_mode":"worker-visible",
                     "envelopes":{"worker-b":envelope}}
        declaration["signature"]=b64(client_sign.sign(canonical_json(declaration)))
        accepted=request_json(self.a.public_url,"POST","/v1/tasks",declaration,identity=identity)[1]
        self.assertEqual(accepted["assigned_workers"],["worker-b"])
        with self.assertRaises(ApiClientError) as caught:
            request_json(self.b.public_url,"POST",f"/v1/tasks/{task_id}/takeover",{"owner_id":owner},identity=identity)
        self.assertIn("reachable",str(caught.exception))

        # Simulate an origin crash. The replica is activated only by the owner and after
        # the peer health endpoint becomes unreachable.
        self.server_a.shutdown(); self.server_a.server_close(); self.threads[0].join(timeout=2)
        _,takeover=request_json(self.b.public_url,"POST",f"/v1/tasks/{task_id}/takeover",{"owner_id":owner},identity=identity)
        self.assertEqual(takeover["takeover"],"active")
        self.assertTrue(takeover["settlement_pending"])
        process_one(self.b.public_url,"worker-b",self.worker_enc,self.worker_sign)
        recovered=request_json(self.b.public_url,"GET",f"/v1/tasks/{task_id}?owner={owner}",identity=identity)[1]
        self.assertEqual(recovered["status"],"complete")
        self.assertTrue(recovered["settlement_pending"])
        self.assertEqual(recovered["recovered_by"],"coord-b")
        with self.a.connect() as db:
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE task_id=?",(task_id,)).fetchone()[0],"pending")
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(owner,)).fetchone()[0],4)
        with self.b.connect() as db:
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id='worker-b'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT reputation FROM workers WHERE worker_id='worker-b'").fetchone()[0],0.0)
        ack=request_json(self.b.public_url,"POST",f"/v1/tasks/{task_id}/ack",{"owner_id":owner},identity=identity)[1]
        self.assertFalse(ack["deleted"])
        self.assertTrue(ack["settlement_pending"])

    def test_remote_worker_dispatch_forwards_result_and_settles_at_home(self):
        root = Path(self.temp.name)
        client_enc = load_or_create_rsa(root / "client" / "enc")
        client_sign = load_or_create_signing(root / "client" / "sign")
        owner = "federated-alice"
        client_device=load_or_create_signing(root / "client" / "device")
        client_reg = {"owner_id": owner,
                      "encryption_public_key": public_pem(client_enc.public_key()),
                      "signing_public_key": public_pem(client_sign.public_key()),
                      "device_public_key":public_pem(client_device.public_key())}
        client_reg["proof"] = b64(client_sign.sign(canonical_json(client_reg)))
        client_reg["device_proof"] = b64(client_device.sign(canonical_json({"role":"client","identity_id":owner,"device_public_key":client_reg["device_public_key"]})))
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
                             "coord-a", down_url, [self.b.public_url], {"coord-b":self.b.federation_fingerprint},
                             {self.b.public_url:"coord-b"})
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
        self.assertAlmostEqual(reputation, 0.0)  # one-worker unaudited tasks do not build reputation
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
