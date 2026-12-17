#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
DEMO_DIR=".vai/demo"
PORT="${PORT:-8787}"
BASE_URL="http://127.0.0.1:${PORT}"
mkdir -p "$DEMO_DIR/logs"
# This script owns only its generated demo state.
rm -f "$DEMO_DIR/coordinator.sqlite3" "$DEMO_DIR/coordinator.sqlite3-wal" "$DEMO_DIR/coordinator.sqlite3-shm"
PIDS=()
cleanup() {
  for pid in "${PIDS[@]:-}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${PIDS[@]:-}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT INT TERM
python -m ventilating_ai.coordinator --host 127.0.0.1 --port "$PORT" \
  --db "$DEMO_DIR/coordinator.sqlite3" --data-dir "$DEMO_DIR/coordinator" \
  --allow-dev-faucet --allow-shared-ip-demo --audit-probability 1.0 >"$DEMO_DIR/logs/coordinator.log" 2>&1 &
PIDS+=("$!")
for _ in $(seq 1 80); do
  if python - "$BASE_URL" <<'PY' >/dev/null 2>&1
import sys
from urllib.request import urlopen
urlopen(sys.argv[1] + "/health", timeout=1).read()
PY
  then break; fi
  sleep 0.25
done
python - "$BASE_URL" <<'PY'
import sys
from urllib.request import urlopen
urlopen(sys.argv[1] + "/health", timeout=2).read()
PY
OLLAMA_ARGS=()
if [[ -n "${OLLAMA_MODEL:-}" ]]; then OLLAMA_ARGS=(--ollama-model "$OLLAMA_MODEL"); fi
for id in node-1 node-2 node-3; do
  python -m ventilating_ai.node --coordinator "$BASE_URL" --worker-id "$id" \
    --data-dir "$DEMO_DIR/nodes/$id" --poll-interval 0.15 "${OLLAMA_ARGS[@]}" >"$DEMO_DIR/logs/${id}.log" 2>&1 &
  PIDS+=("$!")
done
# Wait for signed registration proofs from all three workers.
for _ in $(seq 1 80); do
  ready=1
  for id in node-1 node-2 node-3; do grep -q "registered" "$DEMO_DIR/logs/${id}.log" || ready=0; done
  if [[ "$ready" == 1 ]]; then break; fi
  sleep 0.25
done
for id in node-1 node-2 node-3; do grep -q "registered" "$DEMO_DIR/logs/${id}.log" || { echo "Node $id failed to register; inspect .vai/demo/logs"; exit 1; }; done
echo "Registered nodes: node-1, node-2, node-3"
python -m ventilating_ai.client --coordinator "$BASE_URL" grant-demo --owner alice --amount 10
python -m ventilating_ai.client --coordinator "$BASE_URL" ask --owner alice --privacy-mode worker-visible \
  --prompt "请用一句话解释去中心化 AI 的核心价值。"
echo
python -m ventilating_ai.client --coordinator "$BASE_URL" balance --owner alice
for id in node-1 node-2 node-3; do
  python -m ventilating_ai.client --coordinator "$BASE_URL" worker-balance --worker-id "$id"
done
# Restart only the coordinator against the same SQLite file and prove balances survive.
kill "${PIDS[0]}" 2>/dev/null || true
wait "${PIDS[0]}" 2>/dev/null || true
PIDS[0]=""
python -m ventilating_ai.coordinator --host 127.0.0.1 --port "$PORT" \
  --db "$DEMO_DIR/coordinator.sqlite3" --data-dir "$DEMO_DIR/coordinator" \
  --allow-dev-faucet --allow-shared-ip-demo --audit-probability 1.0 >>"$DEMO_DIR/logs/coordinator.log" 2>&1 &
PIDS+=("$!")
for _ in $(seq 1 80); do
  if python - "$BASE_URL" <<'PY' >/dev/null 2>&1
import sys
from urllib.request import urlopen
urlopen(sys.argv[1] + "/health", timeout=1).read()
PY
  then break; fi
  sleep 0.25
done
echo "Balance after coordinator restart (SQLite persistence check):"
python -m ventilating_ai.client --coordinator "$BASE_URL" balance --owner alice
for id in node-1 node-2 node-3; do
  python -m ventilating_ai.client --coordinator "$BASE_URL" worker-balance --worker-id "$id"
done
echo "Demo complete. Logs and generated keys are in $DEMO_DIR/logs and $DEMO_DIR/ (ignored by git)."
