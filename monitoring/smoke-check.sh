#!/usr/bin/env bash
set -euo pipefail

work=$(mktemp -d)
suffix=$(basename "$work" | cut -d. -f2 | tr '[:upper:]' '[:lower:]')
project="devops-lr8-ci-$suffix"
export OBS_DEMO_NETWORK="$project"
export OBS_DEMO_IMAGE="devops-app:$project"
export OBS_DEMO_SECRET_DIR="$work"
export OBS_DEMO_PORT=${LR8_SMOKE_PORT:-15018}
url="http://127.0.0.1:$OBS_DEMO_PORT"
compose() {
    docker compose -p "$project" -f monitoring/compose.demo.yaml "$@"
}
cleanup() {
    compose down --volumes >/dev/null || true
    docker image rm "$OBS_DEMO_IMAGE" >/dev/null 2>&1 || true
    rm -rf -- "$work"
}
trap cleanup EXIT

for secret in postgres_password db_password session_key; do
    openssl rand -hex 32 > "$work/$secret"
    chmod 0444 "$work/$secret"
done

compose build app
compose up -d --wait --no-build
curl -fsS "$url/health"
curl -fsS "$url/metrics" > "$work/metrics"
grep -q '^devops_app_running 1' "$work/metrics"

compose stop db
status=$(curl -sS --max-time 8 -D "$work/headers" -o "$work/body" -w '%{http_code}' "$url/health")
test "$status" = 500
compose logs --no-color --no-log-prefix app > "$work/log"
python3 - "$work" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
response = json.loads((root / "body").read_bytes())
assert response == {"status": "fail", "components": {"database": "unavailable"}}
request_id = next(
    line.split(":", 1)[1].strip()
    for line in (root / "headers").read_text().splitlines()
    if line.lower().startswith("x-request-id:")
)
lines = (root / "log").read_text().splitlines()
events = [json.loads(line) for line in lines if line.startswith("{")]
assert any(
    event["request_id"] == request_id
    and event["event"] == "database_health"
    and event["component"] == "database"
    for event in events
)
PY
compose start db
curl -fsS --retry 10 --retry-delay 2 --retry-all-errors --max-time 8 "$url/health"
printf '\nLR8 smoke check passed: database outage identified and recovered\n'
