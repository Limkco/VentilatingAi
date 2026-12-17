# External security audit package (v0.9.1 preparation)

**Purpose:** provide an honest, reviewable starting point for an independent security assessment. This document set is not an external audit, penetration test, formal verification, or certification. No auditor has reviewed or signed off on this package as part of this change. Findings below are known design limitations and review questions, not claims of newly reproduced vulnerabilities.

## 1. System and trust boundaries

VentilatingAI is an experimental federated task system with Client, Worker, and Coordinator processes. Clients submit tasks to a selected Coordinator; Coordinators maintain local SQLite state and may exchange signed federation messages with explicitly pinned peers; Workers poll a home Coordinator, decrypt assigned worker-visible tasks, execute a model adapter, and submit signed results. Test points are internal accounting units, not transferable or redeemable assets.

Threat actors considered for the proposed review:

- a network attacker able to observe, alter, delay, replay, or drop traffic;
- a malicious or compromised Client, Worker, Coordinator operator, federation peer, or package/dependency publisher;
- colluding Workers or operators attempting to bias majority results or evade admission grouping;
- a user with access to local process memory, logs, database files, backups, host, or signing keys;
- an attacker attempting resource exhaustion, registration abuse, task abuse, or tampering with release artifacts.

Trust assumptions and explicit exclusions:

- Operators protect their hosts, signing keys, database files, TLS configuration, and backup access. The current software does not defend against a fully compromised host or malicious root/operator.
- Public HTTPS deployment is expected; an Ed25519 identity pin authenticates a peer but does not encrypt transport.
- Assigned `worker-visible` Workers receive plaintext for execution. The product does not offer production TEE execution, MPC, or homomorphic encryption.
- Coordinator replication/federation is not Byzantine consensus, globally atomic settlement, or a proof of globally consistent balances.
- Device fingerprints and network-group labels are admission heuristics, not proof of unique people or physical devices.
- Model correctness, user prompt safety, and availability of third-party model services are outside the system's guarantees.

## 2. Review scope and out-of-scope claims

### In scope

1. Authentication, signing, replay protection, peer pinning, registration, nonce/time checks, API parsing, and authorization.
2. Task lifecycle, encrypted envelopes, Worker execution boundary, result verification, majority acceptance, point escrow/settlement, and local database transactions.
3. Federation trust and message validation, replication, dispatch/credit flows, outbox behavior, and peer failure handling.
4. Attestation verification and mode admission, including fail-closed behavior and demo overrides.
5. Privacy/data flows, logs, telemetry allowlist/opt-in, export/delete semantics, and local secret handling.
6. Resource limits, abuse controls, install/update/package paths, dependency pins, SBOM, CI, and release artifact provenance.

### Explicitly not established by this package

No claim is made that the current implementation has passed external security review, live penetration testing, a production testnet, real hardware-backed TEE execution, consensus verification, an independent multi-network deployment, or long-duration resource certification. Audit conclusions must be tied to the exact commit, artifact hashes, configuration, and test evidence reviewed.

## 3. Critical code-path inventory

| Area | Primary paths | Review focus |
|---|---|---|
| CLI and config | `src/ventilating_ai/client.py`, `node.py`, `coordinator.py`, `cli.py`, `i18n.py` | Defaults, argument validation, secret exposure, error handling, debug/demo flags, telemetry preference. |
| API auth and protocol | `http_client.py`, `protocol.py`, `coordinator.py` | Request canonicalization/signatures, timestamp window, nonce replay cache, bootstrap exceptions, body limits, identity/owner authorization. |
| Crypto and keys | `crypto.py`, `federation.py`, `governance.py` | Key creation/storage, signature verification, peer fingerprint binding, nonce use, seed/governance rotation and rollback. |
| Task state and accounting | `coordinator.py`, `economy.py` | SQLite transactions, task transitions, worker claims, majority selection, escrow/refunds, idempotency, races and crash recovery. |
| Worker plaintext path | `node.py`, `model_adapter.py`, `privacy.py`, `chunk_merge.py` | Decryption timing, prompt/result lifetime, model subprocess/network calls, exception/log paths, mode enforcement, redaction assumptions. |
| Federation | `federation.py`, `coordinator.py`, `offline_queue.py` | Peer authorization, message validation, dispatch side effects, replay, duplicate credits, queue growth, partition recovery, origin reconciliation. |
| Attestation | `attestation.py`, `tee.py`, `coordinator.py`, `node.py` | Certificate/nonce/measurement checks, freshness, trust roots, revocation, demo gating, proof-to-execution binding. |
| Telemetry and privacy records | `telemetry.py`, `privacy_audit.py`, `privacy_export.py` | Opt-in persistence, HTTPS endpoint validation, payload allowlist, report failure behavior, local deletion vs remote retention. |
| Install/update/release | `pyproject.toml`, `requirements*.in`, `requirements*.lock`, `scripts/install_node.sh`, `scripts/install_node.ps1`, `scripts/package_node_update.py`, `scripts/release_checksums.py`, `.github/workflows/` | Dependency resolution, update signatures, hashes, reproducibility, provenance, release permissions and scanner coverage. |

