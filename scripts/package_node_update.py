#!/usr/bin/env python3
"""Build a signed, self-contained node update ZIP and JSON manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from ventilating_ai.crypto import b64,canonical_json


def package_update(version,package_dir,artifact_url,signing_key,out_dir):
    if not artifact_url.startswith("https://"):
        raise ValueError("artifact URL must use HTTPS")
    package_dir=Path(package_dir)
    init_file=package_dir/"__init__.py"
    if not init_file.is_file():
        raise ValueError("package directory must contain __init__.py")
    source=init_file.read_text(encoding="utf-8")
    match=re.search(r'__version__\s*=\s*os\.environ\.get\("VAI_RELEASE_VERSION","([^\"]+)"\)',source)
    if not match or match.group(1)!=version:
        raise ValueError("requested version must match the package __version__ default")
    key=serialization.load_pem_private_key(Path(signing_key).read_bytes(),password=None)
    if not isinstance(key,Ed25519PrivateKey):
        raise ValueError("update signing key must be Ed25519")
    out_dir=Path(out_dir); out_dir.mkdir(parents=True,exist_ok=True)
    artifact=out_dir/f"ventilatingai-node-{version}.zip"
    with zipfile.ZipFile(artifact,"w",zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(package_dir.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            archive.write(path,Path("ventilating_ai")/path.relative_to(package_dir))
    artifact_hash=hashlib.sha256(artifact.read_bytes()).hexdigest()
    fields={"version":version,"artifact_url":artifact_url,"sha256":artifact_hash}
    manifest={**fields,"signature":b64(key.sign(canonical_json(fields)))}
    manifest_path=out_dir/f"manifest-{version}.json"
    manifest_path.write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    return artifact,manifest_path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",required=True)
    parser.add_argument("--package-dir",type=Path,default=Path("src/ventilating_ai"))
    parser.add_argument("--artifact-url",required=True,help="final public HTTPS URL where the ZIP will be hosted")
    parser.add_argument("--signing-key",type=Path,required=True,help="offline Ed25519 private key (never commit it)")
    parser.add_argument("--out-dir",type=Path,default=Path("dist/node-update"))
    args=parser.parse_args()
    artifact,manifest=package_update(args.version,args.package_dir,args.artifact_url,args.signing_key,args.out_dir)
    print(json.dumps({"artifact":str(artifact),"manifest":str(manifest)},indent=2))


if __name__=="__main__":
    main()
