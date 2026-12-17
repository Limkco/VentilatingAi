#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: install_node.sh --seeds-file PATH [--worker-id ID] [--ollama-model TAG]"
}
SEEDS=""; WORKER_ID="${VAI_WORKER_ID:-$(hostname | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9-_' | cut -c1-48)}"; MODEL="${VAI_OLLAMA_MODEL:-}"
while (($#)); do
  case "$1" in
    --seeds-file) SEEDS="${2:?missing path}"; shift 2 ;;
    --worker-id) WORKER_ID="${2:?missing worker id}"; shift 2 ;;
    --ollama-model) MODEL="${2:?missing model tag}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
[[ -n "$SEEDS" && -f "$SEEDS" ]] || { echo "A trusted --seeds-file is required. Obtain it from your network operator; do not trust an unverified seed." >&2; exit 2; }
[[ -n "$WORKER_ID" ]] || { echo "Could not derive a worker ID; pass --worker-id." >&2; exit 2; }
command -v python3 >/dev/null || { echo "Python 3.10+ is required. Install Python first, then rerun." >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ is required"' || exit 1
command -v git >/dev/null || { echo "Git is required for the one-command installer." >&2; exit 1; }

ROOT=""
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [[ -n "$SCRIPT_PATH" && -f "$SCRIPT_PATH" ]]; then
  CANDIDATE="$(cd "$(dirname "$SCRIPT_PATH")/.." 2>/dev/null && pwd || true)"
  [[ -f "$CANDIDATE/pyproject.toml" ]] && ROOT="$CANDIDATE"
fi
if [[ -z "$ROOT" ]]; then
  ROOT="${VAI_HOME:-$HOME/.local/share/ventilatingai}/source"
  if [[ ! -d "$ROOT/.git" ]]; then
    mkdir -p "$(dirname "$ROOT")"
    git clone --depth 1 https://github.com/Limkco/VentilatingAi.git "$ROOT"
  else
    git -C "$ROOT" pull --ff-only origin main
  fi
fi
SEEDS=$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$SEEDS")
PYTHONPATH="$ROOT/src" python3 - "$SEEDS" <<'PY'
import sys
from pathlib import Path
from ventilating_ai.federation import read_seed_entries
entries=read_seed_entries(Path(sys.argv[1]))
if not entries or any(not e.coordinator_id or not e.fingerprint for e in entries):
    raise SystemExit("Seed file must contain URL COORDINATOR_ID SHA256_FINGERPRINT for every coordinator.")
print(f"Validated {len(entries)} pinned coordinator seed(s).")
PY
STATE="${VAI_HOME:-$HOME/.local/share/ventilatingai}"
mkdir -p "$STATE/config" "$STATE/venv"
cp "$SEEDS" "$STATE/config/seeds.txt"
chmod 600 "$STATE/config/seeds.txt"
python3 -m venv "$STATE/venv"
"$STATE/venv/bin/python" -m pip install --upgrade pip
"$STATE/venv/bin/python" -m pip install -e "$ROOT"

DETECTED_MODEL="$(python3 - <<'PY'
import json,urllib.request
try:
    with urllib.request.urlopen('http://127.0.0.1:11434/api/tags',timeout=2) as r:
        models=json.load(r).get('models',[])
    print(models[0].get('name','') if models else '')
except Exception:
    pass
PY
)"
if [[ -n "$DETECTED_MODEL" ]]; then
  echo "Ollama detected; available model example: $DETECTED_MODEL."
  if [[ -z "$MODEL" ]]; then MODEL="$DETECTED_MODEL"; echo "Automatically selecting the first installed local model."; fi
elif python3 - <<'PY'
import urllib.request
try: urllib.request.urlopen('http://127.0.0.1:11434/api/tags',timeout=2)
except Exception: raise SystemExit(1)
PY
then
  echo "Ollama detected but no local model is installed; pull a model and rerun with --ollama-model TAG. Placeholder fallback remains explicit."
else
  echo "Ollama not detected. Install/start Ollama and rerun with --ollama-model TAG for local inference; otherwise placeholder fallback is used."
fi
ARGS=(--worker-id "$WORKER_ID" --seeds-file "$STATE/config/seeds.txt" --data-dir "$STATE/node-data" --dashboard)
[[ -n "$MODEL" ]] && ARGS+=(--ollama-model "$MODEL")
echo "Starting node $WORKER_ID. Dashboard: http://127.0.0.1:8765/ (Ctrl-C stops the node)."
cd "$ROOT"
exec "$STATE/venv/bin/python" -m ventilating_ai.node "${ARGS[@]}"
