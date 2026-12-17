#!/usr/bin/env python3
"""Run the reproducible 100-node point-conservation simulation."""
import argparse
import json

from ventilating_ai.economy import run_simulation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nodes",type=int,default=100)
    parser.add_argument("--tasks",type=int,default=500)
    parser.add_argument("--seed",type=int,default=20261216)
    parser.add_argument("--initial-points",type=int,default=100)
    args=parser.parse_args()
    result=run_simulation(args.nodes,args.tasks,args.seed,args.initial_points)
    print(json.dumps(result,indent=2,sort_keys=True))
    if result["point_inflation"]!=0:
        raise SystemExit("FAILED: point supply changed")
    if result["duplicate_reward_attempts_blocked"]==0:
        raise SystemExit("FAILED: replay attempts were not exercised")


if __name__=="__main__":
    main()
