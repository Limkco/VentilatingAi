import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ventilating_ai.coordinator import ApiError, Coordinator, select_independent_workers
from ventilating_ai.crypto import (
    b64, canonical_json, digest, encrypt_for_worker, load_or_create_rsa,
    load_or_create_signing, public_pem,
)
from ventilating_ai.http_client import auth_headers


class FixedShuffle:
    def __init__(self, reverse=False): self.reverse=reverse
    def shuffle(self, values):
        if self.reverse: values.reverse()


class CoordinatorSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        root = Path(self.temp.name)
        self.coord = Coordinator(root / "coordinator.sqlite3", root / "keys", True, 1.0, 3600)
        self.owner = "test-owner"
        self.client_enc = load_or_create_rsa(root / "client-enc")
        self.client_sign = load_or_create_signing(root / "client-sign")
        self.client_device = load_or_create_signing(root / "client-device")
        self.client_pub = public_pem(self.client_enc.public_key())
        self.client_sign_pub = public_pem(self.client_sign.public_key())
        self._register_client()
        self.workers = {}
        for worker_index,worker_id in enumerate(("worker-a", "worker-b", "worker-c")):
            enc = load_or_create_rsa(root / worker_id / "enc")
            sign = load_or_create_signing(root / worker_id / "sign")
            device = load_or_create_signing(root / worker_id / "device")
            reg = {"worker_id": worker_id, "encryption_public_key": public_pem(enc.public_key()),
                   "signing_public_key": public_pem(sign.public_key()),
                   "device_public_key":public_pem(device.public_key())}
            reg["proof"] = b64(sign.sign(canonical_json(reg)))
            reg["device_proof"] = b64(device.sign(canonical_json({"role":"worker","identity_id":worker_id,"device_public_key":reg["device_public_key"]})))
            with self.coord.connect() as db:
                self.coord.register_worker(db, reg, source_ip=f"198.51.100.{worker_index+10}")
            self.workers[worker_id] = (enc, sign)

    def tearDown(self):
        self.temp.cleanup()

    def _register_client(self):
        registration = {"owner_id": self.owner, "encryption_public_key": self.client_pub,
                        "signing_public_key": self.client_sign_pub,
                        "device_public_key":public_pem(self.client_device.public_key())}
        registration["proof"] = b64(self.client_sign.sign(canonical_json(registration)))
        registration["device_proof"] = b64(self.client_device.sign(canonical_json({"role":"client","identity_id":self.owner,"device_public_key":registration["device_public_key"]})))
        with self.coord.connect() as db:
            self.coord.register_client(db, registration)

    def _create_task(self, task_id, privacy_mode="worker-visible", source_ip="",min_model_quality="basic"):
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
        if min_model_quality!="basic":
            task["min_model_quality"]=min_model_quality
        task["signature"] = b64(self.client_sign.sign(canonical_json(task)))
        with self.coord.connect() as db:
            return self.coord.submit_task(db, task,source_ip)

    def test_worker_stats_are_private_to_the_worker_and_report_earnings(self):
        with self.coord.connect() as db:
            db.execute("UPDATE accounts SET balance=7 WHERE account_id='worker-a'")
            db.execute("UPDATE workers SET reputation=0.42 WHERE worker_id='worker-a'")
            db.execute("INSERT INTO reputation_changes(worker_id,task_id,delta,created_at) VALUES('worker-a','sample',0.02,?)",(time.time(),))
        code,stats=self.coord.handle("GET","/v1/workers/worker-a/stats",{}, {},("node","worker-a"))
        self.assertEqual(code,200)
        self.assertEqual(stats["points_earned"],7)
        self.assertEqual(stats["reputation"],0.42)
        self.assertEqual(stats["reputation_change_30d"],0.02)
        with self.assertRaises(ApiError) as caught:
            self.coord.handle("GET","/v1/workers/worker-a/stats",{}, {},("node","worker-b"))
        self.assertEqual(caught.exception.status,403)

    def test_public_health_is_anonymous_aggregate_without_identity_fields(self):
        self._create_task("private-health-sample")
        with self.coord.connect() as db:
            db.execute("UPDATE tasks SET status='complete' WHERE task_id='private-health-sample'")
        code,health=self.coord.handle("GET","/v1/network/health",{}, {},None)
        self.assertEqual(code,200)
        self.assertEqual(health["online_nodes"],3)
        self.assertEqual(health["tasks_succeeded"],1)
        self.assertEqual(health["success_rate"],1.0)
        self.assertFalse(any(key in health for key in ("worker_ids","owner_ids","tasks","prompts","results","task_ids")))
        self.assertIn("this coordinator",health["task_metrics_scope"])

    def _register_extra_worker(self,worker_id):
        root=Path(self.temp.name)
        enc=load_or_create_rsa(root/worker_id/"enc")
        sign=load_or_create_signing(root/worker_id/"sign")
        device=load_or_create_signing(root/worker_id/"device")
        reg={"worker_id":worker_id,"encryption_public_key":public_pem(enc.public_key()),
             "signing_public_key":public_pem(sign.public_key()),"device_public_key":public_pem(device.public_key())}
        reg["proof"]=b64(sign.sign(canonical_json(reg)))
        reg["device_proof"]=b64(device.sign(canonical_json({"role":"worker","identity_id":worker_id,"device_public_key":reg["device_public_key"]})))
        with self.coord.connect() as db:
            self.coord.register_worker(db,reg,source_ip="198.51.100.44")
        self.workers[worker_id]=(enc,sign)

    def _signed_result(self, task_id, worker_id, result_digest, profile=None):
        _, signing = self.workers[worker_id]
        fields = {"task_id": task_id, "worker_id": worker_id,
                  "result_digest": result_digest,
                  "encrypted_result": {"nonce": b64(b"n" * 12),
                                       "ciphertext": b64(b"ciphertext"),
                                       "wrapped_key": b64(b"wrapped-key")}}
        if profile:
            fields.update(profile)
        return {**fields, "signature": b64(signing.sign(canonical_json(fields)))}

    def test_new_workers_start_at_zero_and_have_one_active_task_limit(self):
        with self.coord.connect() as db:
            values=[r[0] for r in db.execute("SELECT reputation FROM workers ORDER BY worker_id")]
            balances=[r[0] for r in db.execute("SELECT balance FROM accounts WHERE account_id LIKE 'worker-%'")]
        self.assertEqual(values,[0.0,0.0,0.0])
        self.assertEqual(balances,[0,0,0])
        self._create_task("new-worker-first")
        with self.assertRaises(ApiError) as caught:
            self._create_task("new-worker-second")
        self.assertEqual(caught.exception.status,409)
        self.assertIn("capacity",caught.exception.message)

    def test_equal_load_worker_selection_is_randomized_and_independent(self):
        candidates=[{"worker_id":f"worker-{i}","device_group":f"device-{i}","network_group":f"network-{i}"} for i in range(4)]
        workloads={candidate["worker_id"]:0 for candidate in candidates}
        forward=select_independent_workers(candidates,workloads,3,FixedShuffle())
        reverse=select_independent_workers(candidates,workloads,3,FixedShuffle(reverse=True))
        self.assertNotEqual({w["worker_id"] for w in forward},{w["worker_id"] for w in reverse})
        self.assertEqual(len({w["device_group"] for w in forward}),3)
        self.assertEqual(len({w["network_group"] for w in forward}),3)

    def test_same_ip_or_same_device_workers_cannot_share_majority_group(self):
        for conflict in ("ip", "device"):
            with self.subTest(conflict=conflict):
                with self.coord.connect() as db:
                    if conflict=="ip":
                        db.execute("UPDATE workers SET registration_ip=(SELECT registration_ip FROM workers WHERE worker_id='worker-a') WHERE worker_id='worker-c'")
                    else:
                        db.execute("UPDATE workers SET device_fingerprint=(SELECT device_fingerprint FROM workers WHERE worker_id='worker-a') WHERE worker_id='worker-c'")
                with self.assertRaises(ApiError) as caught:
                    self._create_task(f"collusion-{conflict}")
                self.assertEqual(caught.exception.status,409)
                with self.coord.connect() as db:
                    self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE task_id=?",(f"collusion-{conflict}",)).fetchone())
                    db.execute("UPDATE workers SET registration_ip='198.51.100.12',device_fingerprint=(SELECT device_fingerprint FROM identity_bindings WHERE role='worker' AND identity_id='worker-c') WHERE worker_id='worker-c'")

    def test_default_high_confidence_requires_three_distinct_workers(self):
        with self.coord.connect() as db:
            db.execute("UPDATE workers SET last_seen=? WHERE worker_id='worker-c'",(time.time()-120,))
        with self.assertRaises(ApiError) as caught:
            self._create_task("requires-three-workers")
        self.assertEqual(caught.exception.status,409)
        self.assertIn("three workers",caught.exception.message)
        with self.coord.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE task_id='requires-three-workers'").fetchone())
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0],20)

    def test_offline_assignee_is_replaced_without_new_escrow_or_duplicate_reward(self):
        self._register_extra_worker("worker-d")
        _,accepted=self._create_task("offline-reassignment")
        lost=accepted["assigned_workers"][0]
        with self.coord.connect() as db:
            claim=self.coord.claim_task(db,{"worker_id":lost})[1]["task"]
            self.assertEqual(claim["task_id"],"offline-reassignment")
            db.execute("UPDATE workers SET last_seen=? WHERE worker_id=?",(time.time()-60,lost))
            self.coord.expire_tasks(db)
            assignments=db.execute("SELECT worker_id,state FROM task_workers WHERE task_id=?",("offline-reassignment",)).fetchall()
            owner_balance=db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0]
        self.assertEqual(owner_balance,17)  # one 3-point escrow; no replacement fee
        self.assertEqual(next(row["state"] for row in assignments if row["worker_id"]==lost),"expired")
        active=[row["worker_id"] for row in assignments if row["state"]!="expired"]
        self.assertEqual(len(active),3)
        self.assertNotIn(lost,active)
        self.assertEqual(len(set(active)),3)
        with self.coord.connect() as db:
            with self.assertRaises(ApiError) as caught:
                self.coord.submit_result(db,"offline-reassignment",self._signed_result("offline-reassignment",lost,"a"*64))
            self.assertEqual(caught.exception.status,409)
        for worker_id in active:
            with self.coord.connect() as db:
                self.coord.claim_task(db,{"worker_id":worker_id})
                code,result=self.coord.submit_result(db,"offline-reassignment",self._signed_result("offline-reassignment",worker_id,"b"*64))
        self.assertEqual(code,200)
        self.assertEqual(result["status"],"complete")
        with self.coord.connect() as db:
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0],17)
            rewards={worker:db.execute("SELECT balance FROM accounts WHERE account_id=?",(worker,)).fetchone()[0] for worker in self.workers}
        self.assertEqual(rewards[lost],0)
        self.assertEqual(sum(rewards[worker] for worker in active),3)

    def test_offline_task_waits_for_replacement_or_deadline_refunds_once(self):
        _,accepted=self._create_task("offline-no-spare")
        lost=accepted["assigned_workers"][0]
        with self.coord.connect() as db:
            self.coord.claim_task(db,{"worker_id":lost})
            db.execute("UPDATE workers SET last_seen=? WHERE worker_id=?",(time.time()-60,lost))
            self.coord.expire_tasks(db)
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE task_id='offline-no-spare'").fetchone()[0],"running")
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0],17)
            db.execute("UPDATE tasks SET deadline=? WHERE task_id='offline-no-spare'",(time.time()-1,))
            self.coord.expire_tasks(db)
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0],20)
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(lost,)).fetchone()[0],0)

    def test_same_device_or_ip_client_cannot_raise_worker_reputation(self):
        for index,association in enumerate(("device","ip")):
            with self.subTest(association=association):
                if association=="device":
                    with self.coord.connect() as db:
                        db_device=db.execute("SELECT device_fingerprint FROM identity_bindings WHERE role='worker' AND identity_id='worker-a'").fetchone()[0]
                        db.execute("UPDATE identity_bindings SET device_fingerprint=? WHERE role='client' AND identity_id=?",(db_device,self.owner))
                    source_ip=""
                else:
                    source_ip="198.51.100.10"  # worker-a's registered network group
                task_id=f"related-reputation-{index}"
                _,accepted=self._create_task(task_id,source_ip=source_ip)
                with self.coord.connect() as db:
                    eligibility={r["worker_id"]:r["reputation_eligible"] for r in db.execute("SELECT worker_id,reputation_eligible FROM task_workers WHERE task_id=?",(task_id,))}
                self.assertEqual(eligibility["worker-a"],0)
                for worker_id in accepted["assigned_workers"]:
                    with self.coord.connect() as db:
                        self.coord.claim_task(db,{"worker_id":worker_id})
                        code,result=self.coord.submit_result(db,task_id,self._signed_result(task_id,worker_id,"c"*64))
                self.assertEqual(result["status"],"complete")
                with self.coord.connect() as db:
                    rep_a=db.execute("SELECT reputation FROM workers WHERE worker_id='worker-a'").fetchone()[0]
                    self.assertEqual(rep_a,0.0)

    def test_unverified_single_worker_execution_does_not_raise_reputation(self):
        self.coord.audit_probability=0.0
        _,accepted=self._create_task("no-audit-no-reputation")
        self.assertFalse(accepted["audit_required"])
        worker_id=accepted["assigned_workers"][0]
        with self.coord.connect() as db:
            self.coord.claim_task(db,{"worker_id":worker_id})
            code,result=self.coord.submit_result(db,"no-audit-no-reputation",self._signed_result("no-audit-no-reputation",worker_id,"d"*64))
            self.assertEqual(result["status"],"complete")
            self.assertEqual(db.execute("SELECT reputation FROM workers WHERE worker_id=?",(worker_id,)).fetchone()[0],0.0)

    def test_minimum_model_quality_filters_worker_admission(self):
        with self.coord.connect() as db:
            db.execute("UPDATE workers SET model_name='small-model',model_quantization='Q4',model_quality_tier='basic'")
        with self.assertRaises(ApiError) as caught:
            self._create_task("requires-high-tier",min_model_quality="high")
        self.assertEqual(caught.exception.status,409)
        with self.coord.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE task_id='requires-high-tier'").fetchone())
            db.execute("UPDATE workers SET model_name='large-model',model_quantization='Q8',model_quality_tier='high'")
        _,accepted=self._create_task("accepts-high-tier",min_model_quality="high")
        self.assertEqual(len(accepted["assigned_workers"]),3)
        with self.coord.connect() as db:
            tiers=[row[0] for row in db.execute("SELECT assigned_quality_tier FROM task_workers WHERE task_id='accepts-high-tier'")]
        self.assertEqual(tiers,["high"]*3)

    def test_sampled_runtime_profile_mismatch_downgrades_worker_tier(self):
        self.coord.model_quality_audit_probability=1.0
        with self.coord.connect() as db:
            db.execute("UPDATE workers SET model_name='declared-llm',model_quantization='Q8',model_quality_tier='standard'")
        _,accepted=self._create_task("sampled-profile-audit",min_model_quality="standard")
        worker_id=accepted["assigned_workers"][0]
        profile={"model_name":"placeholder-v1","quantization":"unknown","quality_tier":"basic"}
        with self.coord.connect() as db:
            self.coord.claim_task(db,{"worker_id":worker_id})
            _,result=self.coord.submit_result(db,"sampled-profile-audit",self._signed_result("sampled-profile-audit",worker_id,"e"*64,profile))
            self.assertEqual(result["status"],"running")
            self.assertEqual(db.execute("SELECT model_quality_tier FROM workers WHERE worker_id=?",(worker_id,)).fetchone()[0],"basic")
            audit=db.execute("SELECT mismatch FROM model_quality_audits WHERE task_id=? AND worker_id=?",("sampled-profile-audit",worker_id)).fetchone()
            self.assertEqual(audit[0],1)
            self.assertEqual(db.execute("SELECT reputation_eligible FROM task_workers WHERE task_id=? AND worker_id=?",("sampled-profile-audit",worker_id)).fetchone()[0],0)

    def test_low_reputation_hourly_completion_limit_is_three(self):
        for index in range(3):
            task_id=f"low-rep-{index}"
            self._create_task(task_id)
            with self.coord.connect() as db:
                db.execute("UPDATE tasks SET status='complete' WHERE task_id=?",(task_id,))
        with self.assertRaises(ApiError) as caught:
            self._create_task("low-rep-over-quota")
        self.assertEqual(caught.exception.status,409)

    def test_device_binding_rejects_multiple_worker_identities(self):
        root=Path(self.temp.name)
        device=load_or_create_signing(root / "worker-a" / "device")
        enc=load_or_create_rsa(root / "alias" / "enc")
        sign=load_or_create_signing(root / "alias" / "sign")
        reg={"worker_id":"worker-a-alias","encryption_public_key":public_pem(enc.public_key()),
             "signing_public_key":public_pem(sign.public_key()),"device_public_key":public_pem(device.public_key())}
        reg["proof"]=b64(sign.sign(canonical_json(reg)))
        reg["device_proof"]=b64(device.sign(canonical_json({"role":"worker","identity_id":reg["worker_id"],"device_public_key":reg["device_public_key"]})))
        with self.coord.connect() as db, self.assertRaises(ApiError) as caught:
            self.coord.register_worker(db,reg,source_ip="device-test")
        self.assertEqual(caught.exception.status,409)
        self.assertIn("already bound",caught.exception.message)

    def test_registration_rate_limit_caps_new_identities_per_ip(self):
        for index in range(6):
            worker_id=f"rate-worker-{index}"
            enc=load_or_create_rsa(Path(self.temp.name)/worker_id/"enc")
            sign=load_or_create_signing(Path(self.temp.name)/worker_id/"sign")
            device=load_or_create_signing(Path(self.temp.name)/worker_id/"device")
            reg={"worker_id":worker_id,"encryption_public_key":public_pem(enc.public_key()),
                 "signing_public_key":public_pem(sign.public_key()),"device_public_key":public_pem(device.public_key())}
            reg["proof"]=b64(sign.sign(canonical_json(reg)))
            reg["device_proof"]=b64(device.sign(canonical_json({"role":"worker","identity_id":worker_id,"device_public_key":reg["device_public_key"]})))
            with self.coord.connect() as db:
                if index<5:
                    self.coord.register_worker(db,reg,source_ip="rate-test-ip")
                else:
                    with self.assertRaises(ApiError) as caught:
                        self.coord.register_worker(db,reg,source_ip="rate-test-ip")
                    self.assertEqual(caught.exception.status,429)

    def test_forged_request_signature_is_rejected(self):
        headers = auth_headers("GET", "/v1/workers", b"", "client", self.owner, self.client_sign)
        headers["X-VAI-Signature"] = b64(b"x" * 64)
        with self.assertRaises(ApiError) as caught:
            self.coord.authorize("GET", "/v1/workers", headers, b"")
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("signature", caught.exception.message)

    def test_no_majority_refunds_escrow_and_decreases_reputation(self):
        _, accepted = self._create_task("audit-mismatch")
        self.assertTrue(accepted["audit_required"])
        self.assertEqual(accepted["fee"], 3)
        self.assertEqual(len(accepted["assigned_workers"]), 3)
        for index, worker_id in enumerate(accepted["assigned_workers"]):
            with self.coord.connect() as db:
                self.coord.claim_task(db,{"worker_id":worker_id})
                code, result = self.coord.submit_result(db, "audit-mismatch", self._signed_result("audit-mismatch", worker_id, chr(97+index) * 64))
            if index < 2:
                self.assertEqual(code, 202)
            else:
                self.assertEqual(code, 200)
                self.assertEqual(result["status"], "rejected")
        with self.coord.connect() as db:
            balance=db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0]
            reputations={r["worker_id"]:r["reputation"] for r in db.execute("SELECT worker_id,reputation FROM workers")}
        self.assertEqual(balance,20)
        for worker_id in accepted["assigned_workers"]:
            self.assertLess(reputations[worker_id],0.5)

    def test_majority_settles_two_rewards_and_refunds_dissenting_share(self):
        _, accepted = self._create_task("majority-result")
        workers=accepted["assigned_workers"]
        digests=["a"*64,"a"*64,"b"*64]
        for index, worker_id in enumerate(workers):
            with self.coord.connect() as db:
                self.coord.claim_task(db,{"worker_id":worker_id})
                code,result=self.coord.submit_result(db,"majority-result",self._signed_result("majority-result",worker_id,digests[index]))
        self.assertEqual(code,200)
        self.assertEqual(result["status"],"complete")
        with self.coord.connect() as db:
            balance=db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0]
            rewards={wid:db.execute("SELECT balance FROM accounts WHERE account_id=?",(wid,)).fetchone()[0] for wid in workers}
            reputations={wid:db.execute("SELECT reputation FROM workers WHERE worker_id=?",(wid,)).fetchone()[0] for wid in workers}
        self.assertEqual(balance,18)  # three-point escrow, one-point refund, two awarded credits
        self.assertEqual(sum(rewards.values()),2)
        self.assertEqual([reputations[wid] for wid in workers], [0.02,0.02,0.0])

    def test_unsupported_privacy_mode_fails_closed_before_escrow(self):
        for task_id, mode in (("tee-request", "tee"),):
            with self.assertRaises(ApiError) as caught:
                self._create_task(task_id, privacy_mode=mode)
            self.assertEqual(caught.exception.status, 422)
        with self.coord.connect() as db:
            balance = db.execute("SELECT balance FROM accounts WHERE account_id=?", (self.owner,)).fetchone()[0]
            tasks = db.execute("SELECT COUNT(*) FROM tasks WHERE task_id IN ('tee-request','confidential')").fetchone()[0]
        self.assertEqual(balance, 20)
        self.assertEqual(tasks, 0)

    def test_remote_points_cannot_be_minted_without_completed_task(self):
        with self.coord.connect() as db:
            with self.assertRaises(ApiError) as caught:
                self.coord.accept_federated_credit(db,{"task_id":"fake-task","worker_id":"worker-a","amount":1},"coord-peer")
            self.assertEqual(caught.exception.status,403)
            self.assertEqual(caught.exception.code,"VAI-1403")
            balance=db.execute("SELECT balance FROM accounts WHERE account_id='worker-a'").fetchone()[0]
        self.assertEqual(balance,0)

    def test_abuse_report_lowers_reputation_and_worker_can_appeal(self):
        self._create_task("abuse-task")
        with self.coord.connect() as db:
            worker=db.execute("SELECT worker_id FROM task_workers WHERE task_id=? LIMIT 1",("abuse-task",)).fetchone()[0]
            db.execute("UPDATE tasks SET status='complete' WHERE task_id=?",("abuse-task",))
            db.execute("UPDATE task_workers SET result_digest='result-digest' WHERE task_id=? AND worker_id=?",("abuse-task",worker))
            status,report=self.coord.report_worker_result(db,"abuse-task",{
                "worker_id":worker,"reason_code":"incorrect_result","details":"bad result"},self.owner)
            self.assertEqual(status,201)
            with self.assertRaises(ApiError) as duplicate:
                self.coord.report_worker_result(db,"abuse-task",{
                    "worker_id":worker,"reason_code":"other","details":"duplicate"},self.owner)
            self.assertEqual(duplicate.exception.status,409)
            status,appeal=self.coord.submit_worker_appeal(db,worker,{
                "report_id":report["report_id"],"statement":"Please review the result evidence."})
            self.assertEqual(status,201)
            self.assertEqual(appeal["status"],"pending_review")
            delta=db.execute("SELECT delta FROM reputation_changes WHERE task_id=? AND worker_id=?",("abuse-task",worker)).fetchone()[0]
            stored=db.execute("SELECT status FROM abuse_reports WHERE report_id=?",(report["report_id"],)).fetchone()[0]
            self.assertEqual(delta,-0.1)
            self.assertEqual(stored,"appealed")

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
