# Roadmap to 1.0

**Status:** v0.8.0 and v0.9.0 have been released. The v0.9.0 release prepares testnet operations and usability controls; it does not claim that a 10-operator testnet, external security audit, reproducible release process, production TEE, consensus, or independent cross-network validation has completed. v0.9.1 preparation tracks audit-package, dependency supply-chain, and release-artifact work. No 1.0 date is promised. A release number is not a production-readiness claim.

## 1.0 exit criteria

A 1.0 candidate is acceptable only when all of the following have evidence in a repeatable release record:

1. **Install and upgrade reliability**
   - Clean installation succeeds on supported Python versions and documented Linux distributions without importing from the source checkout.
   - A supported upgrade preserves identities and coordinator data; rollback behavior is exercised on a failed upgrade.
   - The one-command local smoke test passes from a clean temporary environment and verifies task settlement and export contents.
2. **Security and privacy assurance**
   - Threat model and data-flow inventory are reviewed and match the implementation, including coordinator visibility, logs, backups, and federation metadata.
   - External security review has no unresolved critical/high findings; key rotation, compromise response, rate limits, and abuse-report retention are documented.
   - User export and deletion semantics are tested for local state and explicitly specify remote retention, replicas, logs, backups, and legal holds.
3. **Real confidential execution (hard problem)**
   - At least one supported, production-grade TEE runtime executes task inference inside the measured boundary; plaintext is never passed to the host-side model adapter or logs.
   - Remote attestation is rooted in vendor/administrator trust material, freshness and revocation are enforced, and measurement upgrades have a controlled policy.
   - Independent red-team tests demonstrate rejection of forged, stale, replayed, downgraded, and mis-bound quotes. Simulated attestation is never counted as production evidence.
4. **Consensus and settlement integrity (hard problem)**
   - A written protocol defines coordinator membership, quorum, leader/partition behavior, finality, replay protection, reorganization/recovery, and point issuance.
   - A Byzantine fault model and safety/liveness properties are stated; adversarial simulations and failure-injection tests cover partitions, equivocation, crashes, and duplicate settlement.
   - No coordinator can unilaterally fabricate cross-coordinator credits or rewrite final settlement; ledger verification and operator recovery are exercised.
5. **Cross-network operation (hard problem)**
   - Independent operators run a reproducible multi-region test across distinct networks, NATs, TLS certificates, clocks, and administrative domains.
   - Measured task completion, settlement, retries, peer loss/rejoin, anti-collusion grouping, rate limits, and recovery meet published SLOs. The test report includes versions, topology, raw metrics, and known failures.
   - A real cross-network test is required; loopback federation demos do not satisfy this gate.
6. **Operational quality**
   - Resource profiles are measured on named reference hardware. Worker idle CPU and RSS targets are met for at least 24 hours, and load, memory pressure, auto-sleep/wake, and shutdown behavior are tested.
   - Monitoring, backup/restore, incident response, supported-version policy, deprecation policy, and operator runbooks are published.
   - All supported platforms pass unit, integration, migration, and release-artifact tests; dependency and build provenance are recorded.

## Hard problems and non-goals for v0.8

- **Real TEE:** vendor-specific enclaves, trusted runtime integration, remote attestation lifecycle, and proof that inference stays inside the measured boundary are not solved by the current software simulation or a signed quote alone.
- **Consensus:** the current coordinator/replica behavior and signed append-only ledger are not a Byzantine consensus protocol. Replication is not consensus and does not guarantee global finality.
- **Cross-network validation:** local HTTP integration tests and loopback demos cannot establish NAT traversal, independent trust, WAN reliability, or production federation safety.
- **Appeal adjudication:** v0.7 supplies report/appeal intake; human review policy and a durable moderation console remain future work.
- **Remote deletion:** local export-and-delete does not erase coordinator databases, replicas, peer logs, backups, or third-party copies.

## Proposed release gates

| Release | Gate | Acceptance evidence |
|---|---|---|
| 0.8.0 | Usability and local operations — released | Smoke script covers package install, Worker registration, audited task completion, balances, and export/delete; error-code handbook matches API responses; idle target is ≤5% sampled CPU and ≤256 MiB RSS on the reference Linux environment; after 5 idle minutes the Worker sleeps in 15-second intervals and wakes before the 30-second liveness expiry. A Worker over its configured RSS ceiling exits so the OS can reclaim memory. These are implementation targets, not long-duration certification. |
| 0.9.0 | Testnet preparation — released | Runbooks, opt-in telemetry, English/Chinese CLI prompts, plain/low-memory controls, and gate documentation shipped. Release/CI tests passed; this does not mean ten independent nodes completed a testnet. |
| 0.9.1 | Audit and release-process preparation — planned | External audit package and known-limitations register ready for engagement; pinned dependency locks, SBOM and vulnerability-scan CI, two-build comparison and SHA-256 release process exercised; recruitment copy reviewed but not published. See [`v0.9.1 checklist`](roadmap-v0.9.1.md), [`audit package`](security-audit-package.md), [`supply-chain procedure`](supply-chain-and-reproducible-builds.md), and [`unpublished recruitment draft`](testnet-recruitment-draft.md). No completed external audit is implied. |
| 1.0.0 | Production acceptance | All six exit criteria above have release evidence, including real TEE, consensus properties, and independent cross-network tests. |

## v0.9.0: final checklist before 1.0

This checklist is deliberately stricter than “the tests pass”. Any unchecked item blocks a 1.0 claim:

- [ ] **Testnet operations:** at least 10 genuinely independent operators/devices; at least 3 independent client task/settlement paths; distinct networks tested; seed primary/backup on-call and restore drill completed; incident and cleanup runbooks exercised.
- [ ] **Telemetry/privacy:** opt-in defaults off in fresh installs; payload allowlist contains no prompts, results, account/Worker IDs, local paths, hostnames, IPs, stack traces, command arguments, or stable device IDs; disable takes effect immediately; endpoint and retention policy are documented.
- [ ] **I18n/accessibility:** `en` and `zh` cover normal prompts and common errors; unknown locale safely falls back; plain mode uses no color/ANSI; keyboard-only and screen-reader review is recorded; no critical workflow relies on color or transient animation.
- [ ] **Low-resource operation:** idle CPU/RSS measured on named devices for 24 hours; low-memory settings complete registration/task/settlement without OOM; automatic sleep wakes and heartbeats before liveness expiry; external model-server memory is measured separately.
- [ ] **Security/privacy:** current threat model and data inventory reviewed; no unresolved critical/high external findings; key rotation, governance rollback, backup restoration, report moderation, remote retention, and incident response are proven in a staging exercise.
- [ ] **Hard technical gates:** production real-TEE inference and attestation; explicit consensus safety/liveness evidence (not replication); independent cross-network/WAN tests under NAT, partitions, restarts and equivocation. These require separate design and review; v0.9 usability work does not satisfy them.
- [ ] **Release hygiene:** supported OS/Python matrix green; clean install/upgrade/rollback; migration fixtures; reproducible artifacts and hashes; operator docs and error-code catalog match the shipped build; known limitations and deprecation/support policy approved.

## Review checklist for each gate

- Link test reports, supported OS/Python matrix, and artifact hashes.
- Record what is simulated, self-reported, or unverified separately from hardware-backed and independently tested claims.
- Document unresolved risks and operator mitigations; do not convert a planned item into a completed guarantee by changing the version string.
- Keep the release open for review until every acceptance criterion for that release is demonstrably met.
