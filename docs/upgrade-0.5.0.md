# Upgrade guide: 0.4.0 to 0.5.0 (release preparation)

> This guide describes the proposed 0.5.0 changes in this pull request. The release is not published until the PR is reviewed, merged, packaged, and tagged.

## Before upgrading

1. Back up each Coordinator SQLite database and its complete key directory. Preserve client and Worker state directories too; those contain identity keys.
2. Record the configured coordinator IDs, URLs, and pinned fingerprints. Keep the same coordinator IDs and signing keys across restart.
3. Stop the old process before starting the new version against the same database. Do not run mixed versions against one SQLite file during migration.
4. For failover, configure and pin both Coordinators and verify that replica synchronization is healthy before relying on a recovery exercise.

## Upgrade

Install the new package using the deployment's normal pinned environment or update the checkout, then restart Coordinator and clients. Startup applies additive SQLite migrations for anti-collusion group columns, per-assignment reputation eligibility, replica declarations, and takeover state. Existing task, point, account, and identity records are retained; no ledger balance is rewritten by the migration. Keep a verified backup until health and task-status checks pass.

Re-run the existing health, worker registration, task submission, completion, and balance checks. To test recovery, use a non-production task and follow [Coordinator replica failover](coordinator-failover.md). Failover is manual and settlement remains at the origin.

## Behavior changes

- Reputation increases only for eligible workers on a majority-verified audited result. A client/Worker sharing the observed device or network group is not eligible; one-worker unaudited execution does not increase reputation. Reputation changes are not retroactively recalculated for historical tasks.
- The client can queue a prompt encrypted in its local per-owner outbox when no seed can be reached during an `ask`. It retries old items on the next `ask` when a seed responds. Outbox data is tied to its local `outbox.key`; preserve both `outbox.key` and `outbox.jsonl`, and do not copy them separately. An item can be removed only after its ask completes successfully. Before first submission, the outbox marks an item as attempting; if the process fails after that point, the item is retained as uncertain and is not automatically replayed. Check Coordinator task status before deciding whether a manual retry is appropriate. This favors avoiding duplicate paid tasks over guaranteed delivery.
- `vai ... takeover TASK_ID` is an explicit recovery operation. It does not settle points or reputation. See the failover document for consistency and split-brain limitations.

## Rollback

Stop the new processes and restore the matching pre-upgrade database and key backups as a set. Do not point a 0.4.0 binary at a database after a takeover has written 0.5.0 replica/takeover state; use the pre-upgrade snapshot. Restore the previous client state backup if reverting client code. Do not delete either origin or replica recovery records until point settlement and task ownership have been reconciled.
