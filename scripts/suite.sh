#!/usr/bin/env bash
# Start the mock CRM and the agent, run the persona suite, score it, apply the gate.
# Usage: scripts/suite.sh [text|audio] [extra sim.run args...]
set -euo pipefail
cd "$(dirname "$0")/.."
CHANNEL="${1:-text}"; shift || true
APP_PORT="${APP_PORT:-18080}"; CRM_PORT="${CRM_PORT:-18090}"
export CRM_WEBHOOK_URL="${CRM_WEBHOOK_URL:-http://127.0.0.1:${CRM_PORT}/webhook/call-outcome}"
mkdir -p reports
pids=()
cleanup() {
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true          # let the servers exit so the next run gets free ports
  for port in "$CRM_PORT" "$APP_PORT"; do
    # uv run may leave its uvicorn child behind: stop the one this script started on that port
    for _ in $(seq 1 20); do curl -s -o /dev/null "http://127.0.0.1:$port/health" || continue 2; sleep 0.25; done
    pkill -f "uvicorn (app|crm_mock).main:app --port $port" 2>/dev/null || true
  done
}
trap cleanup EXIT

for port in "$CRM_PORT" "$APP_PORT"; do
  if curl -s -o /dev/null "http://127.0.0.1:$port/health"; then
    echo "port $port is already in use; stop the old server first"; exit 1
  fi
done

uv run uvicorn crm_mock.main:app --port "$CRM_PORT" --log-level warning > reports/crm.log 2>&1 & pids+=($!)
uv run uvicorn app.main:app --port "$APP_PORT" --log-level warning > reports/agent.log 2>&1 & pids+=($!)
for url in "http://127.0.0.1:$CRM_PORT/health" "http://127.0.0.1:$APP_PORT/health"; do
  for _ in $(seq 1 60); do curl -fs "$url" >/dev/null && break; sleep 0.5; done
  curl -fs "$url" >/dev/null || { echo "service at $url did not start"; cat reports/*.log; exit 1; }
done

rm -f reports/last_run_id
set +e
uv run python -m sim.run --base "http://127.0.0.1:$APP_PORT" --channel "$CHANNEL" "$@"
SIM=$?
set -e
# never score a stale run: the simulator writes last_run_id only when it finished
[ -f reports/last_run_id ] || { echo "simulator did not finish a run (exit $SIM)"; tail -20 reports/agent.log; exit 1; }
uv run python -m qa.score > /dev/null
cat reports/latest.md
[ "$SIM" -eq 0 ] || echo "simulator reported errors (exit $SIM)"
uv run python -m qa.gate reports/latest.json ${GATE_ARGS:-}
