#!/usr/bin/env python3
"""Prepare the local Compose demo's per-coordinator pinned-key seed files."""
import secrets
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/"deploy"/"runtime"


def fingerprint(service, coordinator_id):
    command=["docker","compose","run","--build","--rm","--no-deps",service,
             "python","-m","ventilating_ai.coordinator","--data-dir","/data/keys",
             "--coordinator-id",coordinator_id,"--show-federation-fingerprint"]
    output=subprocess.check_output(command,cwd=ROOT,text=True,stderr=subprocess.STDOUT)
    for line in reversed(output.splitlines()):
        fields=line.strip().split()
        if len(fields)==2 and fields[0]==coordinator_id and fields[1].startswith("sha256:"):
            return fields[1]
    raise RuntimeError(f"could not obtain pinned key fingerprint for {coordinator_id}: {output}")


def main():
    RUNTIME.mkdir(parents=True,exist_ok=True)
    group_key=RUNTIME/"admission-group.key"
    if not group_key.exists():
        group_key.write_bytes(secrets.token_bytes(32))
        group_key.chmod(0o600)
    a=fingerprint("coordinator-a","coord-a")
    b=fingerprint("coordinator-b","coord-b")
    (RUNTIME/"coord-a-peers.txt").write_text(f"# url coordinator-id fingerprint\nhttp://coordinator-b:8788 coord-b {b}\n",encoding="utf-8")
    (RUNTIME/"coord-b-peers.txt").write_text(f"# url coordinator-id fingerprint\nhttp://coordinator-a:8787 coord-a {a}\n",encoding="utf-8")
    (RUNTIME/"seeds-a.txt").write_text(f"http://coordinator-a:8787 coord-a {a}\nhttp://coordinator-b:8788 coord-b {b}\n",encoding="utf-8")
    (RUNTIME/"seeds-b.txt").write_text(f"http://coordinator-b:8788 coord-b {b}\nhttp://coordinator-a:8787 coord-a {a}\n",encoding="utf-8")
    (RUNTIME/"host-seeds.txt").write_text(f"http://127.0.0.1:8787 coord-a {a}\nhttp://127.0.0.1:8788 coord-b {b}\n",encoding="utf-8")
    print("Pinned coordinator keys prepared under deploy/runtime/ (ignored by git).")

if __name__=="__main__":
    main()
