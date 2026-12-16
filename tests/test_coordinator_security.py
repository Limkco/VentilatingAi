import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ventilating_ai.coordinator import ApiError, Coordinator
from ventilating_ai.crypto import (
    b64, canonical_json, digest, encrypt_for_worker, load_or_create_rsa,
    load_or_create_signing, public_pem,
)
from ventilating_ai.http_client import auth_headers


class CoordinatorSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        root = Path(self.temp.name)
        self.coord = Coordinator(root / "coordinator.sqlite3", root / "keys", True, 1.0, 3600)
        self.owner = "test-owner"
        self.client_enc = load_or_create_rsa(root / "client-enc")
        self.client_sign = load_or_create_signing(root / "client-sign")
        self.client_pub = public_pem(self.client_enc.public_key())
        self.client_sign_pub = public_pem(self.client_sign.public_key())
        self._register_client()
        self.workers = {}
        for worker_id in ("worker-a", "worker-b"):
            enc = load_or_create_rsa(root / worker_id / "enc")
            sign = load_or_create_signing(root / worker_id / "sign")
            reg = {"worker_id": worker_id, "encryption_public_key": public_pem(enc.public_key()),
                   "signing_public_key": public_pem(sign.public_key())}
            reg["proof"] = b64(sign.sign(canonical_json(reg)))
            with self.coord.connect() as db:
                self.coord.register_worker(db, reg)
            self.workers[worker_id] = (enc, sign)

    def tearDown(self):
        self.temp.cleanup()

    def _register_client(self):
        registration = {"owner_id": self.owner, "encryption_public_key": self.client_pub,
                        "signing_public_key": self.client_sign_pub}
        registration["proof"] = b64(self.client_sign.sign(canonical_json(registration)))
        with self.coord.connect() as db:
            self.coord.register_client(db, registration)

    def _create_task(self, task_id, privacy_mode="worker-visible"):
        with self.coord.connect() as db:
            self.coord.ensure_account(db, self.owner)
            db.execute("UPDATE accounts SET balance=20 WHERE account_id=?", (self.owner,))
        plaintext = canonical_json({"prompt": "test prompt"})
        envelopes = {wid: encrypt_for_worker(plaintext, task_id, wid, pair[0].public_key())
                     for wid, pair in self.workers.items()}
        task = {"task_id": task_id, "owner_id": self.owner,
                "client_public_key": self.client_pub,
                "client_signing_public_key": self.client_sign_pub,
                "privacy_mode": privacy_mode, "envelopes": envelopes}
        task["signature"] = b64(self.client_sign.sign(canonical_json(task)))
        with self.coord.connect() as db:
            return self.coord.submit_task(db, task)

    def _signed_result(self, task_id, worker_id, result_digest):
        _, signing = self.workers[worker_id]
        fields = {"task_id": task_id, "worker_id": worker_id,
                  "result_digest": result_digest,
                  "encrypted_result": {"nonce": b64(b"n" * 12),
                                       "ciphertext": b64(b"ciphertext"),
                                       "wrapped_key": b64(b"wrapped-key")}}
        return {**fields, "signature": b64(signing.sign(canonical_json(fields)))}

    def test_forged_request_signature_is_rejected(self):
        headers = auth_headers("GET", "/v1/workers", b"", "client", self.owner, self.client_sign)
        headers["X-VAI-Signature"] = b64(b"x" * 64)
        with self.assertRaises(ApiError) as caught:
            self.coord.authorize("GET", "/v1/workers", headers, b"")
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("signature", caught.exception.message)

    def test_audit_mismatch_refunds_and_decreases_reputation(self):
        status, accepted = self._create_task("audit-mismatch")
        self.assertTrue(accepted["audit_required"])
        with self.coord.connect() as db:
            self.assertEqual(self.coord.submit_result(db, "audit-mismatch", self._signed_result("audit-mismatch", "worker-a", "a" * 64))[0], 202)
        with self.coord.connect() as db:
            code, result = self.coord.submit_result(db, "audit-mismatch", self._signed_result("audit-mismatch", "worker-b", "b" * 64))
            self.assertEqual(code, 200)
            self.assertEqual(result["status"], "rejected")
        with self.coord.connect() as db:
            balances = {r["account_id"]: r["balance"] for r in db.execute("SELECT account_id,balance FROM accounts")}
            reputations = {r["worker_id"]: r["reputation"] for r in db.execute("SELECT worker_id,reputation FROM workers")}
            task_status = db.execute("SELECT status FROM tasks WHERE task_id=?", ("audit-mismatch",)).fetchone()[0]
        self.assertEqual(task_status, "rejected")
        self.assertEqual(balances[self.owner], 20)
        self.assertLess(reputations["worker-a"], 1.0)
        self.assertLess(reputations["worker-b"], 1.0)

    def test_unsupported_privacy_mode_fails_closed_before_escrow(self):
        for task_id, mode in (("tee-request", "tee"), ("confidential", "confidential")):
            with self.assertRaises(ApiError) as caught:
                self._create_task(task_id, privacy_mode=mode)
            self.assertEqual(caught.exception.status, 422)
        with self.coord.connect() as db:
            balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (self.owner,)).fetchone()[0]
            tasks = db.execute("SELECT COUNT(*) FROM tasks WHERE task_id IN ('tee-request','confidential')").fetchone()[0]
        self.assertEqual(balance, 20)
        self.assertEqual(tasks, 0)

    def test_escrow_timeout_refunds_once_and_persists(self):
        self._create_task("expires")
        with self.coord.connect() as db:
            db.execute("UPDATE tasks SET deadline=? WHERE task_id=?", (time.time() - 1, "expires"))
            self.assertEqual(self.coord.expire_tasks(db), 1)
        with self.coord.connect() as db:
            balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (self.owner,)).fetchone()[0]
            status = db.execute("SELECT status FROM tasks WHERE task_id=?", ("expires",)).fetchone()[0]
            self.assertEqual(self.coord.expire_tasks(db), 0)
        self.assertEqual(balance, 20)
        self.assertEqual(status, "expired")
        restarted = Coordinator(Path(self.temp.name) / "coordinator.sqlite3", Path(self.temp.name) / "keys", True, 1.0, 3600)
        with restarted.connect() as db:
            restored = db.execute("SELECT balance FROM accounts WHERE account_id=?", (self.owner,)).fetchone()[0]
        self.assertEqual(restored, 20)


if __name__ == "__main__":
    unittest.main()
