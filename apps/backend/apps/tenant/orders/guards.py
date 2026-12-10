"""Plug the orders module into the outlet and table deactivation checks (S5, S6)."""

from __future__ import annotations

from typing import Any

from apps.tenant.outlets import guards


def outlet_has_open_orders(outlet: Any) -> str | None:
    from apps.tenant.orders.models import TERMINAL, Order, OrderStatus

    count = (
        Order.objects.filter(outlet=outlet)
        .exclude(status__in=[*TERMINAL, OrderStatus.DRAFT])
        .count()
    )
    if count:
        verb = "orders are" if count != 1 else "order is"
        return f"{count} {verb} still open. Close or cancel them first."
    return None


def table_has_open_order(table: Any) -> str | None:
    from apps.tenant.orders.models import TERMINAL, Order

    order = Order.objects.filter(table=table).exclude(status__in=TERMINAL).first()
    if order is not None:
        label = f"#{order.order_no}" if order.order_no else "a draft order"
        return f"Table {table.code} has an open order ({label})."
    return None


def install() -> None:
    if outlet_has_open_orders not in guards._checks["outlet"]:
        guards.register("outlet", outlet_has_open_orders)
    if table_has_open_order not in guards._checks["table"]:
        guards.register("table", table_has_open_order)
