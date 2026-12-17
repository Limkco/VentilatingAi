# VentilatingAI 0.4.0

> **Execution flow:** a home Worker makes outbound connections to a Coordinator → the client signs and encrypts a text task → Workers execute locally (the Worker can read plaintext in `worker-visible` mode) → three result digests are compared by majority → points and reputation are settled → the client decrypts and merges results locally.

VentilatingAI is an experimental self-hosted network for text inference. Points are internal, non-transferable accounting units: they are not cash, tokens, or redeemable. **This is not suitable for sensitive data or an untrusted public network without an operator trust decision.**

## Quick start: join an existing network

Ask the network operator for a `seeds.txt` file through a trusted, separate channel. Each line must contain a URL, coordinator ID and SHA-256 public-key fingerprint:

```text
https://coord.example.net:8443 coord-example sha256:<64-hex-fingerprint>
```

Do not trust a fingerprint learned only from the same untrusted connection. Python 3.10+ and Git are required; Ollama is optional.

### Linux / macOS

```bash
curl -fsSL https://raw.githubusercontent.com/Limkco/VentilatingAi/main/scripts/install_node.sh | bash -s -- --seeds-file "$HOME/seeds.txt" --worker-id my-node --ollama-model qwen2.5:3b
```

If Ollama is running and has a model installed, the installer selects the first installed model unless `--ollama-model` is supplied. Without a local model, the node uses the clearly marked placeholder fallback. The node creates persistent identity keys under `~/.local/share/ventilatingai` and starts registering and polling. Press Ctrl-C to stop it.

### Windows PowerShell

Install Git for Windows and Python 3.10+ first, then run:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/Limkco/VentilatingAi/main/scripts/install_node.ps1 -OutFile "$env:TEMP\vai-install.ps1"; & "$env:TEMP\vai-install.ps1" -SeedsFile "$HOME\seeds.txt" -WorkerId my-node -OllamaModel qwen2.5:3b
```

The installer stores identity and environment files in `%LOCALAPPDATA%\VentilatingAI`. See [the user guide](docs/user-guide.md) for platform prerequisites and manual setup.

With `--dashboard` (enabled by the installers), open [http://127.0.0.1:8765/](http://127.0.0.1:8765/) on that same computer to view this node's online status, completed tasks, point balance and reputation change. It is read-only and bound to loopback.

## Client task templates

With a client environment installed (`python -m pip install .`) and the operator's pinned seeds file:

```bash
python -m ventilating_ai.client --coordinator https://coord.example.net:8443 --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template translate --target-language Japanese --text "Hello, world"
python -m ventilating_ai.client --coordinator https://coord.example.net:8443 --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template summarize --text "Long document text..."
python -m ventilating_ai.client --coordinator https://coord.example.net:8443 --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template explain-code --text 'print("hello")'
```

The templates are prompt scaffolds, not specialist models or correctness guarantees. You can also pass `--prompt` for a free-form task. `worker-visible` is an explicit confirmation that executing Workers can see task text.

## Run a Coordinator

A small Linux VM with a persistent disk can run one Coordinator. See the complete [Coordinator deployment guide](docs/coordinator-deployment.md) for DNS, direct TLS, firewall, systemd, backups, monitoring and recovery. Do not run `scripts/start_federation.sh` on a public server; it is a local demo launcher. Keep `VAI_ALLOW_DEV_FAUCET=0`.

The anonymous `GET /v1/network/health` endpoint reports cached online-node count and 24-hour task outcome aggregates for the responding Coordinator. It does not return task content, task IDs, account IDs or Worker IDs. It is not a global consensus metric.

## Privacy, settlement and trust boundaries

- Default audited tasks are executed by three independently grouped Workers. Each task escrows one point per assignment. A majority gets one point per winning Worker; unused escrow is returned. A no-majority result or task timeout is refunded. A successful result does not prove semantic correctness.
- An assignment with a Worker heartbeat stale for over 30 seconds may be reissued to an unused eligible Worker using the task's pre-encrypted envelope; escrow is unchanged and the offline Worker receives no reward. If no replacement is available, the task remains until its original deadline, then refunds. This is not atomic cross-Coordinator recovery.
- Chunk splitting and result merging happen client-side. Optional synthesis uses only a loopback Ollama service. Heuristic redaction may miss sensitive text; the fixture test's miss rate is not a real-world guarantee.
- `confidential` admission checks fresh attestation, but no hardware enclave executor is integrated. A real confidential task is refused before Worker decryption. Simulation requires explicit demo opt-ins and does not provide hardware protection. `tee` remains rejected.
- Device/IP grouping and identity binding raise the cost of collusion but do not prove unique people or physical machines. Cross-Coordinator IP grouping requires the peers to share a private admission-group key out-of-band.
- The local point ledger is SQLite state at one Coordinator, not a global consensus protocol. Balances cannot be transferred or cashed out. A single low-cost server is a single point of failure.

See [security review](docs/security-review.md), [point economy model](docs/point-economy.md), [upgrade notes](.github/release-notes-v0.4.0.md), and [changelog](CHANGELOG.md).

## Development

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python scripts/simulate_points_economy.py
```

CI runs the test suite on Python 3.10, 3.11 and 3.12. Contribution and coordinated disclosure instructions are in [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
