#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo "Docker is required." >&2; exit 2; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 2; }
python3 scripts/prepare_federation.py
# This launcher is explicitly the local tutorial/demo environment; production keeps the faucet off.
export VAI_ALLOW_DEV_FAUCET="${VAI_ALLOW_DEV_FAUCET:-1}"
docker compose up --build -d
printf 'Federated demo is up. Host seeds: deploy/runtime/host-seeds.txt\n'
