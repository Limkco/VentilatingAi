# Worker and Coordinator resource modes

## Worker idle budget

The normal Worker idle policy is configurable:

```text
--idle-cpu-percent-limit 5
--idle-memory-limit-mb 256
--idle-sleep-after 300
--idle-sleep-seconds 15
```

- **CPU:** while idle, the Worker samples process CPU-time delta against wall time and inserts additional sleep if the sampled interval exceeds its target. The default is 5% of one logical CPU. This is best-effort process-local throttling, not a cgroup quota or hard real-time guarantee. Inference is not throttled while a task is running.
- **Memory:** RSS is sampled on Linux using `/proc/self/statm` (other platforms use an available peak-RSS estimate). Default idle RSS ceiling is 256 MiB. If a sample exceeds the ceiling, the Worker logs `VAI-5201` and exits so the OS can reclaim memory. On platforms where RSS cannot be measured, the guard is unavailable. This limit is for the Worker process, not a separately running Ollama/model process.
- **Automatic sleep:** after 300 idle seconds, the Worker sleeps 15 seconds per cycle and then wakes to send overdue heartbeats and resume polling. The maximum configured nap is 20 seconds because Coordinator liveness currently expires after 30 seconds. `--idle-sleep-after 0` begins sleep immediately.

## Low-resource profile

Use `--low-memory` on a Worker to apply a conservative preset: idle CPU target up to 2%, idle RSS ceiling up to 192 MiB, sleep after at most 60 idle seconds, sleep for at most 20 seconds, shorter claim waits, slower polling, and dashboard disabled. Explicit stricter values are preserved. It does not load or unload an external model service.

Use `--low-memory` on the Client to cap prompt chunks at 1200 characters and disable local merge-model synthesis. Use `--low-memory` on the Coordinator to cap SQLite's page cache at 8 MiB, disable mmap, and store temporary tables on disk. This trades throughput and temporary I/O for lower resident memory.

The v0.9 target is ≤5% sampled Worker idle CPU and ≤256 MiB idle Worker RSS on the reference Linux environment; low-memory mode aims for ≤2% and ≤192 MiB. These remain measured targets, not a 24-hour, all-platform certification. Python/runtime, allocator, dashboard, TLS, workload and host hardware affect results. Use OS/container controls for hard production quotas.

## Plain text and localization

All three main CLIs accept `--lang en|zh` or `VAI_LANG=en|zh`; common prompts and API errors are translated. `--plain` sets `NO_COLOR=1` and `TERM=dumb`; current CLI output is text/JSON and contains no color-dependent status. These switches do not translate JSON field names or remote model output.
