#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
command -v docker >/dev/null || { echo "Docker is required for this cross-container demo." >&2; exit 2; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 2; }
SEEDS="deploy/runtime/host-seeds.txt"
BASE_A="http://127.0.0.1:8787"
BASE_B="http://127.0.0.1:8788"
mkdir -p .vai
OWNER="federated-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:10])')"

echo "Preparing pinned federation identities and starting the two coordinator/node containers..."
python3 scripts/prepare_federation.py
printf '\n!!! LOCAL DEMO ONLY: this script enables a faucet that can mint free points. !!!\n'
printf 'Do not use this demo configuration for production; production defaults are disabled.\n\n'
export VAI_ALLOW_DEV_FAUCET=1
docker compose up --build -d
for _ in $(seq 1 120); do
  if python3 - "$BASE_A" "$BASE_B" <<'PY' >/dev/null 2>&1
import sys
from urllib.request import urlopen
for url in sys.argv[1:]: urlopen(url+"/health",timeout=1).read()
PY
  then break; fi
  sleep 0.5
done
python3 - "$BASE_A" "$BASE_B" <<'PY'
import sys
from urllib.request import urlopen
for url in sys.argv[1:]: urlopen(url+"/health",timeout=2).read()
PY
# The client identity is registered on both seeds; wait for peer gossip to expose both homes.
for _ in $(seq 1 80); do
  workers=$(python3 -m ventilating_ai.client --coordinator "$BASE_A" --seeds-file "$SEEDS" workers 2>/dev/null || true)
  count=$(printf '%s' "$workers" | python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("workers",[])))' 2>/dev/null || echo 0)
  if [[ "$count" -ge 3 ]]; then break; fi
  sleep 0.5
done
printf '%s\n' "$workers"
if [[ "${count:-0}" -lt 3 ]]; then
  echo "Federated worker discovery did not converge. Inspect: docker compose logs coordinator-a coordinator-b node-a node-b" >&2
  exit 1
fi
python3 -m ventilating_ai.client --coordinator "$BASE_A" --seeds-file "$SEEDS" grant-demo --owner "$OWNER" --amount 10
python3 -m ventilating_ai.client --coordinator "$BASE_A" --seeds-file "$SEEDS" ask \
  --owner "$OWNER" --privacy-mode worker-visible \
  --prompt "跨协调器演示：解释点对点协作。"
read_balance() {
  python3 -m ventilating_ai.client --coordinator "$1" --seeds-file "$SEEDS" balance --owner "$OWNER" | python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"])'
}
owner_balance=0; worker_a_balance=0; worker_b_balance=0; worker_c_balance=0
for _ in $(seq 1 30); do
  owner_balance=$(read_balance "$BASE_A" 2>/dev/null || echo 0)
  worker_a_balance=$(python3 -m ventilating_ai.client --coordinator "$BASE_A" --seeds-file "$SEEDS" worker-balance --owner "$OWNER" --worker-id worker-a 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"])' 2>/dev/null || echo 0)
  worker_b_balance=$(python3 -m ventilating_ai.client --coordinator "$BASE_B" --seeds-file "$SEEDS" worker-balance --owner "$OWNER" --worker-id worker-b 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"])' 2>/dev/null || echo 0)
  worker_c_balance=$(python3 -m ventilating_ai.client --coordinator "$BASE_A" --seeds-file "$SEEDS" worker-balance --owner "$OWNER" --worker-id worker-c 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"])' 2>/dev/null || echo 0)
  [[ "$owner_balance" == 7 && "$((worker_a_balance+worker_b_balance+worker_c_balance))" == 3 ]] && break
  sleep 1
done
echo "Balances: owner(A)=$owner_balance, workers(A/B/A)=$worker_a_balance/$worker_b_balance/$worker_c_balance"
[[ "$owner_balance" == 7 && "$((worker_a_balance+worker_b_balance+worker_c_balance))" == 3 ]] || {
  echo "Cross-coordinator point settlement mismatch" >&2
  exit 1
}
echo "Cross-coordinator demo passed. Containers remain running; inspect with docker compose logs -f."
echo "To stop containers without deleting persistent balances: docker compose down"
