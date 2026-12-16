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
  --allow-dev-faucet --audit-probability 1.0 >"$DEMO_DIR/logs/coordinator.log" 2>&1 &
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
for id in node-1 node-2 node-3; do
  python -m ventilating_ai.node --coordinator "$BASE_URL" --worker-id "$id" \
    --data-dir "$DEMO_DIR/nodes" --poll-interval 0.15 >"$DEMO_DIR/logs/${id}.log" 2>&1 &
  PIDS+=("$!")
done
# Wait until all three independently registered workers are discoverable.
for _ in $(seq 1 80); do
  if python - "$BASE_URL" <<'PY' >/dev/null 2>&1
import json,sys
from urllib.request import urlopen
workers=json.load(urlopen(sys.argv[1]+"/v1/workers",timeout=1))["workers"]
assert len(workers) >= 3
PY
  then break; fi
  sleep 0.25
done
python - "$BASE_URL" <<'PY'
import json,sys
from urllib.request import urlopen
workers=json.load(urlopen(sys.argv[1]+"/v1/workers",timeout=2))["workers"]
if len(workers)<3: raise SystemExit("Three nodes did not register; inspect .vai/demo/logs")
print("Registered nodes:", ", ".join(w["worker_id"] for w in workers))
PY
python -m ventilating_ai.client --coordinator "$BASE_URL" grant-demo --owner alice --amount 10
python -m ventilating_ai.client --coordinator "$BASE_URL" ask --owner alice \
  --prompt "请用一句话解释去中心化 AI 的核心价值。"
echo
python -m ventilating_ai.client --coordinator "$BASE_URL" balance --owner alice
for id in node-1 node-2 node-3; do
  python -m ventilating_ai.client --coordinator "$BASE_URL" balance --owner "$id"
done
echo "Demo complete. Logs and generated keys are in $DEMO_DIR/logs and $DEMO_DIR/ (ignored by git)."
