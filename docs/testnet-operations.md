# Public testnet operations runbook (v0.9 preparation)

This is a controlled, volunteer testnet plan—not a production deployment recipe. Start with 10 independently operated nodes, use test data only, and keep the development faucet/demo overrides off on any publicly reachable Coordinator.

## 1. Recruit and onboard the first 10 nodes

### Before inviting operators

1. Name a testnet coordinator group, primary and backup on-call contacts, incident channel, test window, and shutdown date.
2. Publish the exact software release, supported OS/Python versions, testnet terms, privacy/data-retention statement, and known limitations. State clearly that Worker model/quality claims are self-reported, the current system does not provide production TEE confidentiality or Byzantine consensus, and test points have no monetary value.
3. Select one or more seed Coordinators run by different people/organizations where possible. Publish coordinator IDs, HTTPS URLs, certificate instructions, protocol version, fingerprints via a second authenticated channel, and escalation contacts. Never ask operators to trust a fingerprint learned only from the same connection being verified.
4. Set a non-production testnet policy: no real personal data, no secrets, no paid work, capped traffic, retention window, abuse contact, and an announced reset/cleanup date.
5. Use distinct devices and network paths for the first 10 Workers. Do not use the loopback `--allow-shared-ip-demo` or development faucet flags on a public service. Do not claim 10 identities on one host as 10 independent nodes.

### Recruitment wave

- Recruit 10 named operators, ask each for one Worker identity on a distinct host, and record operator contact and public Worker ID in a private roster; never publish private keys or full IP addresses.
- Wave A (operators 1–3): install the release, verify the signed/pinned seed configuration, register, heartbeat, and run a low-risk worker-visible task. Confirm each Worker can be reached, stays online, and can settle points.
- Wave B (operators 4–7): repeat onboarding; test different ISPs/NATs, clock skew handling, and temporary Coordinator unavailability. Keep task inputs synthetic.
- Wave C (operators 8–10): repeat with one volunteer using a low-resource device. Exercise idle sleep/wake and resource warnings.
- Complete at least 10 successful registrations and 3 independently operated client tasks before calling the initial cohort active. Record IDs, software versions, approximate region/ASN only if volunteers consent, test dates, success/failure counts, and unresolved issues. Revalidate consent before collecting any additional diagnostics.

Example operator setup (replace placeholder values using authenticated operator instructions):

```sh
python -m pip install /path/to/approved-testnet-wheel.whl  # verify the published SHA-256 first
# Write the signed seed lines supplied by the coordinator into seeds.txt.
python -m ventilating_ai.node --seeds-file seeds.txt --worker-id worker-operator-01 \
  --data-dir ~/.vai/nodes --lang en --plain
```

Do not enable simulated attestation for public tests. The first cohort test is not evidence of TEE security, consensus, or production federation correctness.

## 2. Seed Coordinator on-call

### Rotation and readiness

- Maintain a primary and backup on-call per seed, with a documented handoff and escalation path. Before a shift, verify `/health`, `GET /v1/protocol`, disk free space, process uptime, database/WAL size, backup freshness, TLS expiry, clock synchronization, queue depth, and latest successful task settlement.
- Keep Coordinator signing/ledger keys and backups encrypted, access-controlled, and separate from web roots. Validate database restore to a non-production instance on a schedule.
- Publish maintenance windows and protocol/release compatibility. Announce coordinator ID, URL, fingerprint changes through the independent authenticated channel before asking clients to update pins.
- Monitor only aggregates required for operations; do not log decrypted prompts/results or collect node identities beyond the published testnet roster.

### Incident triage

1. Check health/readiness and release version first. A healthy `/health` alone does not prove `/v1` readiness or successful settlement.
2. Query the affected task status and balances before retrying; retries can create duplicate tasks or obscure settlement state.
3. For `VAI-1426`, compare client/Worker/Coordinator protocol versions and upgrade the incompatible component. For `VAI-5102`, stop and verify the fingerprint out of band; do not bypass the pin. For `VAI-5101`, preserve the governance version floor and inspect the signed file/effective time. For `VAI-1503`, check DNS, TLS, firewall, peer health and Coordinator logs.
4. For disputed results, preserve the report ID and relevant result digest, limit access to the report, and follow the manual appeal review policy. Do not promise automatic appeal adjudication.
5. If key compromise, unintended personal-data exposure, or unauthorized point issuance is suspected, stop public registration/task intake, preserve encrypted evidence, rotate/revoke credentials under the incident plan, notify affected operators, and publish a post-incident report.
6. Resume only after a test transaction confirms registration, task completion, settlement, and data-handling expectations. Record timeline, impact, corrective action, and whether a reset is required.

## 3. Testnet data cleanup and reset

Publish the reset date and retention period before collection. Export anything required for the operator's own records, then securely delete the testnet state and backups according to the announced retention policy.

### Participant cleanup

- Stop the Worker and client processes.
- For a client account, run `python -m ventilating_ai.client --state-dir ~/.vai/clients export-and-delete --owner <owner> --output <private-export.zip>` if a local archive is required; verify and protect the archive, then securely delete it when no longer needed. Without an archive, intentionally remove only that owner's local state directory after confirming its path.
- To retire a Worker identity, stop it, securely remove its per-identity data directory and any exported keys/backups after the retention period. The shared `.device` identity can affect other identities; remove it only after verifying no remaining Worker/client uses it.
- Remove local seed entries and testnet-only update/governance pins. Never transfer private keys to the next testnet cohort.

### Coordinator/operator cleanup

- Announce a final task cutoff; wait for tasks to reach terminal states and reconcile point balances/ledger events.
- Take an encrypted, access-restricted archive only if required for audit/incident retention. Stop Coordinator and maintenance workers before removing database, WAL/SHM files, ledger/federation keys, governance keys, local logs, TLS test certificates, and temporary exports.
- Delete backups and replica data according to the same retention date; deleting a local identity does not erase Coordinator records, peer copies, logs, snapshots, or backups.
- Verify deletion with a documented checklist and a second operator. Keep a minimal non-identifying closure record (test window, release, aggregate counts, cleanup date, exceptions), not raw user data.

## 4. Readiness evidence and exit

The testnet coordinator publishes a weekly report with cohort count, independent operators, version matrix, task/settlement success rate, downtime, incident count, cleanup status, and unresolved risks. Redact identities and avoid publishing precise location/network details without consent. A successful testnet is an input to the 1.0 checklist, not a substitute for independent cross-network testing, real TEE validation, or consensus proof.
