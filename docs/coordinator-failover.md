# Coordinator replica failover exercise

## Exercise

The integration test `test_replica_takeover_resumes_execution_but_keeps_settlement_pending` in `tests/test_federation.py` runs two pinned Coordinators on loopback. It registers a client and a remote Worker, submits a task to the primary, verifies the replica refuses takeover while the primary health endpoint responds, stops the primary process, explicitly requests takeover as the task owner, lets the Worker claim and complete the replicated work, and checks the recovered status and accounting boundaries.

Manual trigger from the client after checking that the origin is actually unavailable:

```sh
vai --coordinator https://replica.example --seeds-file seeds.txt takeover TASK_ID --owner OWNER_ID
vai --coordinator https://replica.example --seeds-file seeds.txt status TASK_ID --owner OWNER_ID
```

The replica must already have a current, signed task replica and encrypted envelopes, and the replica must know the Worker's public signing key. Every assigned Worker must be homed at the recovery Coordinator; mixed-home assignments are refused because Workers polling other coordinators are not remotely redirected and partial audit recovery cannot establish the original majority. The owner must be registered at that replica with the same identity keys. The configured origin URL is pinned. The health probe is only a reachability guard; it is not a lease, consensus protocol, quorum election, or proof that the origin is permanently dead.

## Guarantees and boundaries

- Takeover is opt-in and requires an owner-signed request. A responding origin causes refusal.
- Workers with unexpired leases are not immediately reissued. Expired/in-progress assignment state can be requeued; already submitted results are retained. This is at-least-once execution after lease expiry, not exactly-once execution.
- The replica verifies result signatures and can expose the recovered encrypted result to the owner. Audited tasks require a majority of submitted matching result digests before the replica marks them complete.
- **The replica does not own the origin's point ledger.** It does not transfer, spend, mint, refund escrow, or adjust worker reputation during recovery. Status marks `settlement_pending`; the owner's ACK retains the recovery receipt. Operators must reconcile the origin ledger and recovery receipt manually before clearing or deleting either record.
- There is no automatic fencing or cross-coordinator consensus. A network partition can make the origin unreachable from the replica while still reachable by Workers or clients, leading to duplicate execution or conflicting task state. Do not advertise this as production high availability or automatic failover.
- Replication is asynchronous and may lag or miss the last task/result update. A stale or absent replica cannot recover work it never received. Replica snapshots contain task metadata and worker-encrypted envelopes; protect coordinator databases, transport, backups, and access accordingly.
- The test simulates a primary process stopping on one host, then resumes via loopback. It does not test real hosts, partitions, TLS termination, power loss, storage corruption, or operator reconciliation.
