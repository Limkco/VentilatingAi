#!/usr/bin/env python3
"""Run the attestation verifier with ephemeral simulated test keys, not TEE hardware."""
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID

from ventilating_ai.attestation import verify_attestation
from ventilating_ai.crypto import b64, canonical_json


def issue(subject, issuer, public_key, signer, serial, ca, now):
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(public_key).serial_number(serial)
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=1 if ca else None), critical=True)
            .sign(signer, algorithm=None))


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def main():
    now = datetime.now(timezone.utc)
    root_key = ed25519.Ed25519PrivateKey.generate()
    leaf_key = ed25519.Ed25519PrivateKey.generate()
    root = issue("DEMO ROOT (SIMULATED)", "DEMO ROOT (SIMULATED)", root_key.public_key(), root_key, 1, True, now)
    leaf = issue("DEMO ENCLAVE (SIMULATED)", "DEMO ROOT (SIMULATED)", leaf_key.public_key(), root_key, 2, False, now)
    claims = {"chain": [pem(leaf)], "measurement": "demo-measurement-v1",
              "nonce": "local-challenge", "issued_at": int(now.timestamp()), "simulated": True}
    proof = {**claims, "signature": b64(leaf_key.sign(canonical_json(claims)))}
    # The ephemeral root is trusted only by this one local demo invocation.
    verified = verify_attestation(proof, [pem(root)], {"demo-measurement-v1"},
                                  "local-challenge", allow_simulated=True, now=now.timestamp())
    print("SIMULATED ATTESTATION ONLY — no TEE hardware or vendor attestation was used.")
    print(f"Signature/chain/nonce/measurement validation passed: {verified.measurement}")


if __name__ == "__main__":
    main()
