"""Deterministic point-transfer simulation for the current MVP settlement rules."""
from __future__ import annotations

import random


def run_simulation(node_count=100, task_count=500, seed=20261216, initial_points_per_node=100):
    if node_count < 3 or task_count < 0 or initial_points_per_node < 0:
        raise ValueError("simulation requires at least three nodes and non-negative counts")
    rng=random.Random(seed)
    nodes=[{"id":f"node-{i:03d}","balance":initial_points_per_node,"reputation":0.0,
            "device_group":f"device-{i:03d}","network_group":f"ip-group-{i//10:02d}"}
           for i in range(node_count)]
    initial_supply=sum(node["balance"] for node in nodes)
    credits=set()
    results={"unanimous":0,"two_of_three":0,"no_majority":0}
    duplicate_reward_attempts=0
    accepted_tasks=0
    for task_index in range(task_count):
        owner=nodes[task_index % node_count]
        candidates=list(nodes)
        rng.shuffle(candidates)
        selected=[]; devices=set(); networks=set()
        for worker in candidates:
            if worker["device_group"] in devices or worker["network_group"] in networks:
                continue
            selected.append(worker); devices.add(worker["device_group"]); networks.add(worker["network_group"])
            if len(selected)==3: break
        if len(selected)!=3 or owner["balance"]<3:
            continue
        task_id=f"task-{task_index:06d}"
        owner["balance"]-=3  # one point escrow for each independent execution
        accepted_tasks+=1
        outcome=task_index%20
        if outcome<3:
            results["no_majority"]+=1
            owner["balance"]+=3  # no award; entire escrow is refunded
            for worker in selected:
                worker["reputation"]=max(0.0,worker["reputation"]-0.15)
            winners=[]
        elif outcome<11:
            results["two_of_three"]+=1
            winners=selected[:2]
        else:
            results["unanimous"]+=1
            winners=selected
        if winners:
            refund=3-len(winners)
            owner["balance"]+=refund
            for worker in winners:
                reward_key=(task_id,worker["id"])
                if reward_key not in credits:
                    credits.add(reward_key)
                    worker["balance"]+=1
                    worker["reputation"]=min(5.0,worker["reputation"]+0.02)
            for worker in selected:
                if worker not in winners:
                    worker["reputation"]=max(0.0,worker["reputation"]-0.15)
            # Model a replayed reward request. The task/worker idempotency key must block it.
            for worker in winners:
                if (task_id,worker["id"]) in credits:
                    duplicate_reward_attempts+=1
                else:
                    credits.add((task_id,worker["id"]))
                    worker["balance"]+=1
    # A controlled self-task moves points between the same operator's accounts but cannot mint.
    self_group=[nodes[0],nodes[node_count//3],nodes[(2*node_count)//3]]
    self_group_balance_before=sum(node["balance"] for node in self_group)
    self_group[0]["balance"]-=3
    for node in self_group:
        node["balance"]+=1
        node["reputation"]=min(5.0,node["reputation"]+0.02)
    self_dealing_delta=sum(node["balance"] for node in self_group)-self_group_balance_before
    final_supply=sum(node["balance"] for node in nodes)
    return {
        "nodes":node_count,"tasks_requested":task_count,"tasks_accepted":accepted_tasks,
        "outcomes":results,"initial_supply":initial_supply,"final_supply":final_supply,
        "point_inflation":final_supply-initial_supply,
        "duplicate_reward_attempts_blocked":duplicate_reward_attempts,
        "self_dealing_group_point_delta":self_dealing_delta,
        "self_dealing_reputation_gain":round(0.02*3,4),
        "modeled_point_rules":{"replicas":3,"escrow_per_replica":1,"reward_per_winner":1,
                                "refund_unused_escrow":True,"development_faucet":False},
    }
