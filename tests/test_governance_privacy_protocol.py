import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ventilating_ai.crypto import b64, canonical_json, public_pem
from ventilating_ai.governance import (
    CONFIG_FORMAT_VERSION, DEFAULT_PARAMETERS, verify_and_store_peer_governance,
    verify_governance_config, verify_peer_parameters,
)
from ventilating_ai.privacy_export import export_and_delete_user_data
from ventilating_ai.protocol import PROTOCOL_VERSION, compatibility_error


class ProtocolTests(unittest.TestCase):
    def test_protocol_header_required_and_mismatch_is_explicit(self):
        self.assertEqual(compatibility_error(None)["code"], "protocol_required")
        self.assertEqual(compatibility_error("999")["code"], "protocol_incompatible")
        self.assertIsNone(compatibility_error(str(PROTOCOL_VERSION)))


class GovernanceTests(unittest.TestCase):
    def signed_config(self, key, version=1, effective_at=10, parameters=None):
        fields={"format_version":CONFIG_FORMAT_VERSION,"version":version,
                "effective_at":effective_at,"parameters":parameters or DEFAULT_PARAMETERS.copy()}
        return {**fields,"signature":b64(key.sign(canonical_json(fields)))}

    def test_signed_config_validates_effective_time_and_tampering(self):
        key=Ed25519PrivateKey.generate()
        public=public_pem(key.public_key())
        config=self.signed_config(key)
        self.assertTrue(verify_governance_config(config,public,now=10)["active"])
        with self.assertRaisesRegex(ValueError,"signature"):
            verify_governance_config({**config,"parameters":{**config["parameters"],"worker_point_price":2}},public,now=10)
        self.assertFalse(verify_governance_config(self.signed_config(key,effective_at=11),public,now=10)["active"])

    def test_peer_version_floor_rejects_rollback_and_persists(self):
        key=Ed25519PrivateKey.generate()
        public=public_pem(key.public_key())
        with tempfile.TemporaryDirectory() as directory:
            key_path=Path(directory)/"authority.pem"
            key_path.write_text(public,encoding="ascii")
            config=self.signed_config(key,version=2)
            payload={"active_version":2,"governance":config,"parameters":config["parameters"],"effective_at":config["effective_at"]}
            state=Path(directory)/"state"
            self.assertEqual(verify_and_store_peer_governance(payload,key_path,state)["version"],2)
            alternate=dict(DEFAULT_PARAMETERS);alternate["worker_point_price"]=2
            equivocation={"active_version":2,"governance":self.signed_config(key,version=2,parameters=alternate),
                          "parameters":alternate,"effective_at":10}
            with self.assertRaisesRegex(ValueError,"without increasing its version"):
                verify_and_store_peer_governance(equivocation,key_path,state)
            with self.assertRaisesRegex(ValueError,"rollback"):
                verify_peer_parameters({"active_version":1,"governance":self.signed_config(key,version=1)},public,known_version=2,now=20)


class PrivacyExportTests(unittest.TestCase):
    def test_export_then_remove_identity_audit_and_state(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)/"state"
            owner=state/"alice"
            owner.mkdir(parents=True)
            (owner/"identity.key").write_text("private identity")
            (owner/"privacy-audit.jsonl").write_text('{"task_id":"t1"}\n')
            shared=state/".device"
            shared.mkdir()
            (shared/"identity.key").write_text("shared")
            archive=Path(directory)/"alice-export.zip"
            result=export_and_delete_user_data(state,"alice",archive)
            self.assertEqual(result["files_exported"],2)
            self.assertFalse(owner.exists())
            self.assertTrue((shared/"identity.key").exists())
            import zipfile
            with zipfile.ZipFile(archive) as zipped:
                self.assertIn("alice/privacy-audit.jsonl",zipped.namelist())
                self.assertIn("alice/identity.key",zipped.namelist())


if __name__=="__main__":
    unittest.main()
