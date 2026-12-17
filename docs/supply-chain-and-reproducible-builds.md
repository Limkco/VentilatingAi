# Dependency supply chain, SBOM, and reproducible release artifacts

This process is being prepared for v0.9.1 and later releases. It is not evidence that the already published v0.9.0 release was built reproducibly or had attached SBOM/checksum assets. A lock file pins package versions and allowed artifact hashes; it does not prove that a package publisher or build host is trustworthy.

## Dependency inputs and lock files

- `requirements.in` lists runtime dependencies, including the cross-Python compatibility pins `pycparser<3.12` (3.12 requires Python 3.11+) and `typing-extensions`. `requirements.lock` pins the complete resolved runtime dependency set and accepted SHA-256 hashes.
- `requirements-build.in` / `requirements-build.lock` pin build frontend/backend tooling.
- `requirements-security.in` / `requirements-security.lock` pin the vulnerability scanner and CycloneDX SBOM generator, separate from runtime dependencies.
- `requirements.txt` is the compatibility installation entry point and includes the runtime lock.
- `pyproject.toml` remains the package metadata/source of truth for supported dependency ranges. Where installing from a source checkout reproducibly, install both build and runtime locks with hashes, then install the project using `--no-build-isolation --no-deps` so the build backend is not resolved outside the lock.

To update a dependency, edit the appropriate `.in` file and regenerate the matching lock with a reviewed, pinned `pip-tools==7.5.2` version. Review the complete transitive diff and hashes, run tests and `pip-audit`, inspect upstream advisories/release notes, and commit both files together. Do not hand-edit generated lock files. Keep a documented exception if a platform needs a separate lock; the current lock is intended for Python 3.10–3.12 on supported platforms and must be exercised in CI.

## Vulnerability scanning and SBOM

`.github/workflows/supply-chain.yml` runs dependency auditing on pushes, pull requests, weekly schedule, and published releases. `pip-audit` checks the runtime, build, and security-tool locks; a finding fails CI and must be triaged before release. A scanner result is time- and database-dependent: record the scan date/tool version and disposition for accepted risk. A clean scan is not a security audit and does not scan the operating system, model service, or arbitrary runtime-loaded plugins. During preparation, the initial runtime resolution (`cryptography==46.0.7`) and initial build-tool resolution (`setuptools==80.9.0`) produced known advisory results; this branch updates them to `cryptography==50.0.2` and `setuptools==84.2.1` respectively, and both resolutions are rechecked before merge. Preserve this history rather than describing the initial scan as clean.

The same workflow creates a dedicated environment from `requirements-build.lock` and `requirements.lock`, installs the project without dependency re-resolution, then uses CycloneDX to capture the project root, resolved build/runtime environment, and dependency graph. It is attached as a CI artifact for review. Release jobs generate the same SBOM alongside release artifacts. It does not include OS packages, optional model runtimes or prove the contents of an artifact unless the artifact-to-SBOM mapping is independently verified. Security scanner/generator packages are separately pinned and scanned in `requirements-security.lock`, not included in the target SBOM.

Example local generation using the pinned security tools:

```sh
python -m pip install --require-hashes -r requirements-security.lock
python -m venv /tmp/vai-sbom-venv
/tmp/vai-sbom-venv/bin/python -m pip install --require-hashes -r requirements-build.lock -r requirements.lock
/tmp/vai-sbom-venv/bin/python -m pip install --no-build-isolation --no-deps .
cyclonedx-py environment /tmp/vai-sbom-venv/bin/python --pyproject pyproject.toml \
  --output-reproducible --output-file dist/ventilatingai-build-runtime.cdx.json --output-format JSON
pip-audit --requirement requirements.lock --progress-spinner off
```

## Reproducible build and checksum release procedure

For a tagged source revision, use the pinned Python version and build-tool lock, set a stable source epoch and timezone, and build twice from a clean checkout. The release workflow performs two builds and compares their output directories byte-for-byte before publishing artifacts. A mismatch fails the job; do not publish as reproducible until investigated. Independent builders on separate hosts are a stronger follow-up and remain desirable.

A maintainer can follow the same steps locally (replace `<tag>` with the exact tag and use a clean checkout):

```sh
git checkout --detach <tag>
python3.12 -m venv .release-venv
. .release-venv/bin/activate
python -m pip install --require-hashes -r requirements-build.lock
export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct HEAD)"
export PYTHONHASHSEED=0
export TZ=UTC
python -m build --no-isolation --sdist --wheel --outdir /tmp/build-a
PYTHONPATH=src python -m ventilating_ai.reproducible_sdist /tmp/build-a/*.tar.gz --source-date-epoch "$SOURCE_DATE_EPOCH"
python -m build --no-isolation --sdist --wheel --outdir /tmp/build-b
PYTHONPATH=src python -m ventilating_ai.reproducible_sdist /tmp/build-b/*.tar.gz --source-date-epoch "$SOURCE_DATE_EPOCH"
diff -ru /tmp/build-a /tmp/build-b
```

For publication, the GitHub Actions release job builds twice from the published tag, creates the CycloneDX SBOM, and computes a sorted `SHA256SUMS` manifest covering wheels, source archives, and the SBOM. The release artifacts are uploaded only after build comparison and local checksum verification pass. Users should download the release files and manifest from the same release page, then run `sha256sum -c SHA256SUMS` (or the equivalent SHA-256 verifier for their platform) before installation. A checksum fetched from the same compromised channel as the artifact only detects accidental corruption; it is not a signature or independent authenticity proof.

The workflow does not yet create signed provenance/attestations, sign the checksum manifest, or guarantee independent rebuild agreement. Treat those as follow-up security work. The published v0.9.0 release predates this process and did not receive retroactive SBOM/checksum/reproducibility claims through this change.

## Release operator checklist

- [ ] Verify the release tag exactly matches the project version, points to the reviewed commit, and all CI/audit jobs pass.
- [ ] Review lock changes, advisory results, SBOM component list, and build environment/tool versions.
- [ ] Confirm two clean builds are byte-identical; retain both logs and the source commit ID.
- [ ] Verify `SHA256SUMS` locally and ensure its list covers all intended release files and no unexpected files.
- [ ] Publish wheel, sdist, SBOM, and checksum manifest together. Do not state the manifest is cryptographically signed.
- [ ] Record the artifact hashes, scanner database date, unresolved findings, supported Python/platform matrix, and any reproducibility exception.
- [ ] If build comparison, scanner, or artifact verification fails, stop release publication and investigate; do not bypass the failing gate without an approved, documented exception.
