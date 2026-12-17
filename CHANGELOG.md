# Changelog

## 0.3.0 — 2026-12-16

- Replace shared-secret federation authentication with pinned Ed25519 coordinator identities and replay-protected requests.
- Add seed-file public-key fingerprints and client/node coordinator pin checks.
- Start workers at zero reputation; add per-device identity binding, per-source registration limits, and reputation-tiered task admission.
- Add bounded outbound worker long polling for NAT-friendly home-node operation.
- Print task result, remaining point balance, and assigned worker reputation from one client command; improve actionable error messages.
- Add package version metadata, release notes, CI tests, and README quick-start diagram.
