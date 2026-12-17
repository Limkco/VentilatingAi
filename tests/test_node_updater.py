import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from ventilating_ai.crypto import b64, canonical_json, load_or_create_signing, public_pem
from ventilating_ai.node_updater import mark_update_healthy, recover_pending_update, update_node


def bundle(version):
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("ventilating_ai/__init__.py",f'__version__ = "{version}"\n')
        archive.writestr("ventilating_ai/node.py","def main(): return True\n")
    return buffer.getvalue()


class SignedNodeUpdaterTests(unittest.TestCase):
    def test_verified_update_stages_version_and_failed_update_keeps_active_pointer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            signer=load_or_create_signing(root/"publisher")
            pub=root/"publisher.pub"; pub.write_text(public_pem(signer.public_key()),encoding="utf-8")
            first=bundle("0.6.1")
            fields={"version":"0.6.1","artifact_url":"https://updates.invalid/0.6.1.zip",
                    "sha256":hashlib.sha256(first).hexdigest()}
            manifest={**fields,"signature":b64(signer.sign(canonical_json(fields)))}
            manifest_url="https://updates.invalid/stable.json"
            responses={manifest_url:json.dumps(manifest).encode(),fields["artifact_url"]:first}
            installed=update_node(manifest_url,pub,root/"node-state","0.6.0",fetcher=lambda url:responses[url])
            self.assertEqual(installed.name,"0.6.1")
            pointer=root/"node-state"/"updates"/"active-version"
            self.assertEqual(pointer.read_text(),"0.6.1")
            self.assertTrue((root/"node-state"/"updates"/"update-pending").exists())
            mark_update_healthy(root/"node-state")
            self.assertFalse((root/"node-state"/"updates"/"update-pending").exists())

            second=bundle("0.6.2")
            second_fields={"version":"0.6.2","artifact_url":"https://updates.invalid/0.6.2.zip",
                           "sha256":hashlib.sha256(second).hexdigest()}
            second_manifest={**second_fields,"signature":b64(signer.sign(canonical_json(second_fields)))}
            responses[manifest_url]=json.dumps(second_manifest).encode()
            responses[second_fields["artifact_url"]]=second
            update_node(manifest_url,pub,root/"node-state","0.6.1",fetcher=lambda url:responses[url])
            self.assertEqual(pointer.read_text(),"0.6.2")
            rolled_back=recover_pending_update(root/"node-state")
            self.assertEqual(rolled_back.name,"0.6.1")
            self.assertEqual(pointer.read_text(),"0.6.1")

            broken=b"not a zip package"
            bad_fields={"version":"0.6.3","artifact_url":"https://updates.invalid/0.6.3.zip",
                        "sha256":hashlib.sha256(broken).hexdigest()}
            bad_manifest={**bad_fields,"signature":b64(signer.sign(canonical_json(bad_fields)))}
            responses[manifest_url]=json.dumps(bad_manifest).encode()
            responses[bad_fields["artifact_url"]]=broken
            with self.assertRaises(Exception):
                update_node(manifest_url,pub,root/"node-state","0.6.1",fetcher=lambda url:responses[url])
            self.assertEqual(pointer.read_text(),"0.6.1")
            self.assertTrue((root/"node-state"/"updates"/"releases"/"0.6.1"/"ventilating_ai"/"__init__.py").exists())

    def test_manifest_signature_tampering_is_rejected_before_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            signer=load_or_create_signing(root/"publisher")
            pub=root/"publisher.pub"; pub.write_text(public_pem(signer.public_key()))
            fields={"version":"0.6.1","artifact_url":"https://updates.invalid/a.zip","sha256":"a"*64}
            manifest={**fields,"signature":b64(signer.sign(canonical_json(fields)))}
            manifest["version"]="0.6.2"
            with self.assertRaises(ValueError):
                update_node("https://updates.invalid/stable.json",pub,root/"state","0.6.0",
                            fetcher=lambda url:json.dumps(manifest).encode())

    def test_archive_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            signer=load_or_create_signing(root/"publisher")
            pub=root/"publisher.pub"; pub.write_text(public_pem(signer.public_key()))
            buffer=io.BytesIO()
            with zipfile.ZipFile(buffer,"w") as archive:
                archive.writestr("../evil.txt","bad")
            data=buffer.getvalue()
            fields={"version":"0.6.1","artifact_url":"https://updates.invalid/a.zip","sha256":hashlib.sha256(data).hexdigest()}
            manifest={**fields,"signature":b64(signer.sign(canonical_json(fields)))}
            responses={"https://updates.invalid/manifest":json.dumps(manifest).encode(),fields["artifact_url"]:data}
            with self.assertRaises(ValueError):
                update_node("https://updates.invalid/manifest",pub,root/"state","0.6.0",fetcher=lambda url:responses[url])
            self.assertFalse((root/"evil.txt").exists())


if __name__=="__main__":
    unittest.main()
