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

# --- Sprint 1 gate: two tenants side by side ---------------------------------------------
# Runs when SMOKE_PASSWORD is set: the owner password of the tenants `desirasoi` and
# `testcafe` (owner@<slug>.test), provisioned with
#   docker compose exec backend python manage.py provision_tenant --slug desirasoi \
#     --name "Desi Rasoi" --owner-email owner@desirasoi.test --owner-password "$SMOKE_PASSWORD"
if [ -n "${SMOKE_PASSWORD:-}" ]; then
  tmp=$(mktemp -d)
  login() { # slug -> writes $tmp/<slug>.jar, prints the HTTP status
    host="$1.localhost$PORT_SUFFIX"
    curl -s -c "$tmp/$1.jar" -o /dev/null -H "Host: $host" "$BASE/api/v1/auth/csrf"
    token=$(awk '$6 == "csrftoken" {print $7}' "$tmp/$1.jar")
    curl -s -b "$tmp/$1.jar" -c "$tmp/$1.jar" -o /dev/null -w "%{http_code}" \
      -H "Host: $host" -H "Referer: http://$host/login" -H "X-CSRFToken: $token" \
      -H "Content-Type: application/json" \
      -d "{\"email\":\"owner@$1.test\",\"password\":\"$SMOKE_PASSWORD\"}" "$BASE/api/v1/auth/login"
  }
  session_of() { awk '$6 == "sessionid" {print $7}' "$tmp/$1.jar"; }
  for slug in desirasoi testcafe; do
    status=$(login $slug)
    if [ "$status" = 200 ]; then echo "ok    $slug owner logs in (200)"; else echo "FAIL  $slug login: $status"; fail=1; fi
    status=$(curl -s -o /tmp/smoke_body -w "%{http_code}" -H "Host: $slug.localhost$PORT_SUFFIX" \
      -H "Cookie: sessionid=$(session_of $slug)" "$BASE/api/v1/outlets/")
    if [ "$status" = 200 ]; then echo "ok    $slug owner lists outlets (200)"; else echo "FAIL  $slug outlets: $status"; fail=1; fi
  done
  # A's session cookie presented on B's hostname must be refused (ISO-5).
  status=$(curl -s -o /tmp/smoke_body -w "%{http_code}" -H "Host: testcafe.localhost$PORT_SUFFIX" \
    -H "Cookie: sessionid=$(session_of desirasoi)" "$BASE/api/v1/outlets/")
  if [ "$status" = 401 ] && grep -q session_tenant_mismatch /tmp/smoke_body; then
    echo "ok    desirasoi session refused on testcafe (401 session_tenant_mismatch)"
  else
    echo "FAIL  cross-tenant session: got $status"; head -c 300 /tmp/smoke_body; echo; fail=1
  fi

  # --- Sprint 2 gate: Desi Rasoi set up from the seed -------------------------------------
  # Needs: docker compose exec backend python manage.py seed_desi_rasoi
  dr() { curl -s -o /tmp/smoke_body -w "%{http_code}" -H "Host: desirasoi.localhost$PORT_SUFFIX" \
    -H "Cookie: sessionid=$(session_of desirasoi)" "$BASE/api/v1$1"; }
  status=$(dr "/menu/items/?search=PBM")
  if [ "$status" = 200 ] && grep -q "Paneer Butter Masala" /tmp/smoke_body; then
    echo "ok    desirasoi seeded menu has Paneer Butter Masala (200)"
  else
    echo "FAIL  desirasoi seeded menu: got $status (run seed_desi_rasoi?)"; fail=1
  fi
  status=$(dr "/settings/go-live/")
  if [ "$status" = 200 ]; then echo "ok    desirasoi go-live checklist (200)"; else echo "FAIL  go-live: $status"; fail=1; fi
  outlet=$(dr "/outlets/" >/dev/null; grep -o '"public_id": *"[^"]*"' /tmp/smoke_body | head -1 | sed 's/.*"\([^"]*\)"$/\1/')
  status=$(dr "/menu/pos-menu/?outlet=$outlet")
  if [ "$status" = 200 ] && grep -q '"revision"' /tmp/smoke_body; then
    echo "ok    desirasoi POS menu for outlet $outlet (200)"
  else
    echo "FAIL  POS menu: got $status"; head -c 300 /tmp/smoke_body; echo; fail=1
  fi

  # --- Sprint 3 gate: an order reaches the kitchen ----------------------------------------
  # Takeaway order for Paneer Butter Masala -> place (with an Idempotency-Key) -> the KOT is
  # on the kitchen screen -> the same place again is a replay -> cancel it again.
  csrf=$(awk '$6 == "csrftoken" {print $7}' "$tmp/desirasoi.jar")
  drw() { # method path body [idempotency key]
    curl -s -o /tmp/smoke_body -w "%{http_code}" -X "$1" -b "$tmp/desirasoi.jar" \
      -H "Host: desirasoi.localhost$PORT_SUFFIX" -H "Referer: http://desirasoi.localhost/pos" \
      -H "X-CSRFToken: $csrf" -H "Content-Type: application/json" ${4:+-H "Idempotency-Key: $4"} \
      -d "$3" "$BASE/api/v1$2"
  }
  dr "/menu/items/?search=PBM" >/dev/null
  item=$(grep -o '"public_id": *"[^"]*"' /tmp/smoke_body | head -1 | sed 's/.*"\([^"]*\)"$/\1/')
  # A version-4 UUID without uuidgen (missing on Git Bash and slim images).
  order=$(cat /proc/sys/kernel/random/uuid 2>/dev/null ||
    od -An -tx1 -N16 /dev/urandom | tr -d ' \n' |
      sed -E 's/^(.{8})(.{4}).(.{3}).(.{3})(.{12})$/\1-\2-4\3-a\4-\5/')
  key="smoke-$(date +%s)-place"
  s1=$(drw POST "/orders/" "{\"public_id\":\"$order\",\"outlet\":\"$outlet\",\"order_type\":\"TAKEAWAY\",\"customer_name\":\"Smoke\"}")
  s2=$(drw POST "/orders/$order/items/" "{\"version\":1,\"add\":[{\"menu_item\":\"$item\",\"quantity\":\"1\"}]}")
  s3=$(drw POST "/orders/$order/place" '{"version":2}' "$key")
  grep -q '"order_no": *[0-9]' /tmp/smoke_body && placed=yes || placed=no
  s4=$(drw POST "/orders/$order/place" '{"version":2}' "$key")
  if [ "$s1$s2$s3$s4" = "201200200200" ] && [ "$placed" = yes ]; then
    echo "ok    desirasoi order placed, retry replayed (201 200 200 200)"
  else
    echo "FAIL  order flow: $s1 $s2 $s3 $s4"; head -c 300 /tmp/smoke_body; echo; fail=1
  fi
  status=$(dr "/kitchen/tickets/?order=$order")
  if [ "$status" = 200 ] && grep -q '"kot_no": *1' /tmp/smoke_body; then
    echo "ok    desirasoi KOT 1 on the kitchen screen (200)"
  else
    echo "FAIL  kitchen tickets: got $status"; head -c 300 /tmp/smoke_body; echo; fail=1
  fi
  # --- Sprint 5 gate: the sale used stock, and the cancel gives it back -------------------
  status=$(dr "/inventory/movements/?outlet=$outlet&reference=$order&type=SALE_CONSUMPTION")
  sold=$(grep -o '"movement_type": *"SALE_CONSUMPTION"' /tmp/smoke_body | wc -l | tr -d ' ')
  if [ "$status" = 200 ] && [ "$sold" -gt 0 ]; then
    echo "ok    desirasoi sale used stock ($sold ingredients)"
  else
    echo "FAIL  stock for the sale: got $status, $sold movements (seed recipes: seed_desi_rasoi)"; fail=1
  fi
  status=$(drw POST "/orders/$order/cancel" '{"reason":"smoke test"}' "smoke-$(date +%s)-cancel")
  if [ "$status" = 200 ]; then echo "ok    desirasoi smoke order cancelled (200)"; else echo "FAIL  cancel: $status"; fail=1; fi
  status=$(dr "/inventory/movements/?outlet=$outlet&reference=$order&type=CONSUMPTION_REVERSAL")
  back=$(grep -o '"movement_type": *"CONSUMPTION_REVERSAL"' /tmp/smoke_body | wc -l | tr -d ' ')
  if [ "$status" = 200 ] && [ "$back" = "$sold" ]; then
    echo "ok    desirasoi cancel returned the stock ($back ingredients)"
  else
    echo "FAIL  stock back after cancel: got $status, $back of $sold"; fail=1
  fi
  rm -rf "$tmp"
fi

exit $fail
