# VentilatingAI project status

**Status date:** 2026-12-17  
**Project stage:** experimental MVP / controlled-testnet preparation; not production-ready.

This page records shipped implementation and evidence separately from plans and claims that still require real-world validation. A green test suite, release number, or local simulation is not evidence for hardware confidentiality, Byzantine consensus, or independent WAN operation.

## Implemented

- Python client, Worker, and Coordinator flows for task submission, execution, signed results, audit sampling, point accounting, and local export/deletion.
- Coordinator federation/replication primitives, pinned peer identities, task replication, and explicit owner-triggered replica takeover. These are not a consensus or automatic global-settlement protocol.
- Identity and request signatures, replay protection, encrypted task envelopes, admission controls, protocol/version checks, and configurable TLS. For ordinary `worker-visible` work, the assigned Worker sees task plaintext while executing it.
- Attestation certificate/nonce/measurement validation and confidential-task admission checks. A production enclave execution provider and hardware-backed key-release path are absent; real confidential work fails closed. Explicit loopback simulations are not TEE evidence.
- CLI usability and operations work: English/Chinese prompts, plain output, low-resource profiles, opt-in-only crash telemetry, testnet runbooks, privacy/retention guidance, and an unpublished bilingual recruitment draft.
- Release/supply-chain preparation: hash-pinned runtime, build, and security-tool locks; dependency audit and SBOM CI; reproducible-sdist normalization and checksum utilities. The v0.9.1 tag workflow completed the two-build comparison, SBOM generation, checksum write/verification, and artifact upload.

## Releases and validation

