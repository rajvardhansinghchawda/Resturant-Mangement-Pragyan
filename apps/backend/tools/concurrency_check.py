"""Real parallel requests against a running stack (build plan Sprint 3 task 3.8, gate:
"two devices at once"). Standard library only, so it runs anywhere Python does:

    docker compose exec -T backend python tools/concurrency_check.py --serve 3 \
        --password "$SMOKE_PASSWORD"            # owner@desirasoi.test, seeded menu (PBM)

The development backend runs ONE gunicorn worker (docker-compose.yml), which would
queue the requests and prove nothing. --serve 3 starts a second gunicorn inside the
container (3 workers x 4 threads, port 8001), tests it, and stops it.

pytest can't do this: each test runs inside one transaction on one connection. Here
every request is a separate HTTP call, started together behind a barrier, so Postgres
sees true concurrent transactions. Checks:

1. 50 orders placed at the same moment get 50 different, consecutive order numbers.
2. One order placed 5 times at once with the same Idempotency-Key: one order number,
   one KOT; the rest replay it (200) or are told it is in progress (409).
3. Two cooks tap READY on the same ticket at once: one 200, one 409.
4. Two waiters open the same free table at once: one 201, one 409 (edge case O1).
5. The 50 orders from check 1 billed at the same moment get 50 different, consecutive
   invoice numbers (Sprint 4 tasks 4.2 and 4.7, edge case B2).
6. Two cashiers bill the same order at once: one 201, one 409 invoice_already_issued.
7. One payment sent 5 times at once with the same Idempotency-Key (a double tap on
   "Take"): one payment set, the bill paid once (B3).
8. Two cashiers take the whole of one bill at once with different keys: one 201, one
   409 payment_exceeds_due, one payment (B4).
 9. --consumptions (100) orders of the item placed at once (Sprint 5 task 5.9, edge case
   I1): every ingredient of its recipe goes down by exactly 100 x the per-plate quantity,
   and each ledger movement's balance_after continues from the one before it.
10. The same orders cancelled at once: every balance is back exactly where it started.

Payments go into the owner's cash drawer at the outlet; one is opened for the run if
there is none, and closed again (counted = expected) at the end.

Everything it creates is cancelled or voided at the end, except the 51 bills of checks
5-6: they get a 100% discount (a zero bill, settled at once) and close when their food
is ready. The two paid bills of checks 7-8 have their payments reversed and are voided.
That uses 53 invoice numbers each run, so point it at a development tenant only.
Exit code 1 on any failure.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any


class Api:
    def __init__(self, base: str, host: str) -> None:
        self.base = base.rstrip("/")
        self.host = host
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _csrf(self) -> str:
        return next((c.value for c in self.jar if c.name == "csrftoken"), "") or ""

    def call(
        self, method: str, path: str, body: Any = None, key: str | None = None
    ) -> tuple[int, Any]:
        headers = {
            "Host": self.host,
            "Accept": "application/json",
            "Referer": f"http://{self.host}/pos",
            "X-CSRFToken": self._csrf(),
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if key:
            headers["Idempotency-Key"] = key
        request = urllib.request.Request(  # noqa: S310 (the operator gives --base)
            f"{self.base}/api/v1{path}", data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw.decode(errors="replace")[:300]

    def ok(self, method: str, path: str, body: Any = None, key: str | None = None) -> Any:
        status, data = self.call(method, path, body, key)
        if status >= 400:
            raise SystemExit(f"{method} {path} -> {status}: {data}")
        return data

    def login(self, email: str, password: str) -> None:
        self.call("GET", "/auth/csrf")
        status, data = self.call("POST", "/auth/login", {"email": email, "password": password})
        if status != 200:
            raise SystemExit(f"login failed ({status}): {data}")


def together(n: int, fn: Callable[[int], Any]) -> list[Any]:
    """Run fn(0..n-1) in n threads released at the same instant."""
    barrier = threading.Barrier(n)
    results: list[Any] = [None] * n

    def run(i: int) -> None:
        barrier.wait()
        results[i] = fn(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", default=os.environ.get("BASE", "http://localhost:8000"))
    parser.add_argument("--slug", default="desirasoi")
    parser.add_argument("--email", default=None)
    parser.add_argument("--password", default=os.environ.get("SMOKE_PASSWORD", ""))
    parser.add_argument("--item", default="PBM", help="short code of a plain menu item")
    parser.add_argument("--orders", type=int, default=50)
    parser.add_argument(
        "--consumptions",
        type=int,
        default=100,
        help="orders of --item (which needs a recipe) placed at once for the stock check; 0 skips",
    )
    parser.add_argument(
        "--serve",
        type=int,
        default=0,
        metavar="WORKERS",
        help="start a gunicorn with this many workers (x4 threads) on 127.0.0.1:8001 and test it;"
        " use it when the main server runs one worker, which would queue the requests",
    )
    args = parser.parse_args()
    if not args.password:
        print("Give --password (or SMOKE_PASSWORD).")
        return 2
    if not args.serve:
        return run(args)
    server = subprocess.Popen(  # noqa: S603 (fixed command, no shell)
        [
            sys.executable,
            "-m",
            "gunicorn",
            "config.wsgi:application",
            "--bind",
            "127.0.0.1:8001",
            "--workers",
            str(args.serve),
            "--threads",
            "4",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        args.base = "http://127.0.0.1:8001"
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"{args.base}/api/v1/health/live", timeout=2):  # noqa: S310
                    break
            except OSError:
                time.sleep(0.5)
        else:
            print("The test server did not start.")
            return 2
        print(f"testing a server with {args.serve} workers x 4 threads")
        return run(args)
    finally:
        server.terminate()
        server.wait(timeout=30)


def run(args: argparse.Namespace) -> int:
    host = f"{args.slug}.localhost"
    api = Api(args.base, host)
    api.login(args.email or f"owner@{args.slug}.test", args.password)
    outlet = api.ok("GET", "/outlets/")["results"][0]["public_id"]
    items = api.ok("GET", f"/menu/items/?search={urllib.parse.quote(args.item)}")["results"]
    item = next((i for i in items if i["short_code"] == args.item.upper()), None)
    if item is None:
        print(f"No menu item {args.item}; run seed_desi_rasoi or pass --item.")
        return 2

    failures: list[str] = []
    made: list[str] = []

    def check(name: str, passed: bool, detail: str) -> None:
        print(f"{'ok   ' if passed else 'FAIL '} {name}: {detail}")
        if not passed:
            failures.append(name)

    def draft(**fields: Any) -> dict:
        body = {"outlet": outlet, "order_type": "TAKEAWAY", "public_id": str(uuid.uuid4())}
        order = api.ok("POST", "/orders/", {**body, **fields})
        made.append(order["public_id"])
        return api.ok(  # type: ignore[no-any-return]
            "POST",
            f"/orders/{order['public_id']}/items/",
            {"version": order["version"], "add": [{"menu_item": item["public_id"]}]},
        )

    # 1. Parallel places get unique, consecutive numbers
    drafts = [draft() for _ in range(args.orders)]
    results = together(
        len(drafts),
        lambda i: api.call(
            "POST",
            f"/orders/{drafts[i]['public_id']}/place",
            {"version": drafts[i]["version"]},
            uuid.uuid4().hex,
        ),
    )
    numbers = sorted(r[1]["order_no"] for r in results if r[0] == 200)
    statuses = sorted({r[0] for r in results})
    consecutive = bool(numbers) and numbers == list(range(numbers[0], numbers[0] + len(numbers)))
    span = f"{numbers[0]}..{numbers[-1]}" if numbers else "none"
    check(
        f"{args.orders} parallel places",
        statuses == [200] and len(set(numbers)) == args.orders and consecutive,
        f"statuses {statuses}, numbers {span}",
    )

    # 2. Same Idempotency-Key, five times at once
    order = draft()
    key = uuid.uuid4().hex
    results = together(
        5,
        lambda i: api.call(
            "POST", f"/orders/{order['public_id']}/place", {"version": order["version"]}, key
        ),
    )
    codes = sorted(r[0] for r in results)
    order_nos = {r[1]["order_no"] for r in results if r[0] == 200}
    tickets = api.ok("GET", f"/kitchen/tickets/?order={order['public_id']}&status=all")["results"]
    check(
        "same key placed 5x at once",
        set(codes) <= {200, 409} and 200 in codes and len(order_nos) == 1 and len(tickets) == 1,
        f"statuses {codes}, order numbers {sorted(order_nos)}, KOTs {len(tickets)}",
    )

    # 3. Two READY taps on one ticket
    ticket = tickets[0]
    results = together(
        2,
        lambda i: api.call(
            "POST", f"/kitchen/tickets/{ticket['public_id']}/status", {"status": "READY"}
        ),
    )
    codes = sorted(r[0] for r in results)
    check("two READY taps at once", codes == [200, 409], f"statuses {codes}")

    # 4. Two waiters open the same free table
    floor = api.ok("GET", f"/floor/?outlet={outlet}")
    free = [t for a in floor["areas"] for t in a["tables"] if t["state"] == "FREE"]
    if not free:
        check("two opens of one table", False, "no free table at this outlet")
    else:
        table = free[0]
        results = together(
            2,
            lambda i: api.call(
                "POST",
                "/orders/",
                {"outlet": outlet, "order_type": "DINE_IN", "table": table["public_id"]},
            ),
        )
        codes = sorted(r[0] for r in results)
        made.extend(r[1]["public_id"] for r in results if r[0] == 201)
        check(f"two opens of table {table['code']}", codes == [201, 409], f"statuses {codes}")

    # 5. The orders from check 1 billed at the same moment (Sprint 4 task 4.2). A 100%
    # discount makes each a zero bill, settled at once, so the order can close: a billed
    # order can't be cancelled until bills can be voided.
    free_bill = {
        "discount": {"kind": "PERCENT", "value": "100", "reason": "concurrency check"},
        "remove_service_charge": True,
    }
    results = together(
        len(drafts),
        lambda i: api.call(
            "POST", f"/orders/{drafts[i]['public_id']}/invoice", free_bill, uuid.uuid4().hex
        ),
    )
    invoices = [r[1] for r in results if r[0] == 201]
    statuses = sorted({r[0] for r in results})
    serials = sorted(int(inv["invoice_no"].rsplit("/", 1)[1]) for inv in invoices)
    consecutive = bool(serials) and serials == list(range(serials[0], serials[0] + len(serials)))
    prefixes = {inv["invoice_no"].rsplit("/", 1)[0] for inv in invoices}
    check(
        f"{len(drafts)} parallel bills",
        statuses == [201] and len(set(serials)) == len(drafts) and consecutive,
        f"statuses {statuses}, numbers {sorted(prefixes)} "
        f"{serials[0] if serials else '-'}..{serials[-1] if serials else '-'}",
    )

    # 6. Two cashiers bill the same order at once (different keys): one bill.
    results = together(
        2,
        lambda i: api.call(
            "POST", f"/orders/{order['public_id']}/invoice", free_bill, uuid.uuid4().hex
        ),
    )
    codes = sorted(r[0] for r in results)
    loser: dict[str, Any] = next((r[1] for r in results if r[0] == 409), {})
    bills = api.ok("GET", f"/invoices/?order={order['public_id']}")["count"]
    check(
        "two bills of one order at once",
        codes == [201, 409]
        and loser.get("error", {}).get("code") == "invoice_already_issued"
        and bills == 1,
        f"statuses {codes}, bills {bills}",
    )

    # 7-8. Money (Sprint 4 tasks 4.3 and 4.7) on real, non-zero bills.
    drawer = api.ok("GET", f"/cash-sessions/current?outlet={outlet}")["session"]
    opened_drawer = drawer is None
    if opened_drawer:
        drawer = api.ok(
            "POST", "/cash-sessions/", {"outlet": outlet, "opening_cash": "0"}, uuid.uuid4().hex
        )
    money_bills: list[dict] = []

    def real_bill() -> dict:
        order = draft()
        api.ok(
            "POST",
            f"/orders/{order['public_id']}/place",
            {"version": order["version"]},
            uuid.uuid4().hex,
        )
        bill = api.ok("POST", f"/orders/{order['public_id']}/invoice", {}, uuid.uuid4().hex)
        money_bills.append(bill)
        return bill  # type: ignore[no-any-return]

    def taken(bill: dict) -> tuple[list[dict], str]:
        now = api.ok("GET", f"/invoices/{bill['public_id']}/")
        return [p for p in now["payments"] if p["status"] == "COMPLETED"], now["status"]

    bill = real_bill()
    key = uuid.uuid4().hex
    full = {"payments": [{"method": "CASH", "amount": bill["amount_due"], "tendered": "2000"}]}
    results = together(
        5, lambda i: api.call("POST", f"/invoices/{bill['public_id']}/payments", full, key)
    )
    codes = sorted(r[0] for r in results)
    payments, state = taken(bill)
    changes = {r[1]["change"] for r in results if r[0] == 201}
    check(
        "same payment sent 5x at once",
        set(codes) <= {201, 409} and 201 in codes and len(payments) == 1 and state == "PAID",
        f"statuses {codes}, payments {len(payments)}, bill {state}, change {sorted(changes)}",
    )

    bill = real_bill()
    upi = {"payments": [{"method": "UPI", "amount": bill["amount_due"], "reference": "check"}]}
    results = together(
        2,
        lambda i: api.call(
            "POST", f"/invoices/{bill['public_id']}/payments", upi, uuid.uuid4().hex
        ),
    )
    codes = sorted(r[0] for r in results)
    loser = next((r[1] for r in results if r[0] == 409), {})
    payments, state = taken(bill)
    check(
        "two cashiers take one bill at once",
        codes == [201, 409]
        and loser.get("error", {}).get("code") == "payment_exceeds_due"
        and len(payments) == 1,
        f"statuses {codes}, payments {len(payments)}, bill {state}",
    )

    # Undo the money: reverse the payments (same day, drawer open), then void the bills
    # and end their orders.
    money_orders = {b["order"] for b in money_bills}
    for bill in money_bills:
        for payment in taken(bill)[0]:
            api.ok(
                "POST",
                f"/payments/{payment['public_id']}/reverse",
                {"reason": "concurrency check"},
                uuid.uuid4().hex,
            )
        api.ok(
            "POST",
            f"/invoices/{bill['public_id']}/void",
            {"reason": "concurrency check", "then": "END", "food_made": False},
            uuid.uuid4().hex,
        )
    if opened_drawer:
        expected = api.ok("GET", f"/cash-sessions/{drawer['public_id']}/")["expected_cash"]
        api.ok(
            "POST",
            f"/cash-sessions/{drawer['public_id']}/close",
            {"counted_cash": expected, "notes": "concurrency check"},
            uuid.uuid4().hex,
        )

    # 9-10. Stock (Sprint 5 task 5.9, edge case I1): parallel sales of one recipe.
    if args.consumptions:
        stock_check(api, outlet, item, args.consumptions, draft, check)

    # The paid takeaways close once their food is ready.
    for public_id in [d["public_id"] for d in drafts]:
        for ticket in api.ok("GET", f"/kitchen/tickets/?order={public_id}&status=all")["results"]:
            if ticket["status"] != "READY":
                api.call(
                    "POST", f"/kitchen/tickets/{ticket['public_id']}/status", {"status": "READY"}
                )
    still_open = [
        d["order_no"]
        for d in (api.ok("GET", f"/orders/{p}/") for p in made if p not in money_orders)
        if d["invoice"] and d["status"] != "CLOSED"
    ]
    check("zero bills close when ready", not still_open, f"open: {still_open or 'none'}")

    # Clean up: cancel what can be cancelled, void the rest.
    for public_id in made:
        current = api.ok("GET", f"/orders/{public_id}/")
        if current["status"] in ("DRAFT", "PLACED", "ACCEPTED"):
            api.call(
                "POST",
                f"/orders/{public_id}/cancel",
                {"reason": "concurrency check"},
                uuid.uuid4().hex,
            )
        elif current["status"] in ("PREPARING", "READY", "SERVED"):
            api.call(
                "POST",
                f"/orders/{public_id}/void",
                {"reason": "concurrency check", "food_made": False},
                uuid.uuid4().hex,
            )
    for ticket in api.ok("GET", "/kitchen/tickets/?status=NEW&page_size=100")["results"]:
        if ticket["kind"] == "CANCEL" and ticket["order"] in made:
            api.call("POST", f"/kitchen/tickets/{ticket['public_id']}/status", {"status": "DONE"})
    print(f"cleaned up {len(made)} orders")
    return 1 if failures else 0


def _on_hand(
    api: Api, outlet: str, ingredient_ids: set[str], field: str = "on_hand"
) -> dict[str, Decimal]:
    rows = api.ok("GET", f"/inventory/stock/?outlet={outlet}&page_size=100")["results"]
    found = {r["ingredient"]: Decimal(r[field]) for r in rows}
    return {i: found.get(i, Decimal(0)) for i in ingredient_ids}


def _movements_since(api: Api, outlet: str, ingredient: str, last_seen: str | None) -> list[dict]:
    """This ingredient's movements after ``last_seen`` (a public id), oldest first."""
    path: str | None = f"/inventory/movements/?outlet={outlet}&ingredient={ingredient}&limit=200"
    newer: list[dict] = []
    while path:
        page = api.ok("GET", path)
        for movement in page["results"]:
            if movement["public_id"] == last_seen:
                return newer[::-1]
            newer.append(movement)
        nxt = page.get("next")
        path = nxt[nxt.index("/api/v1") + len("/api/v1") :] if nxt else None
    return newer[::-1]


