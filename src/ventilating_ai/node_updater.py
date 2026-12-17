"""Signed, staged worker package updates with an atomic active-version pointer."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse
from urllib.request import urlopen

from .crypto import canonical_json, load_ed25519_public, unb64

_VERSION=re.compile(r"^\d+(?:\.\d+){1,3}$")


def _version_tuple(value):
    if not isinstance(value,str) or not _VERSION.fullmatch(value):
        raise ValueError("update version must be a numeric dotted version")
    return tuple(int(part) for part in value.split("."))


def _fetch(url,timeout=20):
    parsed=urlparse(url)
    if parsed.scheme!="https" or not parsed.hostname:
        raise ValueError("update manifest and artifact must use HTTPS")
    with urlopen(url,timeout=timeout) as response:
        if urlparse(response.geturl()).scheme!="https":
            raise ValueError("update download redirected away from HTTPS")
        return response.read(64*1024*1024+1)


def _verify_manifest(manifest,public_key,current_version):
    if not isinstance(manifest,dict):
        raise ValueError("manifest must be a JSON object")
    fields={key:manifest.get(key) for key in ("version","artifact_url","sha256")}
    if any(not isinstance(value,str) for value in fields.values()):
        raise ValueError("manifest is missing signed fields")
    is_newer=_version_tuple(fields["version"])>_version_tuple(current_version)
    artifact=urlparse(fields["artifact_url"])
    if artifact.scheme!="https" or not artifact.hostname:
        raise ValueError("update artifact URL must use HTTPS")
    if not re.fullmatch(r"[0-9a-f]{64}",fields["sha256"]):
        raise ValueError("manifest has an invalid SHA-256 digest")
    try:
        load_ed25519_public(public_key).verify(unb64(manifest.get("signature","")),canonical_json(fields))
    except Exception as exc:
        raise ValueError("update manifest signature verification failed") from exc
    return fields if is_newer else None


def _extract_bundle(archive_bytes,destination):
    with tempfile.NamedTemporaryFile(prefix="vai-update-",suffix=".zip",dir=destination.parent,delete=False) as handle:
        temporary=Path(handle.name)
        handle.write(archive_bytes)
    try:
        with zipfile.ZipFile(temporary) as archive:
            entries=archive.infolist()
            if not entries or len(entries)>5000:
                raise ValueError("update archive entry count is invalid")
            total_size=0
            seen=set()
            for entry in entries:
                path=PurePosixPath(entry.filename)
                mode=(entry.external_attr>>16)&0o170000
                if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0]!="ventilating_ai" or "\\" in entry.filename or "\0" in entry.filename or ":" in entry.filename:
                    raise ValueError("update archive contains an unsafe path")
                if mode==0o120000:
                    raise ValueError("update archive may not contain symlinks")
                if entry.filename in seen:
                    raise ValueError("update archive contains duplicate paths")
                seen.add(entry.filename)
                total_size+=entry.file_size
                if entry.file_size>16*1024*1024 or total_size>100*1024*1024:
                    raise ValueError("update archive exceeds expanded size limits")
            archive.extractall(destination)
    finally:
        temporary.unlink(missing_ok=True)


def update_node(manifest_url,public_key_path,state_dir,current_version,fetcher=_fetch):
    """Verify, smoke-test and stage a signed release; return its package path or None."""
    public_key=Path(public_key_path).read_text(encoding="utf-8")
    manifest_bytes=fetcher(manifest_url)
    if len(manifest_bytes)>1024*1024:
        raise ValueError("update manifest exceeds size limit")
    manifest=json.loads(manifest_bytes.decode("utf-8"))
    fields=_verify_manifest(manifest,public_key,current_version)
    if fields is None:
        return None
    artifact_bytes=fetcher(fields["artifact_url"])
    if len(artifact_bytes)>64*1024*1024:
        raise ValueError("update package exceeds size limit")
    if hashlib.sha256(artifact_bytes).hexdigest()!=fields["sha256"]:
        raise ValueError("update package digest mismatch")
    root=Path(state_dir)/"updates"
    releases=root/"releases"
    releases.mkdir(parents=True,exist_ok=True)
    target=releases/fields["version"]
    stage=Path(tempfile.mkdtemp(prefix=".stage-",dir=releases))
    pointer=root/"active-version"
    previous_pointer=root/"previous-version"
    pending_pointer=root/"update-pending"
    old_pointer=pointer.read_text(encoding="ascii").strip() if pointer.exists() else None
    pointer_temp=pointer.with_suffix(".tmp")
    try:
        _extract_bundle(artifact_bytes,stage)
        package=stage/"ventilating_ai"
        if not (package/"__init__.py").is_file():
            raise ValueError("update archive lacks ventilating_ai package")
        env={**os.environ,"PYTHONPATH":str(stage)}
        check=subprocess.run([sys.executable,"-c","import ventilating_ai, ventilating_ai.node; print(ventilating_ai.__version__)"],
                             env=env,capture_output=True,text=True,timeout=30)
        if check.returncode or check.stdout.strip()!=fields["version"]:
            raise ValueError("staged update import/version smoke test failed")
        if target.exists():
            shutil.rmtree(target)
        os.replace(stage,target)
        if old_pointer:
            previous_temp=previous_pointer.with_suffix(".tmp")
            previous_temp.write_text(old_pointer,encoding="ascii")
            os.replace(previous_temp,previous_pointer)
        pointer_temp.write_text(fields["version"],encoding="ascii")
        os.replace(pointer_temp,pointer)
        pending_temp=pending_pointer.with_suffix(".tmp")
        pending_temp.write_text(fields["version"],encoding="ascii")
        os.replace(pending_temp,pending_pointer)
        return target
    except Exception:
        pointer_temp.unlink(missing_ok=True)
        if old_pointer is None:
            pointer.unlink(missing_ok=True)
        else:
            pointer.write_text(old_pointer,encoding="ascii")
        if target.exists() and not (target/"ventilating_ai"/"__init__.py").exists():
            shutil.rmtree(target,ignore_errors=True)
        raise
    finally:
        if stage.exists():
            shutil.rmtree(stage,ignore_errors=True)


def mark_update_healthy(state_dir):
    """Mark the newly imported release usable after successful Worker startup."""
    pending=Path(state_dir)/"updates"/"update-pending"
    pending.unlink(missing_ok=True)


def recover_pending_update(state_dir,release_env=None):
    """Return the active release, rolling back one update that never reached startup health."""
    root=Path(state_dir)/"updates"
    pointer=root/"active-version"
    pending=root/"update-pending"
    if pending.exists() and (not release_env or not Path(release_env).is_dir()):
        previous=root/"previous-version"
        if previous.exists():
            version=previous.read_text(encoding="ascii").strip()
            _version_tuple(version)
            pointer.write_text(version,encoding="ascii")
        else:
            pointer.unlink(missing_ok=True)
            pending.unlink(missing_ok=True)
            return None
        pending.unlink(missing_ok=True)
    if not pointer.exists():
        return None
    version=pointer.read_text(encoding="ascii").strip()
    _version_tuple(version)
    package=root/"releases"/version
    if not (package/"ventilating_ai"/"__init__.py").is_file():
        raise ValueError("active signed update package is missing")
    return package
