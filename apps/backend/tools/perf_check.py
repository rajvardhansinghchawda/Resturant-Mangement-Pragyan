"""Server response times under load (build plan §14), against a running stack:

    docker compose exec -T backend python tools/perf_check.py --serve 3 \
        --password "$SMOKE_PASSWORD" --minutes 2

15 simulated devices (the plan's 3 outlets x 5) send --rate orders a minute (90 = 30 per
outlet) through create, add items, place, bill and cash payment, while kitchen screens
poll and the owner opens the dashboard. It prints the 95th percentile per request next to
the plan's target, and fails on any error or missed target.

All devices use the tenant's first outlet, which is harder on the database locks than
three separate outlets. Every order it makes is a real paid sale in that tenant, so point
it at a development tenant only.
"""

from __future__ import annotations

import argparse
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from collections import defaultdict
from typing import Any

from concurrency_check import Api

# Build plan §14, p95 server time in milliseconds.
TARGETS = {
    "place order": 500,
    "issue bill": 500,
    "record payment": 300,
    "kitchen poll": 200,
    "dashboard": 800,
}
DEVICES = 15


class Timings:
    def __init__(self) -> None:
        self.ms: dict[str, list[float]] = defaultdict(list)
        self.errors: list[str] = []
        self.lock = threading.Lock()

    def call(
        self, name: str, api: Api, method: str, path: str, body: Any = None, key: str | None = None
    ) -> Any:
        started = time.perf_counter()
        status, data = api.call(method, path, body, key)
        took = (time.perf_counter() - started) * 1000
        with self.lock:
            self.ms[name].append(took)
            if status >= 400:
                self.errors.append(f"{name}: {status} {str(data)[:200]}")
        return data if status < 400 else None


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * pct / 100))]


def one_order(t: Timings, api: Api, outlet: str, items: list[str]) -> None:
    order = t.call(
        "create order",
        api,
        "POST",
        "/orders/",
        {"outlet": outlet, "order_type": "TAKEAWAY", "public_id": str(uuid.uuid4())},
    )
    if order is None:
        return
    base = f"/orders/{order['public_id']}"
    order = t.call(
        "add items",
        api,
        "POST",
        f"{base}/items/",
        {"version": order["version"], "add": [{"menu_item": i} for i in items]},
    )
    if order is None:
        return
    placed = t.call(
        "place order",
        api,
        "POST",
        f"{base}/place",
        {"version": order["version"]},
        uuid.uuid4().hex,
    )
    if placed is None:
        return
    bill = t.call("issue bill", api, "POST", f"{base}/invoice", {}, uuid.uuid4().hex)
    if bill is None:
        return
    t.call(
        "record payment",
        api,
        "POST",
        f"/invoices/{bill['public_id']}/payments",
        {"payments": [{"method": "CASH", "amount": bill["amount_due"]}]},
        uuid.uuid4().hex,
    )


def run(args: argparse.Namespace) -> int:
    def device() -> Api:
        api = Api(args.base, f"{args.slug}.localhost")
        api.login(f"owner@{args.slug}.test", args.password)
        return api

    owner = device()
    outlet = owner.ok("GET", "/outlets/")["results"][0]["public_id"]
    menu = owner.ok("GET", "/menu/items/?page_size=100")["results"]
    plain = [
        i["public_id"]
        for i in menu
        if i["is_active"] and not i.get("variants") and not i.get("modifier_groups")
    ][:3]
    if not plain:
        print("No plain menu items; run seed_desi_rasoi first.")
        return 2
    drawer = owner.ok("GET", f"/cash-sessions/current?outlet={outlet}")["session"]
    opened = None
    if drawer is None:
        opened = owner.ok(
            "POST", "/cash-sessions/", {"outlet": outlet, "opening_cash": "0"}, uuid.uuid4().hex
        )

    devices = [device() for _ in range(DEVICES)]
    t = Timings()
    jobs: queue.Queue[int | None] = queue.Queue()
    stop = threading.Event()

    def till(api: Api) -> None:
        while jobs.get() is not None:
            one_order(t, api, outlet, plain)

    def screens() -> None:
        while not stop.is_set():
            t.call("kitchen poll", owner, "GET", f"/kitchen/tickets/?outlet={outlet}")
            t.call("dashboard", owner, "GET", f"/dashboard?outlet={outlet}")
            stop.wait(1)

    threads = [threading.Thread(target=till, args=(api,)) for api in devices]
    watcher = threading.Thread(target=screens)
    for thread in [*threads, watcher]:
        thread.start()
    total = max(1, int(args.rate * args.minutes))
    started = time.monotonic()
    for n in range(total):
        time.sleep(max(0.0, started + n * 60 / args.rate - time.monotonic()))
        jobs.put(n)
    for _ in threads:
        jobs.put(None)
    for thread in threads:
        thread.join()
    stop.set()
    watcher.join()
    elapsed = time.monotonic() - started

    if opened:
        found = owner.ok("GET", f"/cash-sessions/{opened['public_id']}/")
        owner.ok(
            "POST",
            f"/cash-sessions/{opened['public_id']}/close",
            {"counted_cash": found["totals"]["expected_cash"], "notes": "load test"},
            uuid.uuid4().hex,
        )

    print(f"{total} orders in {elapsed:.0f} s ({total * 60 / elapsed:.0f}/min), {DEVICES} devices")
    print(f"{'request':<16}{'count':>7}{'p50 ms':>9}{'p95 ms':>9}{'target':>9}")
    missed = []
    for name, values in t.ms.items():
        p95 = percentile(values, 95)
        target = TARGETS.get(name)
        if target is not None and p95 > target:
            missed.append(name)
        print(
            f"{name:<16}{len(values):>7}{percentile(values, 50):>9.0f}{p95:>9.0f}"
            f"{target if target is not None else '-':>9}"
        )
    print(f"errors: {len(t.errors)}")
    for line in t.errors[:10]:
        print("  " + line)
    if missed:
        print("over target: " + ", ".join(missed))
    return 1 if t.errors or missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Response times under load (build plan §14).")
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--slug", default="desirasoi")
    parser.add_argument("--password", default=os.environ.get("SMOKE_PASSWORD", ""))
    parser.add_argument("--rate", type=int, default=90, help="orders per minute")
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--serve", type=int, default=0, metavar="WORKERS")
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
        return run(args)
    finally:
        server.terminate()
        server.wait(timeout=30)


if __name__ == "__main__":
    sys.exit(main())
