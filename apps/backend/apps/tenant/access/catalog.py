"""Permission codes and the default role matrix (build plan §3, PRD §8.2-8.3).

Permissions are DATA: each tenant has ``Role`` and ``RolePermission`` rows, seeded from
this file at provisioning and re-synced by ``manage.py sync_roles``. The backend checks
the stored rows on every request, never the frontend's idea of what a role can do.

Naming:
- ``<area>.<action>`` is the permission to do something directly.
- ``<code>.request`` lets a user ASK for that action; it then needs a manager PIN from
  someone who holds ``<code>`` for that outlet (build plan §3 "Approval flow"). These are
  the "request" cells of the plan's table; the "approve" cells are the plain code.

Adding a permission: add it to PERMISSIONS, to the roles that should have it, to the
test table in tests/test_role_matrix.py, then run ``manage.py sync_roles``.
"""

from __future__ import annotations

from apps.shared.identity.models import Role

# code -> what it allows (shown in docs and, later, in a roles screen)
PERMISSIONS: dict[str, str] = {
    # Orders and kitchen
    "orders.view": "See orders",
    "orders.create": "Create orders and add items",
    "orders.send_kot": "Send orders to the kitchen",
    "orders.mark_served": "Mark items or orders served",
    "orders.cancel_before_kot": "Cancel an item that hasn't gone to the kitchen",
    "orders.cancel_after_kot": "Cancel an item / void after it went to the kitchen",
    "orders.cancel_after_kot.request": "Ask a manager to cancel after KOT",
    "kitchen.view": "See kitchen tickets",
    "kitchen.update_status": "Change kitchen ticket status",
    # Billing
    "billing.discount.apply": "Apply a discount up to your own limit",
    "billing.discount.above_limit": "Apply or approve a discount above the cashier limit",
    "billing.settle": "Issue bills and take payments",
    "billing.void": "Void an invoice or refund it",
    "billing.void.request": "Ask a manager to void or refund an invoice",
    "billing.complimentary": "Issue a complimentary (zero) bill",
    "billing.complimentary.request": "Ask a manager for a complimentary bill",
    "cash_session.own": "Open and close your own cash drawer session",
    "cash_session.manage": "Open and close any cash drawer session",
    # Menu
    "menu.view": "See the menu and prices",
    "menu.edit": "Edit the menu and prices",
    "menu.availability": "Mark items unavailable (86) and back",
    # Inventory
    "inventory.view": "See ingredients and recipes",
    "inventory.manage": "Edit ingredients and recipes",
    "inventory.receive": "Receive goods and enter opening stock",
    "inventory.wastage.record": "Record wastage",
    "inventory.wastage.approve": "Approve wastage above the threshold",
    "inventory.adjust": "Adjust stock and post stock counts",
    "inventory.adjust.approve": "Approve stock adjustments above the threshold",
    # Reports, dashboard, audit
    "dashboard.view": "See the owner dashboard",
    "reports.view": "See sales reports (managers: their outlets only)",
    "reports.own_session": "See reports for your own cash session",
    "reports.inventory": "See inventory reports",
    "audit.view": "See the audit log (managers: their outlets only)",
    # Settings and people
    "settings.manage": "Change tax, invoice series, outlets and other settings",
    "users.manage": "Add staff, change roles and outlets, deactivate staff",
}

_ORDERS_FRONT = {
    "orders.view",
    "orders.create",
    "orders.send_kot",
    "orders.mark_served",
    "orders.cancel_before_kot",
}
_MANAGER_APPROVALS = {
    "orders.cancel_after_kot",
    "billing.discount.above_limit",
    "billing.void",
    "billing.complimentary",
    "inventory.wastage.approve",
    "inventory.adjust.approve",
}

_MANAGER = {
    *_ORDERS_FRONT,
    *_MANAGER_APPROVALS,
    "kitchen.view",
    "kitchen.update_status",
    "billing.discount.apply",
    "billing.settle",
    "cash_session.own",
    "cash_session.manage",
    "menu.view",
    "menu.availability",
    "inventory.view",
    "inventory.receive",
    "dashboard.view",
    "reports.view",
    "reports.inventory",
    "audit.view",
}

# Owner and Admin hold every code. Admin's one difference ("not Owner") is a rule in
# the membership service: only an Owner may grant, change or remove the Owner role.
_EVERYTHING = set(PERMISSIONS) - {c for c in PERMISSIONS if c.endswith(".request")}

DEFAULT_ROLES: dict[str, set[str]] = {
    Role.OWNER: set(_EVERYTHING),
    Role.ADMIN: set(_EVERYTHING),
    Role.MANAGER: _MANAGER,
    Role.CASHIER: {
        *_ORDERS_FRONT,
        "orders.cancel_after_kot.request",
        "billing.discount.apply",
        "billing.settle",
        "billing.void.request",
        "billing.complimentary.request",
        "cash_session.own",
        "menu.view",
        "reports.own_session",
    },
    Role.KITCHEN: {
        "kitchen.view",
        "kitchen.update_status",
        "menu.view",
        "menu.availability",
        "inventory.view",
        "inventory.wastage.record",
    },
    Role.WAITER: {
        *_ORDERS_FRONT,
        "orders.cancel_after_kot.request",
        "kitchen.view",
        "menu.view",
    },
    Role.INVENTORY: {
        "menu.view",
        "inventory.view",
        "inventory.manage",
        "inventory.receive",
        "inventory.wastage.record",
        "inventory.adjust",
        "reports.inventory",
    },
}


def _check_catalog() -> None:
    for role, codes in DEFAULT_ROLES.items():
        unknown = codes - set(PERMISSIONS)
        if unknown:
            raise RuntimeError(f"Role {role} has unknown permission codes: {sorted(unknown)}")
    for code in PERMISSIONS:
        if code.endswith(".request") and code.removesuffix(".request") not in PERMISSIONS:
            raise RuntimeError(f"{code} has no matching approval permission")


_check_catalog()
