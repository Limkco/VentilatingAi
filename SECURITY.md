# Security policy and vulnerability reporting

## Supported versions

Security fixes are currently accepted for the latest published release. At this time that is **v0.9.0**. Older versions may be affected and should be upgraded after preserving the required data and identity keys; see the release upgrade notes. There is no paid bug bounty or guaranteed service-level response commitment.

**Dependency notice (2026-12-16):** v0.9.0 allowed `cryptography<47`; a preparation-time `pip-audit` scan reported advisories for a resolved `cryptography==46.0.7`. A proposed v0.9.1 preparation change raises the floor to 50.0.2, but that fix is not part of the published v0.9.0 release. Do not treat the proposed change as shipped until a new release is published.

## Report privately

Please do not report exploitable vulnerabilities in public GitHub issues, discussions, pull requests, social media, or this repository's public test fixtures.

1. On the repository's GitHub page, open **Security → Advisories → Report a vulnerability** (GitHub private vulnerability reporting / draft security advisory). Include a concise impact description, affected version/commit, deployment assumptions, and safe reproduction steps.
2. If that private-report action is not enabled or is unavailable to you, contact the repository maintainers through their GitHub profile and request a private disclosure channel. Do not post exploit details while waiting. Repository maintainers should enable GitHub private vulnerability reporting so this fallback is unnecessary.
3. Do not attach live user data, real task prompts/results, credentials, private keys, seed files, production database backups, or personal information. Use a minimal synthetic reproducer.

We will acknowledge reports when practicable, investigate severity and affected releases, and coordinate a fix and disclosure timeline with the reporter. Please allow time for a fix before public disclosure; we will not ask you to conceal an immediate risk indefinitely. If a report is not reproducible, we may request more detail through the private channel.

## Scope and known security boundaries

The project is experimental. Please consider the following when assessing impact:

- `worker-visible` tasks disclose plaintext input to assigned Workers during execution. This is intentional and documented, not a confidential-computing mode.
- `confidential` currently has attestation admission checks but **no hardware TEE execution provider**; real confidential work is refused before decryption. Demo/simulated proof does not protect plaintext.
- Coordinator federation is not Byzantine consensus or cross-Coordinator atomic settlement. A Coordinator and its database/key remain within the trust boundary.
- Point balances are internal non-transferable accounting units, not cash or redeemable tokens. The development faucet is disabled by default; do not enable it on public deployments.
- Redaction is heuristic and can miss sensitive information. It is not a DLP guarantee.
- The local Worker dashboard is read-only and binds to loopback; the public health endpoint contains aggregates only. Denial-of-service reports should include a rate/impact description and avoid sending disruptive traffic to systems you do not own.

A vulnerability report is welcome if these documented limits can be bypassed in a way that changes the actual exposure or impact. Security review notes are in [`docs/security-review.md`](docs/security-review.md).
