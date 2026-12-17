# Optional anonymous crash telemetry

Telemetry is **off by default**. No report is sent unless the current OS user explicitly enables it. There is no hosted VentilatingAI collector bundled or implied; the user chooses and operates/trusts an HTTPS receiver.

```sh
# English or Chinese prompts; choose the HTTPS receiver explicitly.
python -m ventilating_ai.client --lang en telemetry enable \
  --endpoint https://telemetry.example.org/v1/crashes
python -m ventilating_ai.client --lang zh telemetry status
python -m ventilating_ai.client --lang en telemetry disable
```

The preference is stored at `${XDG_CONFIG_HOME:-~/.config}/ventilatingai/telemetry.json` with owner-only permissions and shared by the Client, Worker, and Coordinator CLIs running as that OS user. Setting `VAI_LANG=en` or `VAI_LANG=zh` selects the default prompt language; an explicit `--lang` overrides it. `--plain` sets `NO_COLOR=1` and `TERM=dumb` for terminal/screen-reader integrations.

Only uncaught top-level CLI exceptions are eligible. Expected API errors and normal task failures are not crash telemetry. The payload is an allowlist: schema version, event category, component, app version, Python major/minor, broad platform family, a bounded exception class, stable VAI error code, and UTC date (day precision). It never includes exception text, stack traces, prompts, results, account/Worker IDs, arguments, hostname, IP, local paths, or a stable device/install identifier. HTTPS is required; embedded endpoint credentials are rejected. Upload failures are silently ignored so they cannot mask the original error. The request has a short timeout.

Disable is immediate for subsequent failures. To remove the stored preference as well, delete the telemetry configuration file above. The user-chosen receiver controls its own transport logs, retention, backups, and access policy; review those before enabling. Do not opt in on a shared account without the account owner's consent.
