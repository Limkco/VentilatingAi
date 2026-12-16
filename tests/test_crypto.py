import unittest

from cryptography.exceptions import InvalidSignature, InvalidTag

from ventilating_ai.crypto import (
    decrypt_client_result,
    decrypt_worker_envelope,
    digest,
    encrypt_for_client,
    encrypt_for_worker,
    load_or_create_rsa,
    load_or_create_signing,
    canonical_json,
)
from pathlib import Path
from tempfile import TemporaryDirectory


class CryptoProtocolTests(unittest.TestCase):
    def test_task_envelope_is_recipient_and_task_bound(self):
        with TemporaryDirectory() as temp:
            key = load_or_create_rsa(Path(temp) / "worker")
            clear = b'{"prompt":"hello"}'
            envelope = encrypt_for_worker(clear, "task-a", "node-a", key.public_key())
            self.assertEqual(decrypt_worker_envelope(envelope, "task-a", "node-a", key), clear)
            with self.assertRaises(InvalidTag):
                decrypt_worker_envelope(envelope, "task-b", "node-a", key)
            other = load_or_create_rsa(Path(temp) / "other")
            with self.assertRaises(ValueError):
                decrypt_worker_envelope(envelope, "task-a", "node-a", other)

    def test_client_result_envelope_round_trip_and_digest(self):
        with TemporaryDirectory() as temp:
            key = load_or_create_rsa(Path(temp) / "client")
            result = canonical_json({"answer": "hello"})
            envelope = encrypt_for_client(result, "task-a", key.public_key())
            self.assertEqual(decrypt_client_result(envelope, "task-a", key), result)
            self.assertEqual(digest(result), digest(decrypt_client_result(envelope, "task-a", key)))

    def test_ed25519_signature_round_trip(self):
        with TemporaryDirectory() as temp:
            key = load_or_create_signing(Path(temp) / "signer")
            message = canonical_json({"task_id": "x", "value": 3})
            signature = key.sign(message)
            key.public_key().verify(signature, message)
            with self.assertRaises(InvalidSignature):
                key.public_key().verify(signature, message + b"!")


if __name__ == "__main__":
    unittest.main()
