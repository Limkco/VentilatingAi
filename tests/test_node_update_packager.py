import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from ventilating_ai.crypto import load_or_create_signing, unb64, canonical_json
from scripts.package_node_update import package_update


class NodeUpdatePackagerTests(unittest.TestCase):
    def test_packager_signs_bundle_manifest_and_rejects_version_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            package=root/"ventilating_ai"; package.mkdir()
            (package/"__init__.py").write_text('__version__=os.environ.get("VAI_RELEASE_VERSION","0.6.1")\n',encoding="utf-8")
            (package/"node.py").write_text("def main(): return True\n",encoding="utf-8")
            key=load_or_create_signing(root/"publisher")
            key_path=root/"publisher.pem"
            key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                  serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
            artifact,manifest_path=package_update("0.6.1",package,"https://updates.invalid/node.zip",key_path,root/"out")
            manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
            fields={k:manifest[k] for k in ("version","artifact_url","sha256")}
            key.public_key().verify(unb64(manifest["signature"]),canonical_json(fields))
            self.assertTrue(artifact.exists())
            with self.assertRaises(ValueError):
                package_update("0.6.2",package,"https://updates.invalid/node.zip",key_path,root/"out")


if __name__=="__main__":
    unittest.main()
