# v0.9.0 testnet preparation gate

v0.9.0 is a preparation and controlled-testnet release line, not a production-readiness label. Before opening a testnet to volunteers, close or explicitly accept each item below:

- [ ] Publish the 10-operator onboarding cohort, consent/data policy, test dates, update channel, and a dated reset/cleanup plan.
- [ ] Publish signed seed configuration and fingerprints via an independent channel; name primary/backup on-call and verify `/health`, `/v1/protocol`, TLS, backups, disk, and clock.
- [ ] Exercise install, registration, synthetic task, audited settlement, report/appeal intake, export/delete, error-code guidance, and low-memory sleep/wake from distinct networks.
- [ ] Run the one-command smoke test from a clean install; keep loopback development faucet/same-IP bypass out of public deployment.
- [ ] Ensure telemetry is off in fresh installs; only an explicit HTTPS endpoint opt-in can transmit the documented allowlisted crash payload. Provide a privacy contact and retention information.
- [ ] Verify `--lang en` and `--lang zh`, `VAI_LANG`, plain mode, screen-reader output and low-memory settings on at least one constrained device.
- [ ] Establish incident severity, escalation, maintenance notice, key compromise response, appeal review, database restore, testnet pause, and second-operator data cleanup procedures.
- [ ] Record test topology, operator count (not personal details), software hashes, outcomes, resource samples, incidents and unresolved risks. Do not describe loopback tests as cross-network verification.

## Last-mile checklist before 1.0

This is a release blocker list, not an aspiration list. Each item needs an owner, evidence link, and reviewer sign-off:

1. **Real TEE:** supported hardware/runtime, confidential inference boundary, trusted root/measurement policy, quote freshness/revocation, adversarial tests, and independent review.
2. **Consensus:** formal safety/liveness and fault assumptions; quorum/finality protocol; partition/equivocation/crash tests; prevention of unilateral point issuance or duplicate settlement.
3. **Cross-network:** independent organizations and regions, real NAT/TLS/firewall/clock conditions, peer loss/rejoin, recovery and settlement; published metrics and raw reproducible test method.
4. **Security/privacy:** external security assessment with no open critical/high findings, data-flow/threat model, retention/remote deletion reality, encrypted backup/restore, key rotation, incident rehearsal, and audited report/appeal policy.
5. **Operations:** supported OS/Python matrix, 24-hour resource observations, install/upgrade/rollback and migration tests, SLOs, monitoring, runbooks, on-call and support/deprecation policy.
6. **Release evidence:** clean artifacts and hashes, complete tests, docs consistent with shipped behavior, telemetry/privacy notice approved, and all limitations/known risks published.

Real TEE, consensus, and independent cross-network proof are not optional substitutions for the local smoke tests or a 10-node testnet.
