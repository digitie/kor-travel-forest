#!/usr/bin/env bash
# Isolated full-stack browser check. Requires the local admin production build and uv 0.11.21.
set -euo pipefail

admin_root="$(cd "$(dirname "$0")/.." && pwd)"
backend_root="$(cd "$admin_root/../../../backend" && pwd)"
test_dir="$admin_root/test-results/ops-cutover"
mkdir -p "$test_dir"

pg="forest-ops-cutover-$(openssl rand -hex 8)"
backend_pid= next_pid= fixture_pid=
cleanup() {
  for pid in "$next_pid" "$backend_pid" "$fixture_pid"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  docker stop "$pg" >/dev/null 2>&1 || true
}
trap cleanup EXIT

export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
docker run --rm -d --name "$pg" -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql:rw \
  -e POSTGRES_PASSWORD -e POSTGRES_USER=cutover -e POSTGRES_DB=cutover postgres:18 >/dev/null
for i in {1..40}; do
  if docker exec "$pg" pg_isready -U cutover -d cutover >/dev/null; then break; fi
  sleep 1
done
pg_port="$(docker port "$pg" 5432/tcp | cut -d: -f2)"
export DATABASE_URL="postgresql+asyncpg://cutover:$POSTGRES_PASSWORD@127.0.0.1:$pg_port/cutover"
unset POSTGRES_PASSWORD
export OPS_TELEMETRY_ENABLED=true SEED_SAMPLE_DATA=false ENABLE_SCHEDULER=false OPS_PURGE_INTERVAL_SECONDS=0
export OPS_BRIDGE_ENABLED=false OPS_DAGSTER_GRAPHQL_URL=http://127.0.0.1:12554/graphql OPS_CUTOVER_DAGSTER_PORT=12554
export E2E_BASE_URL=http://127.0.0.1:12551 FOREST_UI_PUBLIC_ORIGIN=http://127.0.0.1:12551
export FOREST_UI_PUBLIC_ORIGINS="$FOREST_UI_PUBLIC_ORIGIN" FOREST_API_INTERNAL_URL=http://127.0.0.1:12552
export FOREST_ADMIN_WRITE_TOKEN="$(openssl rand -hex 32)"
export FOREST_UI_USER=admin FOREST_UI_PASSWORD="$(openssl rand -hex 24)"
export E2E_FOREST_UI_PASSWORD="$FOREST_UI_PASSWORD" FOREST_UI_SESSION_SECRET="$(openssl rand -hex 32)"
unset FOREST_UI_MODE

cd "$backend_root"
uv sync --python 3.12 --locked --extra dev >"$test_dir/setup.log" 2>&1
uv run --no-sync alembic upgrade head >>"$test_dir/setup.log" 2>&1
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 12552 >"$test_dir/backend.log" 2>&1 &
backend_pid=$!

cd "$admin_root"
node e2e/fixtures/ops-cutover-dagster.mjs >"$test_dir/dagster.log" 2>&1 &
fixture_pid=$!
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 12551 >"$test_dir/next.log" 2>&1 &
next_pid=$!

for i in {1..45}; do
  if curl -fsS -o /dev/null http://127.0.0.1:12552/health && curl -fsS -o /dev/null "$E2E_BASE_URL/login"; then
    exec_status=0
    npx playwright test --config playwright.ops-cutover.config.ts --output "$test_dir/playwright" || exec_status=$?
    exit "$exec_status"
  fi
  sleep 1
done
echo "Ops cutover loopback services did not start. Inspect $test_dir." >&2
exit 1
