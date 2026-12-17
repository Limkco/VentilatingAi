# Worker idle resource budget and sleep behavior

The Worker now has a conservative idle policy, configurable with these CLI flags:

```text
--idle-cpu-percent-limit 5
--idle-memory-limit-mb 256
--idle-sleep-after 300
--idle-sleep-seconds 15
```

- **CPU:** while idle, the Worker samples its process CPU-time delta against wall time. If an interval exceeds the configured share, it inserts additional sleep. The default target is 5% of one logical CPU over sampled idle intervals. This is best-effort process-local throttling, not a cgroup quota or a hard real-time guarantee. It does not throttle inference while a task is running.
- **Memory:** RSS is sampled on Linux using `/proc/self/statm` (other platforms use an available peak-RSS estimate). Default idle RSS ceiling is 256 MiB. If a sample exceeds the configured ceiling, the Worker logs `VAI-5201` and exits so the operating system can reclaim its memory. On platforms where RSS cannot be measured, the guard is unavailable. This ceiling applies to the Worker process, not a separately running Ollama/model process.
- **Automatic sleep:** after 300 seconds without a completed task, the Worker sleeps for 15 seconds per cycle. It then wakes, sends overdue heartbeat/registration traffic, and resumes polling. Sleep is limited to at most 20 seconds because coordinator liveness currently expires after 30 seconds. Set `--idle-sleep-after 0` to enable sleep immediately; set a larger threshold to defer it.

The initial v0.8 target profile is ≤5% idle CPU and ≤256 MiB idle RSS on the reference Linux environment, measured over at least 24 hours. Hardware, Python runtime, allocator, optional dashboard, TLS stack, and worker configuration affect RSS; adjust the ceiling only after measuring the host. Auto-sleep reduces polling overhead but does not unload an external model server. Use OS/container resource controls for hard production quotas.

A non-idle failure or task exception does not count as a completed task; the Worker remains alive and reports task failures as `VAI-5300`. Idle RSS over the ceiling is fail-closed and terminates the process with `VAI-5201`.
