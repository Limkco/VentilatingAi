# VentilatingAI v0.4.0

VentilatingAI 0.4.0 focuses on first-run usability and observable network health.

## Highlights

- One-command Linux/macOS node installation and a PowerShell installer for Windows.
- Installers verify the pinned coordinator seed file format, create a Python virtual environment, preserve node identity under the user's data directory, detect local Ollama, and start registration/task polling.
- Local-only contribution dashboard for node online status, completed tasks, earned point balance, current reputation, and recent reputation changes.
- Translation, summarization, and code-explanation task templates in the client.
- Anonymous public coordinator health metrics: online node count and recent completion rate, with no prompt, result, account ID, or worker ID fields.

## Upgrade from 0.3.0

1. Back up `.vai/` and the coordinator's persistent database/keys before upgrading. Do not remove or replace node identity/device keys when reinstalling.
2. Keep using the same operator-issued `seeds.txt`; verify its coordinator IDs and SHA-256 fingerprints through an independent trusted channel. The installers reject incomplete seed lines and do not implement trust-on-first-use.
3. Upgrade the Python package/environment to 0.4.0 and restart the node. Database schema additions are created automatically; reputation-change history begins at upgrade time, so older deltas are not reconstructed.
4. Optionally start a node with `--dashboard` to view `http://127.0.0.1:8765/`. It binds only to loopback and is read-only.
5. Ollama remains optional. Install and pull a model locally, then pass `--ollama-model TAG`; without a configured model, the existing explicit placeholder fallback remains.

## Security and scope

The panel is local to the running node and uses its existing signed identity to query only that node's stats. Public health metrics are coordinator-local aggregates (the online count includes cached federated workers; task-rate values are for this coordinator only), not global consensus. Worker-visible tasks still expose input text to executing Workers. Point balances are internal non-transferable accounting units, not cash or tokens. Release artifacts should only be published after the 0.4.0 PR is reviewed and merged.
