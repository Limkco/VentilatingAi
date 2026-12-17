#!/usr/bin/env python3
"""One-command local install-to-settlement-to-export acceptance smoke test.

Run from the repository root with: python scripts/smoke_e2e.py
This intentionally enables the development faucet and same-IP bypass on loopback only.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


def wait_for(description,predicate,timeout,logs=()):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():
            return
        time.sleep(0.2)
    tail=[]
    for path in logs:
        if path.exists():
            tail.extend(path.read_text(encoding="utf-8",errors="replace").splitlines()[-30:])
    raise RuntimeError(f"timed out waiting for {description}"+("\n"+"\n".join(tail) if tail else ""))


def main():
    work=Path(tempfile.mkdtemp(prefix="vai-e2e-smoke-"))
    children=[]
    log_handles=[]
    try:
        install_target=work/"installed-package"
        install_target.mkdir()
        source=work/"source"
        source.mkdir()
        shutil.copy2(ROOT/"pyproject.toml",source/"pyproject.toml")
        shutil.copy2(ROOT/"README.md",source/"README.md")
        shutil.copytree(ROOT/"src",source/"src",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
        print("[1/6] Installing the package into an isolated target...",flush=True)
        install=subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check",
                                "--no-deps","--target",str(install_target),str(source)],
                               cwd=work,check=False,timeout=180,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        if install.returncode:
            raise RuntimeError("VAI-5103 package installation failed:\n"+install.stdout[-6000:])
        env=os.environ.copy()
        env["PYTHONPATH"]=str(install_target)
        env.pop("VAI_RELEASE_PATH",None)
        cli=[sys.executable,"-m","ventilating_ai.client"]
        version=subprocess.run(cli+["--version"],cwd=work,env=env,check=True,capture_output=True,text=True,timeout=20).stdout.strip()
        print(f"      installed CLI: {version}",flush=True)

        port=free_port()
        base_url=f"http://127.0.0.1:{port}"
        coordinator_log=work/"coordinator.log"
        log_handles.append(coordinator_log.open("w",encoding="utf-8"))
        coordinator=[sys.executable,"-m","ventilating_ai.coordinator","--host","127.0.0.1",
                     "--port",str(port),"--db",str(work/"coordinator.sqlite3"),
                     "--data-dir",str(work/"coordinator-keys"),"--allow-dev-faucet",
                     "--allow-shared-ip-demo","--audit-probability","1.0"]
        children.append(subprocess.Popen(coordinator,cwd=work,env=env,stdout=log_handles[-1],stderr=subprocess.STDOUT))
        def coordinator_ready():
            try:
                with urllib.request.urlopen(base_url+"/health",timeout=1) as response:
                    return response.status==200
            except Exception:
                return False
        wait_for("Coordinator health endpoint",coordinator_ready,30,[coordinator_log])

        print("[2/6] Registering three local Workers...",flush=True)
        worker_ids=["smoke-worker-a","smoke-worker-b","smoke-worker-c"]
        worker_logs=[]
        for worker_id in worker_ids:
            worker_log=work/f"{worker_id}.log"
            worker_logs.append(worker_log)
            log_handles.append(worker_log.open("w",encoding="utf-8"))
            command=[sys.executable,"-m","ventilating_ai.node","--coordinator",base_url,
                     "--worker-id",worker_id,"--data-dir",str(work/"workers"/worker_id),
                     "--poll-interval","0.1","--long-poll-seconds","1"]
            children.append(subprocess.Popen(command,cwd=work,env=env,stdout=log_handles[-1],stderr=subprocess.STDOUT))
        for worker_id,worker_log in zip(worker_ids,worker_logs):
            wait_for(f"{worker_id} registration",lambda p=worker_log:p.exists() and any(marker in p.read_text(encoding="utf-8",errors="replace") for marker in ("registered with its home Coordinator","已向归属 Coordinator 注册")),30,[worker_log,coordinator_log])
        wait_for("three online Workers",lambda:all(child.poll() is None for child in children[1:]),5,worker_logs)

        owner="smoke-user"
        common=cli+["--coordinator",base_url,"--state-dir",str(work/"client-data")]
        print("[3/6] Funding the demo client account...",flush=True)
        subprocess.run(common+["grant-demo","--owner",owner,"--amount","10"],cwd=work,env=env,check=True,timeout=20,capture_output=True,text=True)

        print("[4/6] Submitting a task and waiting for majority settlement...",flush=True)
        ask=subprocess.run(common+["ask","--owner",owner,"--privacy-mode","worker-visible",
                                  "--prompt","Reply with exactly the word smoke-ok","--timeout","45",
                                  "--poll-interval","0.2"],cwd=work,env=env,check=True,timeout=70,capture_output=True,text=True)
        if "status" not in ask.stdout.lower() and "smoke" not in ask.stdout.lower():
            raise RuntimeError("task command returned without a result:\n"+ask.stdout+"\n"+ask.stderr)
        balance=json.loads(subprocess.run(common+["balance","--owner",owner],cwd=work,env=env,
                                          check=True,timeout=20,capture_output=True,text=True).stdout)
        worker_balances=[]
        for worker_id in worker_ids:
            payload=json.loads(subprocess.run(common+["worker-balance","--owner",owner,"--worker-id",worker_id],
                                              cwd=work,env=env,check=True,timeout=20,capture_output=True,text=True).stdout)
            worker_balances.append(payload["balance"])
        if balance.get("balance")!=7 or worker_balances!=[1,1,1]:
            raise RuntimeError(f"unexpected settled balances: client={balance}, workers={worker_balances}")
        print(f"      settlement confirmed: client={balance['balance']} points, Workers={worker_balances}",flush=True)

        print("[5/6] Exporting and deleting the client's local identity and audit data...",flush=True)
        archive=work/"smoke-user-export.zip"
        exported=subprocess.run(common+["export-and-delete","--owner",owner,"--output",str(archive)],
                                cwd=work,env=env,check=True,timeout=20,capture_output=True,text=True)
        metadata=json.loads(exported.stdout)
        owner_dir=work/"client-data"/owner
        if owner_dir.exists() or not archive.is_file() or metadata.get("files_exported",0)<1:
            raise RuntimeError("export-and-delete did not produce an archive and remove the local identity directory")
        with zipfile.ZipFile(archive) as bundle:
            names=bundle.namelist()
            if not any("privacy-audit.jsonl" in name for name in names):
                raise RuntimeError("export archive is missing the privacy audit history")
            if not any(name.endswith("signing_private.pem") for name in names):
                raise RuntimeError("export archive is missing the local signing identity")
            if not any(name.endswith("encryption_private.pem") for name in names):
                raise RuntimeError("export archive is missing the local encryption identity")

        print("[6/6] Smoke test passed: install → registration → task → settlement → export/delete.",flush=True)
        print(f"      temporary artifacts: {work}",flush=True)
        if os.environ.get("VAI_SMOKE_KEEP")!="1":
            shutil.rmtree(work,ignore_errors=True)
            print("      temporary artifacts removed",flush=True)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in reversed(children):
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill();child.wait(timeout=5)
        for handle in log_handles:
            handle.close()
        if work.exists() and os.environ.get("VAI_SMOKE_KEEP")!="1":
            shutil.rmtree(work,ignore_errors=True)


if __name__=="__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        detail=(exc.stdout or "")+(exc.stderr or "")
        print(f"VAI-1400 E2E smoke command failed with exit {exc.returncode}: {detail[-6000:]}",file=sys.stderr)
        raise SystemExit(1) from exc
    except (OSError,RuntimeError,subprocess.SubprocessError,ValueError) as exc:
        print(f"VAI-1400 E2E smoke failed: {exc}",file=sys.stderr)
        raise SystemExit(1) from exc
