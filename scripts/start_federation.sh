#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo "Docker is required." >&2; exit 2; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 2; }
python3 scripts/prepare_federation.py
# DANGER: this tutorial/demo launcher enables synthetic point minting by default.
# Never expose it as production. Production Coordinator/Compose defaults remain OFF (0).
printf '\n!!! LOCAL DEMO ONLY: DEVELOPMENT FAUCET MAY MINT FREE POINTS !!!\n'
printf 'The tutorial launcher defaults VAI_ALLOW_DEV_FAUCET=1. Production must explicitly keep it 0.\n\n'
export VAI_ALLOW_DEV_FAUCET="${VAI_ALLOW_DEV_FAUCET:-1}"
docker compose up --build -d
printf 'Federated demo is up. Host seeds: deploy/runtime/host-seeds.txt\n'
