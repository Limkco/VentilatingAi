# v0.9.1 preparation checklist

**Status:** planning/preparation only. No v0.9.1 release is claimed by this document. The version should be cut only after scoped changes are reviewed, all checks are green, and the release record is complete. A patch number does not imply production readiness.

## Candidate scope

- Incorporate actionable v0.9 testnet operator feedback and fix reproducible regressions without widening protocol/security claims.
- Close any dependency vulnerability findings introduced or surfaced by the new pinned lock and scheduled `pip-audit`; document accepted risks with owner and expiry rather than suppressing them silently.
- Exercise the new CycloneDX generation, two-build comparison, and checksum verification on a clean release candidate before first use on a published patch.
- Finalize the external audit engagement scope, environment, access rules, disclosure path, and exact commit/artifact handoff. Do not report an external audit as completed until a third party has delivered a review and the findings have been triaged.
- Review the bilingual recruitment draft, privacy/retention terms, support/contact channel, and enrollment process. Keep the copy unpublished until maintainer approval and a test window are real.
- Fix only issues that can be validated in the patch window; defer changes requiring protocol design, real TEE, consensus, or independent deployment evidence to separate work with explicit acceptance tests.

## Release gates

- [ ] Document the change list and compatibility/migration impact.
- [ ] Runtime, build, and security lock files regenerate from their `.in` inputs; CI installs with hashes and reports no untriaged vulnerabilities.
- [ ] Python 3.10, 3.11, and 3.12 tests, compile checks, shell syntax, packaging smoke, and E2E local smoke pass.
- [ ] CycloneDX SBOM is valid JSON and lists the locked runtime dependency set; reviewers verify expected direct/transitive components.
- [ ] Two clean source builds from the exact candidate tag are byte-identical; checksum manifest is verified and contains all release artifacts.
- [ ] Release notes identify testnet-only status, known limitations, upgrade/data-handling notes, and artifact hashes without implying signed provenance.
- [ ] Any testnet evidence is labeled with dates, operator independence evidence, topology, data, limitations, and failures; local CI/simulation is not presented as external or production validation.
- [ ] No unresolved critical/high security findings are treated as closed without remediation and retest evidence. Lack of an external audit is stated plainly.
- [ ] Publish only after maintainers approve all gates; maintainers must explicitly decide whether to release or defer.

## Explicit non-goals for v0.9.1

Do not promise real TEE inference, Byzantine consensus, cross-Coordinator atomicity, physical deletion, a 10-node active network, 24-hour cross-platform resource guarantees, or completion of an external audit unless independent evidence exists for that specific claim. The v0.9.1 patch line is for validated fixes and audit/build preparation, not a shortcut to 1.0 acceptance.