def stock_check(
    api: Api,
    outlet: str,
    item: dict,
    n: int,
    draft: Callable[..., dict],
    check: Callable[[str, bool, str], None],
) -> None:
    """9. n orders of the item placed at once: each ingredient goes down by exactly
    n x its per-plate quantity, and every movement's balance_after continues from the one
    before (no lost update). 10. The n orders cancelled at once: stock is back exactly."""
    recipes = api.ok("GET", f"/inventory/recipes/?menu_item={item['public_id']}")["results"]
    recipe = next((r for r in recipes if r["variant"] is None), None)
    if recipe is None:
        check("parallel consumption", False, f"{item['short_code']} has no recipe (seed one)")
        return
    per_plate: dict[str, Decimal] = {}
    for line in recipe["lines"]:
        per_plate[line["ingredient"]] = per_plate.get(line["ingredient"], Decimal(0)) + Decimal(
            line["base_quantity"]
        )
    before = _on_hand(api, outlet, set(per_plate))
    # Earlier checks (and earlier runs) sell this item for good; top up what n sales need
    # so an outlet on BLOCK doesn't refuse them.
    cost = _on_hand(api, outlet, set(per_plate), "avg_cost")
    short = [
        {"ingredient": i, "quantity": str(q * n - before[i] + q), "rate": str(cost[i])}
        for i, q in per_plate.items()
        if before[i] < q * n
    ]
    if short:
        api.ok(
            "POST",
            "/inventory/receipts/",
            {"outlet": outlet, "supplier_name": "Concurrency check top-up", "lines": short},
            uuid.uuid4().hex,
        )
        before = _on_hand(api, outlet, set(per_plate))
    last_seen = {}
    for ingredient in per_plate:
        newest = api.ok(
            "GET", f"/inventory/movements/?outlet={outlet}&ingredient={ingredient}&limit=1"
        )["results"]
        last_seen[ingredient] = newest[0]["public_id"] if newest else None

    orders = [draft() for _ in range(n)]
    results = together(
        n,
        lambda i: api.call(
            "POST",
            f"/orders/{orders[i]['public_id']}/place",
            {"version": orders[i]["version"]},
            uuid.uuid4().hex,
        ),
    )
    statuses = sorted({r[0] for r in results})
    after = _on_hand(api, outlet, set(per_plate))
    problems: list[str] = []
    for ingredient, qty in per_plate.items():
        moves = _movements_since(api, outlet, ingredient, last_seen[ingredient])
        sales = [m for m in moves if m["movement_type"] == "SALE_CONSUMPTION"]
        expected = before[ingredient] - qty * n
        if after[ingredient] != expected:
            problems.append(
                f"{ingredient[:8]} {before[ingredient]}->{after[ingredient]} != {expected}"
            )
        if len(sales) != n:
            problems.append(f"{ingredient[:8]} {len(sales)} SALE movements")
        running = Decimal(moves[0]["balance_after"]) - Decimal(moves[0]["quantity"]) if moves else 0
        for m in moves:
            running += Decimal(m["quantity"])
            if Decimal(m["balance_after"]) != running:
                problems.append(f"{ingredient[:8]} chain breaks at {m['public_id'][:8]}")
                break
    check(
        f"{n} parallel sales of {item['short_code']} (I1)",
        statuses == [200] and not problems,
        f"statuses {statuses}, {len(per_plate)} ingredients"
        + (f": {'; '.join(problems)}" if problems else ", balances exact, ledger chained"),
    )

    results = together(
        n,
        lambda i: api.call(
            "POST",
            f"/orders/{orders[i]['public_id']}/cancel",
            {"reason": "concurrency check"},
            uuid.uuid4().hex,
        ),
    )
    statuses = sorted({r[0] for r in results})
    restored = _on_hand(api, outlet, set(per_plate))
    off = {i[:8]: f"{before[i]}->{restored[i]}" for i in per_plate if restored[i] != before[i]}
    check(
        f"{n} parallel cancels restore stock",
        statuses == [200] and not off,
        f"statuses {statuses}, " + (f"off: {off}" if off else "every balance back exactly"),
    )


if __name__ == "__main__":
    sys.exit(main())