GitHub Releases published: **v0.4.0, v0.5.0, v0.6.0, v0.7.0, v0.8.0, v0.9.0, and v0.9.1**. The latest release is [v0.9.1](https://github.com/Limkco/VentilatingAi/releases/tag/v0.9.1), published from merge commit `33dee47` after PR #10 (`8efb8fb`) and PR #11 were merged.

The repository test suite contains **101 tests**. CI passed on Python 3.10, 3.11, and 3.12; dependency-audit and SBOM jobs passed. The v0.9.1 tag workflow performed the same-tag two-build comparison, generated CycloneDX SBOM and `SHA256SUMS`, verified the manifest, and uploaded the wheel, source archive, SBOM, and manifest. Local dependency scans reported no known vulnerabilities in the three locked sets. These checks are not an external security audit, signed provenance, or proof of independent rebuild agreement.

The release workflow enforces that the Git tag matches the `pyproject.toml` package version. PR #10 initially merged with package metadata at 0.9.0; PR #11 updated both package metadata and runtime version to 0.9.1 before the tag was created. For future releases, merge the version update first, then publish the matching tag and verify the tag-triggered workflow and uploaded artifacts.

No external audit has been completed. No 10-independent-operator public testnet, production TEE workload, Byzantine consensus evidence, or independent cross-network validation has been completed. The bilingual recruitment text remains a draft and has not been published.

## Three hard gates before 1.0

All three gates below require evidence from real systems and independent review; unit tests, loopback demonstrations, self-reported identities, and simulated hardware are insufficient.

### 1. Real TEE execution

- Select and support a production-grade hardware TEE and runtime, with real inference executed inside its measured boundary; document supported CPU/firmware/runtime versions and the threat model.
- Integrate the vendor's quote format and trust roots, freshness, revocation, measurement policy, controlled upgrades, and a secure key-release path bound to the attested workload. Prove plaintext is not exposed to the host-side adapter, logs, or untrusted processes.
- Run independent adversarial tests for forged, stale, replayed, downgraded, and mis-bound quotes and for measurement changes; retain hardware, firmware, quote, and test records tied to exact release hashes.
- Obtain access to suitable physical test hardware, vendor attestation material/services as applicable, a maintained enclave inference image, and reviewers capable of validating the boundary. Software-only simulation cannot close this gate.

### 2. Consensus and settlement integrity

- Specify the coordinator membership and identity model, quorum and fault assumptions, leader/partition behavior, finality, replay protection, recovery/reorganization rules, and point issuance/settlement semantics.
- Implement a protocol that actually enforces those rules across independently administered coordinators. Replication, signed ledgers, majority task-result checks, and manual takeover are not Byzantine consensus.
- State safety and liveness properties and run adversarial simulations plus failure-injection tests for partitions, equivocation, crashes, duplicate messages/settlement, and recovery. Demonstrate that no single coordinator can fabricate cross-coordinator credit or rewrite finalized settlement.
- Have the protocol and evidence reviewed by distributed-systems/security specialists; retain repeatable test vectors, traces, and recovery procedures.

### 3. Independent cross-network operation

- Recruit genuinely independent operators and clients across distinct administrative domains, regions, hosts, ISPs/network paths, and NAT/firewall configurations. A recommended controlled-testnet cohort starts with 10 independent Worker operators and at least 3 independently operated client task/settlement paths; identities on one host do not count as independent operators.
- Operate reachable seed Coordinators with real DNS, publicly trusted TLS (or explicitly documented private-CA provisioning), persistent storage, protected keys/backups, primary/backup on-call, and independently distributed/pinned fingerprints.
- Exercise task completion and settlement, peer loss/rejoin, NAT and TLS behavior, clock skew, retries, partitions, recovery, rate limits, and anti-collusion controls. Publish topology, versions, consented/appropriately minimized metrics, failures, and results against predeclared SLOs.
- Use test data only, publish participant terms/privacy/retention/reset dates, and complete incident and restore drills. Loopback demos and local integration tests do not satisfy this gate.

## What the project must provide before starting a controlled testnet

1. **Named accountable owners:** testnet lead, primary and backup Coordinator on-call, incident/escalation route, participant support channel, test window, and stop/reset authority.
2. **A deployable approved release:** versioned wheel/source artifact, SHA-256 manifest, supported OS/Python matrix, installation and upgrade instructions, pinned seed configuration, known limitations, and a way to verify fingerprints out of band. Do not invite volunteers while the release artifacts or version are inconsistent.
3. **Seed service and operations:** at least one stable Coordinator endpoint (prefer seeds run by different people/organizations), DNS and TLS certificate lifecycle, persistent disk, firewall/abuse controls, encrypted key and database backups, monitoring, restore rehearsal, maintenance notice, and documented shutdown/cleanup.
4. **Participant policy:** testnet terms, synthetic-data-only rule, explicit statement that points have no cash value and the system is experimental, privacy/data-flow and retention notice, consent for any roster/diagnostics, abuse contact, eligibility, and dated reset/deletion plan covering replicas and backups.
5. **A real participant cohort and test plan:** recruited independent operators, supported hardware/network expectations, three client paths, staged onboarding, task and settlement scenarios, success criteria/SLOs, failure reporting, and incident exercises. The draft recruitment copy must be reviewed and approved before external publication.
6. **A release decision:** project owners must explicitly approve the start date, operational costs/hosting ownership, support capacity, and rollback/stop conditions. Do not imply the network is already live until registrations and test transactions have actually been verified.

## Next steps and non-goals

- Keep feature work paused until project owners provide real testnet conditions: seed Coordinator service(s), the first independent operator cohort, and supported TEE hardware for TEE experiments.
- Do not open the controlled testnet until the operator, privacy, support, incident, and cleanup prerequisites in this README and the testnet runbook are met.
- Approve external security review scope and provide auditors the exact commit, artifacts, hashes, configuration, and known-limitations register. The review remains pending until an independent report exists.
- Treat real TEE, consensus, and cross-network validation as separate engineering and evidence programs, not promises implied by v0.9.1.
- Preserve the existing boundaries: appeals are human-review intake only; local deletion does not erase coordinator/replica/log/backup copies; telemetry is off unless an operator explicitly enables it; no production confidentiality or service-level guarantee is claimed.
