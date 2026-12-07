#!/usr/bin/env sh
# Smoke test a running stack through the proxy. Used by CI after `docker compose up --wait`.
#   scripts/smoke.sh            (defaults to http://localhost)
#   BASE=http://localhost:8080 scripts/smoke.sh
set -eu

BASE="${BASE:-http://localhost}"
HOST_PORT="${BASE#http://}"
PORT_SUFFIX=""
case "$HOST_PORT" in *:*) PORT_SUFFIX=":${HOST_PORT#*:}" ;; esac
fail=0

check() { # name expected_status url [header]
  name=$1 expected=$2 url=$3
  if [ $# -ge 4 ]; then
    status=$(curl -s -o /tmp/smoke_body -w "%{http_code}" -H "$4" "$url")
  else
    status=$(curl -s -o /tmp/smoke_body -w "%{http_code}" "$url")
  fi
  if [ "$status" = "$expected" ]; then
    echo "ok    $name ($status)"
  else
    echo "FAIL  $name: expected $expected, got $status"; head -c 300 /tmp/smoke_body; echo
    fail=1
  fi
}

check "proxy health" 200 "$BASE/healthz"
check "backend ready (db + redis)" 200 "$BASE/api/v1/health/ready"
check "frontend app shell" 200 "$BASE/"
check "unknown API path is a JSON 404" 404 "$BASE/api/v1/does-not-exist"
grep -q '"code": "not_found"' /tmp/smoke_body || { echo "FAIL  404 body is not the error envelope"; fail=1; }
check "unknown tenant host is a 404" 404 "$BASE/api/v1/orders/" "Host: no-such-tenant.localhost$PORT_SUFFIX"
grep -q '"code": "not_found"' /tmp/smoke_body || { echo "FAIL  unknown-host body is not the error envelope"; fail=1; }

exit $fail