This inventory is a navigation aid, not proof that every listed path has been independently inspected or that no other critical path exists.

## 4. Known limitations and open audit questions

These items are already documented in [`security-review.md`](security-review.md) and [`SECURITY.md`](../SECURITY.md); they are reproduced here so auditors can prioritize them. Severity and exploitability require assessment against a stated deployment and threat model.

| ID | Known issue / question | Evidence or location | Required disposition before 1.0 |
|---|---|---|---|
| K-01 | No enclave execution provider. Real `confidential` execution is refused; simulated/local demo is ordinary process execution and does not protect plaintext. | `tee.py`, `attestation.py`, `node.py`; security review's TEE section. | Out of software-only review scope unless a real provider is added. Never represent simulation as hardware confidentiality. |
| K-02 | Federation and replica behavior do not provide Byzantine quorum/finality or cross-Coordinator atomic settlement; remote dispatch may survive local rollback. | `coordinator.py`, `federation.py`, `offline_queue.py`; security review's ledger/federation sections. | State invariants and failure traces; design and verify durable idempotent dispatch/compensation and consensus claims separately. |
| K-03 | Peer/key compromise grants messages inside that peer trust domain; key rotation, recovery, and revocation lifecycle are incomplete. | `crypto.py`, `federation.py`, `governance.py`, `docs/security-review.md`. | Define rotation/revocation, compromise containment, backup and recovery drills. |
| K-04 | Data cleanup is logical/application-level; WAL, snapshots, filesystem, replicas, logs, and backups can retain information. | `privacy_export.py`, Coordinator persistence, testnet cleanup docs. | Document retention by operator and test deletion against each storage tier; no physical-erasure claim. |
| K-05 | Worker-visible tasks disclose plaintext to assigned Workers; redaction is heuristic and has documented fixture misses. | `node.py`, `privacy.py`, `docs/security-review.md`. | Keep warnings; test data-flow/log paths. Do not describe redaction as DLP or confidential execution. |
| K-06 | IP/device grouping, registration throttles, and reputation do not prove unique people/devices and can be evaded by multiple networks or copied software keys. | `coordinator.py`, `economy.py`, security review. | Treat as abuse cost only; test spoofing/collusion within documented limits. |
| K-07 | Current tests and local federation demos do not establish WAN/NAT behavior, independent trust, Byzantine correctness, or production availability. | `tests/`, `scripts/smoke_e2e.py`, `scripts/demo_federation.sh`. | External auditors should separate local regression evidence from independent deployment evidence. |
| K-08 | Build/release provenance and third-party audit artifacts have not been historically attached to v0.9.0. This PR adds a future pipeline; it does not retroactively attest earlier assets. | v0.9.0 release; new workflow in this branch. | Preserve release/tag history and apply the documented process to subsequent releases; do not imply retroactive reproducibility. |
| K-09 | Resource controls are sampled/best-effort and are not OS-enforced quotas; model services are outside the Worker process budget. | `idle_resources.py`, worker resource docs. | Measure on named hardware and report the scope; no guarantee for unmeasured platforms. |
| K-10 | A first dependency audit of the v0.9.0-era resolution (`cryptography==46.0.7`) reported several advisories. This branch raises the supported floor to `50.0.2`, locks that exact patched resolution, and CI re-runs `pip-audit`; the scan is time/database-dependent and must be rerun before release. | `pyproject.toml`, `requirements*.lock`, scan run during preparation. | Verify the current runtime lock has no untriaged advisories and record the scan date. Existing v0.9.0 artifacts are not silently changed by this branch. |

There is no verified external-finding register yet. When an audit begins, add each finding with auditor reference, affected commit/configuration, severity rationale, evidence, owner, remediation, retest evidence, and closure date. Do not populate it with speculative findings or relabel known design limitations as auditor findings.

## 5. Proposed audit engagement inputs and outputs

Before access is granted, agree the authorized targets, test environment, rate limits, test-data rules, contact/escalation path, disclosure policy, and rules for destructive/availability testing. Provide the auditor a pinned source commit, dependency locks, generated SBOM, build instructions, and sanitized test configuration. Never include private keys, real user/task data, production database copies, or credentials.

Expected report should include scope/exclusions, exact commit and artifact hashes, methodology/tools and versions, reproducibility notes, findings with evidence and severity rationale, retest status, and untested areas. Maintain an internal remediation tracker; publish a summary only after coordinated disclosure and review. A clean report means only that no in-scope issue was identified under the stated test conditions; it is not proof of absence of vulnerabilities.
