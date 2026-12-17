import json
import tempfile
import unittest
from pathlib import Path

from ventilating_ai.crypto import b64, canonical_json, load_or_create_signing, public_pem
from ventilating_ai.plugins import install_plugin, list_plugins, render_plugin_template, remove_plugin


class SignedPluginTests(unittest.TestCase):
    def test_install_requires_pinned_publisher_key_and_templates_are_declarative(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            signing=load_or_create_signing(root/"publisher")
            key_file=root/"publisher.pub"
            key_file.write_text(public_pem(signing.public_key()),encoding="utf-8")
            manifest={"plugin_id":"example-translator","version":"1.0.0",
                      "templates":[{"name":"formal","template":"Translate into {{target_language}} formally:\\n{{text}}"}]}
            manifest["signature"]=b64(signing.sign(canonical_json(manifest)))
            path=root/"manifest.json"
            path.write_text(json.dumps(manifest),encoding="utf-8")
            registry=root/"plugins"
            installed=install_plugin(path,key_file,registry)
            self.assertEqual(installed["plugin_id"],"example-translator")
            self.assertEqual(render_plugin_template(registry,"example-translator/formal","hello","French"),
                             "Translate into French formally:\\nhello")
            self.assertEqual(len(list_plugins(registry)),1)
            altered=dict(manifest)
            altered["version"]="2.0.0"
            path.write_text(json.dumps(altered),encoding="utf-8")
            with self.assertRaises(ValueError):
                install_plugin(path,key_file,registry)
            installed_manifest=registry/"example-translator.json"
            saved=json.loads(installed_manifest.read_text(encoding="utf-8"))
            saved["version"]="attacker-edited"
            installed_manifest.write_text(json.dumps(saved),encoding="utf-8")
            with self.assertRaises(ValueError):
                list_plugins(registry)
            self.assertTrue(remove_plugin(registry,"example-translator"))
            self.assertEqual(list_plugins(registry),[])

    def test_unsupported_template_placeholders_are_rejected_even_when_signed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            signing=load_or_create_signing(root/"publisher")
            key=root/"publisher.pub"; key.write_text(public_pem(signing.public_key()))
            manifest={"plugin_id":"unsafe","version":"1","templates":[{"name":"run","template":"{{python.__import__}}"}]}
            manifest["signature"]=b64(signing.sign(canonical_json(manifest)))
            path=root/"manifest.json"; path.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                install_plugin(path,key,root/"plugins")


if __name__=="__main__":
    unittest.main()
