"""Signed, declarative third-party prompt-template registry (never executes plugin code)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .crypto import canonical_json, load_ed25519_public, unb64

_SLUG=re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_ALLOWED_TOKENS=("{{text}}","{{target_language}}")


def _verify(manifest, trusted_key_pem):
    if not isinstance(manifest,dict):
        raise ValueError("plugin manifest must be a JSON object")
    signature=manifest.get("signature")
    fields={key:value for key,value in manifest.items() if key!="signature"}
    try:
        load_ed25519_public(trusted_key_pem).verify(unb64(signature),canonical_json(fields))
    except Exception as exc:
        raise ValueError("plugin signature verification failed") from exc
    plugin_id=fields.get("plugin_id")
    if not isinstance(plugin_id,str) or not _SLUG.fullmatch(plugin_id):
        raise ValueError("invalid plugin_id")
    if not isinstance(fields.get("version"),str) or len(fields["version"])>40:
        raise ValueError("invalid plugin version")
    templates=fields.get("templates")
    if not isinstance(templates,list) or not templates or len(templates)>100:
        raise ValueError("plugin must define 1..100 templates")
    seen=set()
    for item in templates:
        if not isinstance(item,dict) or not isinstance(item.get("name"),str) or not _SLUG.fullmatch(item["name"]):
            raise ValueError("invalid template name")
        if item["name"] in seen:
            raise ValueError("duplicate template name")
        seen.add(item["name"])
        template=item.get("template")
        if not isinstance(template,str) or not template or len(template)>8000:
            raise ValueError("template must be 1..8000 characters")
        residue=template
        for token in _ALLOWED_TOKENS:
            residue=residue.replace(token,"")
        if "{{" in residue or "}}" in residue:
            raise ValueError("template contains an unsupported placeholder")
    return fields


def install_plugin(manifest_path:Path,trusted_key_path:Path,registry_dir:Path):
    manifest=json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    key=Path(trusted_key_path).read_text(encoding="utf-8")
    fields=_verify(manifest,key)
    registry=Path(registry_dir)
    registry.mkdir(parents=True,exist_ok=True)
    target=registry/(fields["plugin_id"]+".json")
    temporary=target.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2),encoding="utf-8")
    temporary.replace(target)
    key_target=registry/(fields["plugin_id"]+".pub")
    key_temp=key_target.with_suffix(".tmp")
    key_temp.write_text(key,encoding="utf-8")
    key_temp.replace(key_target)
    try:
        os.chmod(registry,0o700); os.chmod(target,0o600); os.chmod(key_target,0o600)
    except OSError:
        pass
    return fields


def list_plugins(registry_dir:Path):
    registry=Path(registry_dir)
    if not registry.exists():
        return []
    result=[]
    for path in sorted(registry.glob("*.json")):
        manifest=json.loads(path.read_text(encoding="utf-8"))
        key_path=path.with_suffix(".pub")
        if not key_path.exists():
            raise ValueError("plugin publisher key pin is missing")
        fields=_verify(manifest,key_path.read_text(encoding="utf-8"))
        if fields["plugin_id"]!=path.stem:
            raise ValueError("plugin registry filename/identity mismatch")
        result.append({"plugin_id":fields["plugin_id"],"version":fields["version"],
                       "templates":[item["name"] for item in fields["templates"]]})
    return result


def remove_plugin(registry_dir:Path,plugin_id:str):
    if not _SLUG.fullmatch(plugin_id):
        raise ValueError("invalid plugin_id")
    path=Path(registry_dir)/(plugin_id+".json")
    key_path=Path(registry_dir)/(plugin_id+".pub")
    if not path.exists():
        return False
    path.unlink()
    key_path.unlink(missing_ok=True)
    return True


def render_plugin_template(registry_dir:Path,name:str,text:str,target_language="English"):
    if not isinstance(name,str) or name.count("/")!=1:
        raise ValueError("plugin template must use plugin-id/template-name")
    plugin_id,template_name=name.split("/",1)
    if not _SLUG.fullmatch(plugin_id) or not _SLUG.fullmatch(template_name):
        raise ValueError("invalid plugin template identifier")
    path=Path(registry_dir)/(plugin_id+".json")
    if not path.exists():
        raise ValueError(f"signed plugin not installed: {plugin_id}")
    manifest=json.loads(path.read_text(encoding="utf-8"))
    key_path=path.with_suffix(".pub")
    if not key_path.exists():
        raise ValueError("plugin publisher key pin is missing")
    fields=_verify(manifest,key_path.read_text(encoding="utf-8"))
    if fields["plugin_id"]!=plugin_id:
        raise ValueError("plugin registry filename/identity mismatch")
    item=next((item for item in fields["templates"] if item["name"]==template_name),None)
    if item is None:
        raise ValueError(f"template not found: {name}")
    return item["template"].replace("{{text}}",text).replace("{{target_language}}",target_language)
