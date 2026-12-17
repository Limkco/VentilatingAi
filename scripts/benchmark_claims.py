#!/usr/bin/env python3
"""Benchmark 50 concurrent signed HTTP worker claims against a temporary local Coordinator."""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import platform
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))

from cryptography.hazmat.primitives import serialization
from ventilating_ai.benchmark import summarize_claims
from ventilating_ai.coordinator import Coordinator, Handler
from ventilating_ai.crypto import load_or_create_signing, public_pem
from ventilating_ai.http_client import request_json

_BARRIER=None


class BenchmarkServer(ThreadingHTTPServer):
    request_queue_size=128
    daemon_threads=True


class QuietHandler(Handler):
    def log_message(self,fmt,*args):
        return


def _worker_init(barrier):
    global _BARRIER
    _BARRIER=barrier


def _claim_once(base_url,worker_id,private_key_pem):
    try:
        _BARRIER.wait(timeout=60)
    except Exception as exc:
        return {"worker_id":worker_id,"ok":False,"latency_ms":None,
                "started_at":None,"finished_at":None,"error":type(exc).__name__}
    start=time.perf_counter()
    try:
        signing=serialization.load_pem_private_key(private_key_pem,password=None)
        _,result=request_json(base_url,"POST","/v1/workers/claim",{"worker_id":worker_id},
                              identity=("node",worker_id,signing))
        ok=bool(result.get("task") and result["task"].get("task_id"))
        error=None if ok else "empty_claim"
    except Exception as exc:
        ok=False
        error=f"{type(exc).__name__}: {exc}"
    end=time.perf_counter()
    return {"worker_id":worker_id,"ok":ok,"latency_ms":(end-start)*1000,
            "started_at":start,"finished_at":end,"error":error}


def run_benchmark(workers=50):
    if workers<2 or workers>200:
        raise ValueError("worker count must be between 2 and 200")
    with tempfile.TemporaryDirectory(prefix="vai-claim-bench-") as tmp:
        root=Path(tmp)
        coordinator=Coordinator(root/"coordinator.sqlite3",root/"keys",False,0.0,120,
                                "bench-coordinator","http://127.0.0.1:0")
        server=BenchmarkServer(("127.0.0.1",0),QuietHandler)
        server.coordinator=coordinator
        coordinator.public_url=f"http://127.0.0.1:{server.server_port}"
        import threading
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        keys=[]
        now=time.time()
        try:
            with coordinator.connect() as db:
                for i in range(workers):
                    worker_id=f"bench-worker-{i:03d}"
                    signing=load_or_create_signing(root/"worker-keys"/worker_id)
                    signing_pem=signing.private_bytes(serialization.Encoding.PEM,
                                                      serialization.PrivateFormat.PKCS8,
                                                      serialization.NoEncryption())
                    keys.append((worker_id,signing_pem))
                    db.execute("INSERT INTO workers(worker_id,encryption_public_key,signing_public_key,last_seen,reputation,registration_ip,device_fingerprint) VALUES(?,?,?,?,0,?,?)",
                               (worker_id,"unused-in-claim-bench",public_pem(signing.public_key()),now,
                                f"198.51.100.{i%250+1}",f"bench-device-{i}"))
                    db.execute("INSERT INTO accounts(account_id,balance) VALUES(?,0)",(worker_id,))
                    task_id=f"bench-task-{i:05d}"
                    db.execute("INSERT INTO tasks(task_id,owner_id,client_public_key,client_signing_public_key,privacy_mode,status,escrow,audit_required,created_at,deadline,declaration_json) VALUES(?,?,?,?,'worker-visible','pending',0,0,?,?,?)",
                               (task_id,"benchmark-owner","unused-public-key","unused-signing-key",now,now+120,"{}"))
                    db.execute("INSERT INTO task_workers(task_id,worker_id,role,worker_coord_url,envelope_json) VALUES(?,?,? ,?,?)",
                               (task_id,worker_id,"primary",coordinator.public_url,json.dumps({"benchmark":True})))
            context=multiprocessing.get_context("spawn")
            with context.Manager() as manager:
                barrier=manager.Barrier(workers)
                pool=ProcessPoolExecutor(max_workers=workers,mp_context=context,
                                         initializer=_worker_init,initargs=(barrier,))
                try:
                    futures=[pool.submit(_claim_once,coordinator.public_url,wid,pem) for wid,pem in keys]
                    records=[future.result(timeout=90) for future in as_completed(futures)]
                finally:
                    pool.shutdown(wait=True,cancel_futures=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    summary=summarize_claims(records)
    errors={}
    for record in records:
        if record.get("error"):
            errors[record["error"]]=errors.get(record["error"],0)+1
    return {**summary,"tasks_queued":workers,"errors":errors,
            "transport":"signed HTTP over loopback","database":"temporary local SQLite",
            "inference_included":False,"machine":{"os":platform.platform(),"python":platform.python_version(),
                                                   "logical_cpus":os.cpu_count()}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,default=50)
    args=parser.parse_args()
    result=run_benchmark(args.workers)
    print(json.dumps(result,indent=2,sort_keys=True))
    if result["failures"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
