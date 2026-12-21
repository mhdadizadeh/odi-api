#!/usr/bin/env bash
set -euo pipefail

# Run after docker compose up -d --wait and installing .[mcp].
export MYSQL_DATABASE=odi_demo MYSQL_PORT="${ODIAPI_DEMO_MYSQL_PORT:-13357}"
export ODI_RO_USER=demo_reader ODI_RO_PASSWORD=demo-reader-only
test_dir=$(mktemp -d)
api_pid=
cleanup() {
    if [ -n "$api_pid" ]; then
        kill "$api_pid" 2>/dev/null || true
        wait "$api_pid" 2>/dev/null || true
    fi
    rm -f -- "$test_dir/app.db" "$test_dir/app.db-shm" "$test_dir/app.db-wal" "$test_dir/api.log"
    rmdir -- "$test_dir"
}
trap cleanup EXIT

export ODI_APP_DB="$test_dir/app.db" ODIAPI_DEMO_PASSWORD="synthetic-demo-password"
port="${ODIAPI_DEMO_API_PORT:-18577}"
export ODIAPI_URL="http://127.0.0.1:$port"
python - <<'PY'
import os
import pymysql
from odiapi.auth import AuthStore

AuthStore(os.environ["ODI_APP_DB"]).create_user("demo", os.environ["ODIAPI_DEMO_PASSWORD"])
with pymysql.connect(host="127.0.0.1", port=int(os.environ["MYSQL_PORT"]), database="odi_demo",
                     user=os.environ["ODI_RO_USER"], password=os.environ["ODI_RO_PASSWORD"]) as connection:
    with connection.cursor() as cursor:
        cursor.execute("SHOW GRANTS")
        grants = [row[0] for row in cursor.fetchall()]
    assert len(grants) == 2 and any("GRANT SELECT ON " in item for item in grants), grants
print("MySQL: demo account has SELECT only")
PY
python -m odiapi.cli serve --port "$port" > "$test_dir/api.log" 2>&1 &
api_pid=$!
for attempt in {1..30}; do
    if ! kill -0 "$api_pid" 2>/dev/null; then cat "$test_dir/api.log"; exit 1; fi
    if curl --max-time 1 -fsS "$ODIAPI_URL/health" >/dev/null 2>&1; then break; fi
    sleep 1
done
python examples/verify-demo.py
