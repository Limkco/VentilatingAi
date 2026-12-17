import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID

from ventilating_ai.coordinator import ApiError, Coordinator
from ventilating_ai.crypto import (b64, canonical_json, encrypt_for_worker, load_or_create_rsa,
                                   load_or_create_signing, public_pem)


def make_cert(name, issuer, public_key, signer, serial, *, ca, now):
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(public_key).serial_number(serial)
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=1 if ca else None), critical=True)
            .sign(signer, algorithm=None))


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


class AttestationAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.now=datetime.now(timezone.utc)
        self.epoch=int(self.now.timestamp())
        self.ca_key=ed25519.Ed25519PrivateKey.generate()
        self.ca_cert=make_cert("Attestation Test Root","Attestation Test Root",self.ca_key.public_key(),self.ca_key,1,ca=True,now=self.now)
        self.trusted_roots=[pem(self.ca_cert)]
        self.coordinator=self._new_coordinator(allow_simulated=False)
        self.owner="confidential-owner"
        self.client_enc=load_or_create_rsa(self.root/"client-enc")
        self.client_sign=load_or_create_signing(self.root/"client-sign")
        self.client_device=load_or_create_signing(self.root/"client-device")
        registration={"owner_id":self.owner,"encryption_public_key":public_pem(self.client_enc.public_key()),
                      "signing_public_key":public_pem(self.client_sign.public_key()),
                      "device_public_key":public_pem(self.client_device.public_key())}
        registration["proof"]=b64(self.client_sign.sign(canonical_json(registration)))
        registration["device_proof"]=b64(self.client_device.sign(canonical_json({"role":"client","identity_id":self.owner,"device_public_key":registration["device_public_key"]})))
        with self.coordinator.connect() as db:
            self.coordinator.register_client(db,registration,source_ip="client-net")
            self.coordinator.ensure_account(db,self.owner)
            db.execute("UPDATE accounts SET balance=50 WHERE account_id=?",(self.owner,))
        self.workers={}
        for index,worker_id in enumerate(("worker-a","worker-b","worker-c")):
            enc=load_or_create_rsa(self.root/worker_id/"enc")
            sign=load_or_create_signing(self.root/worker_id/"sign")
            device=load_or_create_signing(self.root/worker_id/"device")
            reg={"worker_id":worker_id,"encryption_public_key":public_pem(enc.public_key()),
                 "signing_public_key":public_pem(sign.public_key()),"device_public_key":public_pem(device.public_key())}
            reg["proof"]=b64(sign.sign(canonical_json(reg)))
            reg["device_proof"]=b64(device.sign(canonical_json({"role":"worker","identity_id":worker_id,"device_public_key":reg["device_public_key"]})))
            with self.coordinator.connect() as db:
                self.coordinator.register_worker(db,reg,source_ip=f"192.0.2.{index+10}")
            leaf_key=ed25519.Ed25519PrivateKey.generate()
            leaf_cert=make_cert(f"enclave-{worker_id}","Attestation Test Root",leaf_key.public_key(),self.ca_key,
                                index+2,ca=False,now=self.now)
            self.workers[worker_id]=(enc,sign,leaf_key,pem(leaf_cert))

    def tearDown(self):
        self.temp.cleanup()

    def _new_coordinator(self,allow_simulated):
        return Coordinator(self.root/"coordinator.sqlite3",self.root/"keys",False,0.0,300,
                           attestation_roots=self.trusted_roots if hasattr(self,"trusted_roots") else [],
                           allowed_measurements={"measurement-good"},
                           allow_simulated_attestation=allow_simulated)

    def _attestation_proof(self,worker_id,nonce,*,measurement="measurement-good",simulated=False):
        _,_,leaf_key,leaf_cert=self.workers[worker_id]
        claims={"chain":[leaf_cert],"measurement":measurement,"nonce":nonce,
                "issued_at":int(time.time()),"simulated":simulated}
        return {**claims,"signature":b64(leaf_key.sign(canonical_json(claims)))}

    def _attest(self,worker_id,*,measurement="measurement-good",simulated=False):
        identity=("node",worker_id)
        _,challenge=self.coordinator.handle("POST","/v1/workers/attestation/challenge",{}, {},identity)
        proof=self._attestation_proof(worker_id,challenge["nonce"],measurement=measurement,simulated=simulated)
        return self.coordinator.handle("POST","/v1/workers/attestation",{},
                                       {"worker_id":worker_id,"proof":proof},identity)

    def _confidential_task(self):
        task_id="confidential-task"
        envelopes={worker_id:encrypt_for_worker(canonical_json({"prompt":"secret"}),task_id,worker_id,enc.public_key())
                   for worker_id,(enc,_,_,_) in self.workers.items()}
        declaration={"task_id":task_id,"owner_id":self.owner,
                     "client_public_key":public_pem(self.client_enc.public_key()),
                     "client_signing_public_key":public_pem(self.client_sign.public_key()),
                     "privacy_mode":"confidential","envelopes":envelopes}
        declaration["signature"]=b64(self.client_sign.sign(canonical_json(declaration)))
        return declaration

    def test_confidential_admission_only_selects_fresh_verified_workers(self):
        self._attest("worker-a")
        with self.coordinator.connect() as db:
            code,accepted=self.coordinator.submit_task(db,self._confidential_task())
            self.assertEqual(code,201)
            self.assertEqual(accepted["assigned_workers"],["worker-a"])
            self.assertFalse(accepted["attestation_simulated"])
        with self.coordinator.connect() as db:
            _,claimed=self.coordinator.claim_task(db,{"worker_id":"worker-a"})
            self.assertEqual(claimed["task"]["privacy_mode"],"confidential")
            self.assertEqual(claimed["task"]["attestation_measurement"],"measurement-good")

    def test_claim_rechecks_attestation_expiry_and_replay_is_rejected(self):
        identity=("node","worker-a")
        _,challenge=self.coordinator.handle("POST","/v1/workers/attestation/challenge",{}, {},identity)
        proof=self._attestation_proof("worker-a",challenge["nonce"])
        self.coordinator.handle("POST","/v1/workers/attestation",{},
                                {"worker_id":"worker-a","proof":proof},identity)
        with self.assertRaises(ApiError) as replay:
            self.coordinator.handle("POST","/v1/workers/attestation",{},
                                    {"worker_id":"worker-a","proof":proof},identity)
        self.assertEqual(replay.exception.status,401)
        with self.coordinator.connect() as db:
            self.coordinator.submit_task(db,self._confidential_task())
            db.execute("UPDATE workers SET attested_until=? WHERE worker_id='worker-a'",(time.time()-1,))
            _,claimed=self.coordinator.claim_task(db,{"worker_id":"worker-a"})
            self.assertIsNone(claimed["task"])

    def test_invalid_proof_and_unattested_workers_fail_closed_without_escrow(self):
        with self.assertRaises(ApiError) as rejected:
            self._attest("worker-a",measurement="not-allowlisted")
        self.assertEqual(rejected.exception.status,401)
        with self.coordinator.connect() as db:
            with self.assertRaises(ApiError) as denied:
                self.coordinator.submit_task(db,self._confidential_task())
            self.assertEqual(denied.exception.status,409)
            self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE task_id='confidential-task'").fetchone())
            self.assertEqual(db.execute("SELECT balance FROM accounts WHERE account_id=?",(self.owner,)).fetchone()[0],50)

    def test_simulated_attestation_rejected_by_default_and_explicitly_enabled_in_demo(self):
        with self.assertRaises(ApiError):
            self._attest("worker-a",simulated=True)
        demo=Coordinator(self.root/"demo.sqlite3",self.root/"demo-keys",True,0.0,300,
                         attestation_roots=self.trusted_roots,allowed_measurements={"measurement-good"},
                         allow_simulated_attestation=True)
        demo.allow_simulated_attestation=False
        with demo.connect() as db:
            # Prepare only a registered identity to prove the default rejection path is policy, not a bad signature.
            db.execute("INSERT INTO workers(worker_id,encryption_public_key,signing_public_key,last_seen,reputation) VALUES('worker-x','enc','sign',?,0)",(time.time(),))
            db.execute("INSERT INTO attestation_challenges(worker_id,nonce,issued_at,consumed) VALUES('worker-x','nonce-x',?,0)",(time.time(),))
        worker_key=ed25519.Ed25519PrivateKey.generate()
        leaf=make_cert("sim-enclave","Attestation Test Root",worker_key.public_key(),self.ca_key,100,ca=False,now=self.now)
        proof={"chain":[pem(leaf)],"measurement":"measurement-good","nonce":"nonce-x","issued_at":int(time.time()),"simulated":True}
        proof["signature"]=b64(worker_key.sign(canonical_json(proof)))
        with demo.connect() as db, self.assertRaises(ApiError):
            demo.accept_worker_attestation(db,"worker-x",proof)
        demo.allow_simulated_attestation=True
        with demo.connect() as db:
            code,response=demo.accept_worker_attestation(db,"worker-x",proof)
            self.assertEqual(code,200)
            self.assertTrue(response["simulated"])


if __name__=="__main__":
    unittest.main()
