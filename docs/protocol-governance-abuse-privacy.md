# Protocol, network governance, abuse reports, and local data rights

## Protocol negotiation

All `/v1/*` requests carry `X-VAI-Protocol`. The current API protocol is `1`; a missing or unsupported value receives HTTP `426` with a machine-readable code, required version, and supported versions. Upgrade the CLI, Worker, or Coordinator rather than retrying an incompatible request. `GET /v1/protocol` reports the Coordinator's protocol and software versions. This is an API compatibility check, not a signed software-update mechanism.

## Signed network parameters

Network parameter documents are complete JSON objects with `format_version`, monotonically increasing `version`, Unix `effective_at`, `parameters`, and an Ed25519 `signature`. The signature covers the canonical JSON representation of the first four fields. The signing private key should remain offline; distribute its public key to operators through an independent trusted channel.

Create the parameter JSON with the complete key set from `ventilating_ai.governance.DEFAULT_PARAMETERS`, then sign it:

```sh
python scripts/sign_network_parameters.py \
  --version 1 --effective-at 1798761600 \
  --parameters parameters.json --signing-key governance-private.pem \
  --output signed-parameters.json
python -m ventilating_ai.coordinator \
  --governance-config signed-parameters.json \
  --governance-public-key governance-public.pem
```

Both Coordinator flags are required together. Invalid signatures, parameter values, file formats, or effective timestamps are rejected. Before the effective time, the Coordinator uses its local command-line defaults; after that time it activates the signed parameters. Clients and Workers that encounter signed parameters must be configured with `--governance-public-key`; they persist a version floor in their local state and reject invalid signatures, rollback, removal, or premature activation. This check is currently performed at registration/startup, not continuously during every task. The Coordinator supplies the price and limits used when each task is created; task settlement records that task's price. This MVP does not implement a multisignature authority, on-chain governance, or a distributed vote for parameter changes.

## Abuse reports and Worker appeals

After a completed task, a client can file one report per Worker/result:

```sh
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
  report TASK_ID --worker-id worker-a --reason incorrect_result \
  --details "The result did not match the requested format"
```

Allowed reasons are `incorrect_result`, `unsafe_output`, `policy_violation`, and `other`; details are limited to 1000 characters. The Coordinator checks task ownership and assignment, binds the report to the recorded result digest, records an audit-ledger event, and applies an immediate `-0.1` reputation adjustment. A Worker can submit a signed appeal using its existing local identity:

```sh
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 \
  --worker-id worker-a --data-dir .vai/nodes \
  --appeal-report-id REPORT_ID --appeal-statement "Evidence and explanation"
```

Appeals are stored as `pending_review`; this release provides intake and durable records, not an automated or web-based adjudication console. An authorized Coordinator operator must review the report and appeal before taking any remedy beyond the initial reputation adjustment. Do not put secrets or unnecessary personal data in report details or appeal statements. Federation-wide appeal resolution is not implemented.

## Export and delete local user data

The command below writes a ZIP archive containing the selected owner's local state (identity keys, local audit history, and other files under that owner directory), then deletes that directory only after the archive is written successfully:

```sh
python -m ventilating_ai.client --state-dir .vai/clients \
  export-and-delete --owner alice --output ./alice-export.zip
```

If `--output` is omitted, the archive is written as `vai-export-<owner>.zip` in the current directory. Keep the archive private: it contains private identity keys. The shared device identity under `.device`, global plugin registry, and coordinator-side records are not removed. This command does not send a remote deletion request and cannot erase backups or data already copied to other systems. Preserve the archive securely or delete it after verifying its contents.

## Release preparation status

These features are local implementation and test scope for the upcoming v0.7.0 line. They are not evidence of a production deployment, third-party audit, or live federation rollout. Release publication and deployment remain separate operator decisions.
