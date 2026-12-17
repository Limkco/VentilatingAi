# Contributing to VentilatingAI

Thanks for helping improve VentilatingAI. This is an experimental Python project; changes should preserve the documented privacy, accounting and federation boundaries.

## Before opening an issue or pull request

- Search existing issues and open pull requests first.
- For suspected security vulnerabilities, do **not** file a public issue. Follow [SECURITY.md](SECURITY.md).
- For user-facing changes, include tests and update the relevant documentation (README, English README, user guide, deployment guide or security review).
- Do not include real prompts, model outputs, private keys, seed credentials, production database contents, IP addresses or personal data in commits, logs, screenshots or fixtures. Use synthetic data.

## Local development

Requirements: Python 3.10+ and Git. Docker is optional and is not required for the unit suite.

```bash
git clone https://github.com/Limkco/VentilatingAi.git
cd VentilatingAi
python3 -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m compileall -q src tests scripts
bash -n scripts/*.sh
PYTHONPATH=src python scripts/simulate_points_economy.py
```

On Windows, run the Python tests/compile commands in PowerShell; `bash -n` requires Git Bash or another Bash shell. Docker Compose and hardware TEE tests are not part of the default unit suite. Mark those checks as not run unless actually exercised.

## Code and test expectations

- Keep API validation fail-closed for identity, signature, attestation and privacy-mode changes.
- Add tests for success and rejection paths, replay/idempotency, timeout/offline behavior, and data not disclosed to public endpoints.
- Keep point accounting bounded by escrow. Test retries and duplicate settlement paths.
- Do not silently downgrade privacy. Worker-visible execution must remain clearly disclosed; no TEE claim without integrated and tested hardware execution.
- Use deterministic seeds for simulations and report exactly what is modeled. Do not characterize synthetic results as real-world security or economics guarantees.
- Keep browser-facing dashboards bound to loopback unless a separately reviewed authentication and deployment design is introduced.
- Avoid logging task contents, decrypted outputs, secrets or private keys. Use placeholder/synthetic fixtures.
- For changes that alter supported configuration or stored state, document migration, backup and rollback implications.

## Pull request checklist

- [ ] Explain the user problem and the implementation approach.
- [ ] Include focused tests and run the complete unittest suite locally.
- [ ] Run Python compile checks and `git diff --check`; run relevant shell/platform validation.
- [ ] Update docs and user-facing examples; verify paths/flags against the current CLI.
- [ ] State what was not tested (Windows, Docker, multi-host networking, Ollama, or hardware).
- [ ] Include security/privacy and compatibility boundaries.
- [ ] Keep release/version changes in a dedicated, reviewed release PR; do not publish a release from an unmerged branch.

Use small, focused changes where practical. Reviewers may request scope reduction or additional tests before approval.
