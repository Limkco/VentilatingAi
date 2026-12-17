# Point flow and 100-node simulation (0.4.x)

Points are internal, non-transferable accounting units. They are not cash, tokens, a promise of redemption, or a global ledger. The current Coordinator is the source of truth for its own database. The development faucet is a test-only mint and is **off by default**; a public production service must not enable it.

## Current parameters

| Parameter | Current default | Effect |
|---|---:|---|
| Independent executions per audited task | 3 | One primary plus two independent auditors; unique device and IP groups are required |
| Escrow per assigned Worker | 1 point | A fully assigned three-Worker task locks 3 points before dispatch |
| Reward per majority-confirming Worker | 1 point | Credit is accepted only after a completed assignment; `(task_id, worker_id)` uniqueness blocks duplicate credit |
| 2-of-3 result agreement | 2 rewards; 1-point unused escrow refunded | Client's net point cost is 2; two Workers receive 1 each |
| 3-of-3 agreement | 3 rewards; no unused escrow | Client's net point cost is 3; three Workers receive 1 each |
| No majority / task deadline expires | 0 rewards; remaining escrow refunded | No point issuance from failed work |
| Reputation on accepted majority | +0.02 for each winner | Reputation is a separate scheduling signal, not a redeemable asset |
| Reputation on dissent/no majority | -0.15 for the affected Worker(s) | Lower reputation restricts the hourly/concurrent admission quota |

Every successful settlement redistributes no more than the task's escrow: `worker rewards + client refund <= escrow`. A failed task returns escrow. The coordinator has no normal production endpoint that mints points; `grant-demo` is unavailable unless the operator explicitly enables the development faucet. These are accounting rules, not global consensus or financial controls.

## Reproduce the 100-node supply test

From a checkout with dependencies installed:

```sh
PYTHONPATH=src python scripts/simulate_points_economy.py
```

Optional flags: `--nodes`, `--tasks`, `--seed`, and `--initial-points`. The default run starts 100 simulated node accounts with 100 points each, routes 500 tasks through three distinct network groups, deterministically mixes unanimous, 2-of-3 and no-majority outcomes, and attempts to replay every successful reward.

With the default seed, the output is: 100 nodes; 500 accepted tasks (225 unanimous, 200 two-of-three, 75 no-majority); supply 10,000 before and after; 0 inflation; 1,075 duplicate reward attempts blocked; controlled self-task group point delta 0. The unit test `tests/test_economy.py` verifies these invariants. The simulation is a deterministic model of settlement parameters; it is not a live 100-node stress test, Sybil-resistance proof or adversarial benchmark.

## What “point farming” does and does not mean

In the simulation, a self-controlled client/Worker group earns **zero net new points** by asking for work and receiving the associated rewards; it merely moves points among its accounts. Replaying the same worker credit is blocked. A no-majority task earns no rewards and refunds escrow, so it cannot be used to mint points. Real execution also consumes compute, energy and bandwidth, but the simulator does not estimate those external costs.

Important limitation: a self-dealing group can still improve its Workers' reputation when it submits matching results. Reputation is non-transferable and yields capacity/quota rather than points, but that can still be an incentive. Device/IP grouping and per-device binding raise the cost but cannot prove independent operators, stop multiple IPs/devices, or prevent colluding model outputs. Therefore this simulation supports **point-supply conservation and replay resistance**, not a claim that every form of reputation farming or economic collusion is unprofitable. The MVP has no deposits, slashing, identity stake, or external price oracle. Operators should not assign cash value to balances or reputation.
