# Local 50-Worker claim benchmark

Run from the repository root (the project virtual environment is optional if dependencies are installed):

```sh
PYTHONPATH=src python scripts/benchmark_claims.py --workers 50
```

The script launches 50 independent Python processes, synchronizes their start, and has each make one authenticated, signed HTTP claim against a temporary Coordinator bound to loopback. Each claim has one queued task. It reports successful claim throughput, wall time, p50/p95/max request latency, failures, host OS, Python version, and logical CPU count. Temporary SQLite data and keys are deleted when the run ends. No model inference, public network, TLS, remote federation, hardware TEE, or production database is involved.

## Recorded run

Recorded in the Arena development sandbox on 2026-12-16: Linux x86_64, Python 3.11.2, 2 logical CPUs.

| Workers / claims | Successful | Failed | Failure rate | Wall time | Successful throughput | p50 | p95 | max |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 50 | 50 | 0 | 0% | 1.068 s | 46.836 claims/s | 933.451 ms | 1026.816 ms | 1038.952 ms |

This is a single local development run, not a capacity promise or statistically representative load test. Results depend strongly on CPU scheduling, process startup, SQLite contention, and host conditions. Re-run on the target machine before sizing a deployment; run a separate end-to-end benchmark with the real inference backend and network topology.
