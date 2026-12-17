# Changelog

## 0.6.0 — proposed, 2026-12-16 (not yet released)

- Add self-reported model name, quantization and quality tiers, minimum-tier task admission, sampled runtime-profile comparison, and persistent downgrade on mismatch.
- Add signed, declarative third-party task-template plugins with publisher-key pinning and no executable plugin code.
- Add opt-in signed node package updates with HTTPS checks, SHA-256 and Ed25519 verification, staging/import smoke tests, atomic version activation, and startup rollback.
- Add a client-local privacy audit history containing task/Worker/profile/redaction metadata without prompt or result content, plus list/delete commands.
- Add v0.6.0 upgrade and operational boundary documentation.

## 0.5.0 — 2026-12-16 (released)

- Restrict reputation gains to eligible Workers on majority-verified audited tasks; same-device/network-group client activity and unaudited single-Worker tasks earn no reputation.
- Add an encrypted per-client offline prompt outbox that retries queued asks when connectivity returns.
- Add an opt-in, owner-authorized replica takeover exercise for unfinished tasks, with origin-owned settlement explicitly left pending.
- Add a 50-process local signed-claim benchmark, recorded run, failover exercise notes, and 0.4.0-to-0.5.0 upgrade guidance.
- Add additive SQLite schema migrations for reputation eligibility, replica declarations, and takeover state.

## 0.3.0 — 2026-12-16

- Replace shared-secret federation authentication with pinned Ed25519 coordinator identities and replay-protected requests.
- Add seed-file public-key fingerprints and client/node coordinator pin checks.
- Start workers at zero reputation; add per-device identity binding, per-source registration limits, and reputation-tiered task admission.
- Add bounded outbound worker long polling for NAT-friendly home-node operation.
- Print task result, remaining point balance, and assigned worker reputation from one client command; improve actionable error messages.
- Add package version metadata, release notes, CI tests, and README quick-start diagram.

## 0.4.0 — 2026-12-16

- Add Linux/macOS Bash and Windows PowerShell node installers with pinned-seed validation, isolated Python environments, persistent identities, optional Ollama detection, and direct network registration.
- Add a loopback-only, read-only contribution dashboard and authenticated per-worker statistics for completed work, earned points, and reputation changes.
- Add client templates for translation, summarization, and code explanation while preserving free-form prompts.
- Publish anonymous coordinator health aggregates: live worker count and 24-hour task completion rate without task, account, or node identifiers.
- Document the 0.3.0 to 0.4.0 upgrade and data/key preservation requirements.
