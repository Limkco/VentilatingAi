"""Small helpers for summarizing local signed-claim load tests."""
from __future__ import annotations

import math


def summarize_claims(records):
    records=list(records)
    if not records:
        raise ValueError("at least one benchmark record is required")
    latencies=sorted(float(r["latency_ms"]) for r in records if r.get("latency_ms") is not None)
    successes=sum(bool(r.get("ok")) for r in records)
    failures=len(records)-successes
    starts=[float(r["started_at"]) for r in records if r.get("started_at") is not None]
    finishes=[float(r["finished_at"]) for r in records if r.get("finished_at") is not None]
    wall=max(finishes)-min(starts) if starts and finishes else 0.0
    def percentile(p):
        if not latencies:
            return None
        return round(latencies[max(0,math.ceil(p*len(latencies))-1)],3)
    return {"workers":len(records),"successes":successes,"failures":failures,
            "failure_rate":round(failures/len(records),6),"wall_seconds":round(wall,6),
            "throughput_claims_per_second":round(successes/wall,3) if wall>0 else 0.0,
            "latency_ms_p50":percentile(0.50),"latency_ms_p95":percentile(0.95),
            "latency_ms_max":round(latencies[-1],3) if latencies else None}
