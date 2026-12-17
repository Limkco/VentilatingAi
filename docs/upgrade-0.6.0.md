# Upgrade guide: 0.5.0 to 0.6.0 (release preparation)

> This is a proposed 0.6.0 release. It is not published until this pull request is reviewed, merged, packaged, and tagged.

## Before upgrading

- Back up each Coordinator SQLite database plus its key directory; back up client and Worker identity folders.
- Keep existing identity IDs, coordinator pins, and signing keys unchanged.
- Save a copy of the current Worker installation and pin the update publisher key out of band before enabling auto-update.
- Stop older processes before using a database with the new Coordinator version.

## Upgrade and migrations

Install the 0.6.0 package and restart. Startup performs additive migrations for model profile/tier fields, task minimum quality and assignment snapshots, and sampled quality audit records. Existing points, tasks, identity keys, and historical reputation are not recalculated. Existing Workers receive the default `basic` tier until they publish a profile.

A Worker can declare its model profile on startup, for example:

```sh
python -m ventilating_ai.node --worker-id node-a --seeds-file seeds.txt \
  --ollama-model llama3.1:8b --model-name llama3.1:8b \
  --model-quantization Q4_K_M --model-quality-tier standard
```

Clients can request `--min-model-quality basic|standard|high`. Higher-tier tasks are rejected if no eligible Worker is advertised. Model name, quantization and tier are **self-reported**. The Coordinator samples result metadata (20% default); a mismatch with the assigned declaration downgrades the Worker to `basic` at its home Coordinator until an operator clears the persistent downgrade flag after review. This is a consistency check, not a proof of model weights or quantization. A malicious Worker can still misreport both profile and runtime result without hardware-backed attestation.

## Signed task-template plugins

Plugins are declarative prompt templates only; they cannot install or execute code. Obtain a publisher public key through a separately trusted channel, then install the publisher-signed JSON manifest:

```sh
python -m ventilating_ai.client plugin install template-manifest.json --trusted-key publisher-ed25519.pub
python -m ventilating_ai.client plugin list
python -m ventilating_ai.client ask --template acme-translate/formal --text "Hello" --privacy-mode worker-visible
python -m ventilating_ai.client plugin remove acme-translate
```

The signed manifest contains `plugin_id`, `version`, `templates` (`name` and `template`), and `signature`. The signature is Ed25519 over the canonical JSON encoding of the manifest fields excluding `signature`. Only `{{text}}` and `{{target_language}}` substitutions are supported. The CLI stores the manifest and pinned key locally and re-verifies it when listing/rendering.

## Automatic Worker updates

Auto-update is opt-in. Supply an HTTPS manifest URL and a locally pinned Ed25519 public key:

```sh
python -m ventilating_ai.node --worker-id node-a --seeds-file seeds.txt \
  --auto-update-manifest https://updates.example/vai/stable.json \
  --update-public-key /etc/vai/update-publisher.pub
```

The manifest fields are `version`, `artifact_url`, and `sha256`, plus `signature`. The signature covers canonical JSON of those three fields. Publishers can build the ZIP and manifest with `PYTHONPATH=src python scripts/package_node_update.py --version 0.6.1 --artifact-url https://updates.example/vai/ventilatingai-node-0.6.1.zip --signing-key /secure/offline/update-ed25519.pem`. The private key must remain offline and uncommitted; publish the artifact at exactly the signed URL. The artifact is a ZIP package rooted only at `ventilating_ai/`; the Worker checks HTTPS, signature, hash, archive paths and size, then performs an import/version smoke test before atomically switching the active release. After a new version starts and registers successfully, it marks the update healthy. If a restarted managed update fails before that health point, the next startup restores the saved previous version. This updater does not verify a publisher key that the operator has not pinned, and import smoke testing is not comprehensive functional validation. Keep the previous version and normal system backups until a canary has run.

## Local privacy audit history

Every accepted task chunk writes a client-local record to `<state-dir>/<owner>/privacy-audit.jsonl`. It contains task ID, assigned Worker IDs, advertised model/quantization/tier, requested privacy mode, minimum model tier, and whether client redaction was active. It intentionally excludes prompt, redaction mapping, result, and keys. Review or remove it with:

```sh
python -m ventilating_ai.client audit list --owner alice
python -m ventilating_ai.client audit delete --owner alice
```

Protect the client state directory as you would other local metadata. Deleting this file is local-only and does not delete Coordinator tasks or ledger entries.

## Rollback

Stop upgraded processes, restore the matching 0.5.0 database/key backups, and restore prior client/Worker packages and state together. Never downgrade a 0.5.0 Coordinator binary onto a database after 0.6.0 migrations without restoring the pre-upgrade database. If an automatic update is pending and its startup health check fails, the managed Worker restores the recorded prior release on restart; preserve the `updates/releases` directory until the new version is confirmed.
