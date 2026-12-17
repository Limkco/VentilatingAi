import time
import unittest
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID

from ventilating_ai.attestation import AttestationError, verify_attestation
from ventilating_ai.crypto import b64, canonical_json


def make_cert(subject, issuer, public_key, issuer_key, serial, *, ca, now):
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(public_key)
            .serial_number(serial)
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=1 if ca else None), critical=True)
            .sign(issuer_key, algorithm=None))


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


class AttestationValidationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.epoch = int(self.now.timestamp())
        self.root_key = ed25519.Ed25519PrivateKey.generate()
        self.leaf_key = ed25519.Ed25519PrivateKey.generate()
        root = make_cert("Test TEE Root", "Test TEE Root", self.root_key.public_key(),
                         self.root_key, 1, ca=True, now=self.now)
        leaf = make_cert("Simulated Enclave", "Test TEE Root", self.leaf_key.public_key(),
                         self.root_key, 2, ca=False, now=self.now)
        self.root_pem = pem(root)
        self.leaf_pem = pem(leaf)

    def proof(self, *, measurement="measure-allowlisted", nonce="challenge-1", simulated=True):
        proof = {"chain": [self.leaf_pem], "measurement": measurement, "nonce": nonce,
                 "issued_at": self.epoch, "simulated": simulated}
        proof["signature"] = b64(self.leaf_key.sign(canonical_json(proof)))
        return proof

    def test_simulated_chain_measurement_nonce_and_signature_pass_when_explicit(self):
        result = verify_attestation(self.proof(), [self.root_pem], {"measure-allowlisted"},
                                    "challenge-1", allow_simulated=True, now=self.epoch)
        self.assertEqual(result.measurement, "measure-allowlisted")
        self.assertTrue(result.simulated)
        self.assertEqual(result.signer_subject, "Simulated Enclave")

    def test_simulation_rejected_by_default(self):
        with self.assertRaisesRegex(AttestationError, "simulated"):
            verify_attestation(self.proof(), [self.root_pem], {"measure-allowlisted"},
                               "challenge-1", now=self.epoch)

    def test_untrusted_root_measurement_nonce_and_tampering_fail_closed(self):
        cases = [
            (self.proof(), [pem(make_cert("Other", "Other", self.root_key.public_key(), self.root_key,
                                             3, ca=True, now=self.now))], {"measure-allowlisted"}, "challenge-1"),
            (self.proof(measurement="not-allowlisted"), [self.root_pem], {"measure-allowlisted"}, "challenge-1"),
            (self.proof(), [self.root_pem], {"measure-allowlisted"}, "wrong-challenge"),
        ]
        for proof, roots, allowlist, nonce in cases:
            with self.subTest(nonce=nonce, allowlist=allowlist):
                with self.assertRaises(AttestationError):
                    verify_attestation(proof, roots, allowlist, nonce,
                                       allow_simulated=True, now=self.epoch)
        tampered = self.proof()
        tampered["measurement"] = "different"
        with self.assertRaises(AttestationError):
            verify_attestation(tampered, [self.root_pem], {"measure-allowlisted", "different"},
                               "challenge-1", allow_simulated=True, now=self.epoch)

    def test_stale_proof_rejected(self):
        stale = self.proof()
        stale["issued_at"] = self.epoch - 600
        stale["signature"] = b64(self.leaf_key.sign(canonical_json({k:v for k,v in stale.items() if k != "signature"})))
        with self.assertRaisesRegex(AttestationError, "stale"):
            verify_attestation(stale, [self.root_pem], {"measure-allowlisted"},
                               "challenge-1", allow_simulated=True, now=self.epoch)


if __name__ == "__main__":
    unittest.main()
