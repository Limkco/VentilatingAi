"""Best-effort idle CPU throttling and RSS guard for Worker processes."""
from __future__ import annotations

import math
import os
import sys
import time
try:
    import resource
except ImportError:  # Windows
    resource=None


def process_cpu_seconds()->float:
    if resource is None:
        return time.process_time()
    usage=resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime+usage.ru_stime)


def resident_memory_bytes()->int|None:
    """Read current RSS where supported; return None if the platform hides it."""
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/statm",encoding="ascii") as handle:
                resident_pages=int(handle.read().split()[1])
            return resident_pages*os.sysconf("SC_PAGE_SIZE")
        except (OSError,ValueError,IndexError):
            return None
    try:
        if resource is None:
            return None
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak if sys.platform=="darwin" else peak*1024)
    except (AttributeError,ValueError):
        return None


def apply_coordinator_low_memory_profile(coordinator):
    coordinator.low_memory=True
    return coordinator


def apply_worker_low_memory_profile(args):
    """Clamp Worker settings to a conservative footprint while honoring stricter limits."""
    args.idle_cpu_percent_limit=min(args.idle_cpu_percent_limit,2.0)
    args.idle_memory_limit_mb=min(args.idle_memory_limit_mb,192.0)
    args.idle_sleep_after=min(args.idle_sleep_after,60.0)
    args.idle_sleep_seconds=min(args.idle_sleep_seconds,20.0)
    args.long_poll_seconds=min(args.long_poll_seconds,1.0)
    args.poll_interval=max(args.poll_interval,0.5)
    args.dashboard=False
    return args


class IdleResourcePolicy:
    """Throttle only while idle; memory limit is a fail-safe exit threshold."""
    def __init__(self,cpu_percent_limit=5.0,memory_limit_mb=256.0,
                 sleep_after_seconds=300.0,sleep_seconds=15.0):
        if not math.isfinite(cpu_percent_limit) or not 0.1<=cpu_percent_limit<=100:
            raise ValueError("idle CPU limit must be from 0.1 to 100 percent")
        if not math.isfinite(memory_limit_mb) or memory_limit_mb<32:
            raise ValueError("idle memory limit must be at least 32 MiB")
        if (not math.isfinite(sleep_after_seconds) or not math.isfinite(sleep_seconds)
                or sleep_after_seconds<0 or not 1<=sleep_seconds<=20):
            raise ValueError("idle sleep threshold must be nonnegative and sleep interval 1..20 seconds")
        self.cpu_percent_limit=float(cpu_percent_limit)
        self.memory_limit_bytes=int(memory_limit_mb*1024*1024)
        self.sleep_after_seconds=float(sleep_after_seconds)
        self.sleep_seconds=float(sleep_seconds)

    def cpu_throttle_seconds(self,cpu_delta,wall_delta):
        """Return additional idle sleep needed to meet the sampled CPU budget."""
        if wall_delta<=0 or cpu_delta<=0:
            return 0.0
        allowed_fraction=self.cpu_percent_limit/100.0
        overrun=cpu_delta/allowed_fraction-wall_delta
        return max(0.0,min(overrun,20.0))

    def over_memory_limit(self,rss_bytes):
        return rss_bytes is not None and rss_bytes>self.memory_limit_bytes

    def auto_sleep_due(self,idle_seconds):
        return idle_seconds>=self.sleep_after_seconds
