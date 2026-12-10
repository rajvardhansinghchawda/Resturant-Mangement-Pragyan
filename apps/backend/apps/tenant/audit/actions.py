"""Audit action codes. One constant per kind of event; later sprints add their own
(menu.price_changed, billing.void, inventory.adjusted, ...). Build plan §6.10."""

# Sign-in (PRD AUTH-12)
LOGIN = "auth.login"
LOGIN_FAILED = "auth.login_failed"
LOGIN_LOCKED = "auth.login_locked"
LOGOUT = "auth.logout"
PASSWORD_RESET_REQUESTED = "auth.password_reset_requested"  # noqa: S105  (a name, not a secret)
PASSWORD_RESET = "auth.password_reset"  # noqa: S105
PASSWORD_CHANGED = "auth.password_changed"  # noqa: S105

# People and permissions
MEMBER_ADDED = "member.added"
MEMBER_ROLE_CHANGED = "member.role_changed"
MEMBER_OUTLETS_CHANGED = "member.outlets_changed"
MEMBER_DEACTIVATED = "member.deactivated"
MEMBER_REACTIVATED = "member.reactivated"
ROLES_SYNCED = "access.roles_synced"

# Manager PIN (build plan §3)
PIN_SET = "pin.set"
PIN_LOCKED = "pin.locked"

# Tenant set-up
TENANT_PROVISIONED = "tenant.provisioned"

# Restaurant set-up (Sprint 2, build plan §6.10)
PROFILE_UPDATED = "settings.profile_updated"
TAX_VERIFIED = "settings.tax_verified"
TAX_VERIFICATION_CLEARED = "settings.tax_verification_cleared"
TAX_CONFIG_CREATED = "settings.tax_config_created"
TAX_CONFIG_UPDATED = "settings.tax_config_updated"
TAX_CATEGORY_CREATED = "settings.tax_category_created"
TAX_CATEGORY_UPDATED = "settings.tax_category_updated"
TAX_RATE_CREATED = "settings.tax_rate_created"
TAX_RATE_UPDATED = "settings.tax_rate_updated"
INVOICE_SERIES_UPDATED = "settings.invoice_series_updated"
INVOICE_SERIES_CREATED = "settings.invoice_series_created"
OUTLET_SETTINGS_UPDATED = "settings.outlet_settings_updated"
OUTLET_CREATED = "outlet.created"
OUTLET_UPDATED = "outlet.updated"
OUTLET_DEACTIVATED = "outlet.deactivated"
OUTLET_REACTIVATED = "outlet.reactivated"
AREA_CREATED = "outlet.area_created"
AREA_UPDATED = "outlet.area_updated"
TABLE_CREATED = "outlet.table_created"
TABLE_UPDATED = "outlet.table_updated"
STATION_CREATED = "outlet.station_created"
STATION_UPDATED = "outlet.station_updated"

# Menu (build plan §8: price changes and 86 toggles are always audited)
MENU_CATEGORY_CREATED = "menu.category_created"
MENU_CATEGORY_UPDATED = "menu.category_updated"
MENU_ITEM_CREATED = "menu.item_created"
MENU_ITEM_UPDATED = "menu.item_updated"
MENU_PRICE_CHANGED = "menu.price_changed"
MENU_AVAILABILITY_CHANGED = "menu.availability_changed"
MENU_OUTLET_ITEM_UPDATED = "menu.outlet_item_updated"
MENU_MODIFIER_GROUP_CREATED = "menu.modifier_group_created"
MENU_MODIFIER_GROUP_UPDATED = "menu.modifier_group_updated"
MENU_IMPORTED = "menu.imported"

# Orders and kitchen (Sprint 3, build plan §6.10: item cancel after KOT, voids, reprints)
ORDER_CANCELLED = "order.cancelled"
ORDER_VOIDED = "order.voided"
ORDER_ITEM_CANCELLED = "order.item_cancelled"
ORDER_TABLE_MOVED = "order.table_moved"
KOT_REPRINTED = "kot.reprinted"

# Billing (Sprint 4, build plan §6.10: discount, void, refund; §10.9: reprint)
INVOICE_ISSUED = "billing.invoice_issued"
INVOICE_REPRINTED = "billing.invoice_reprinted"
DISCOUNT_APPLIED = "billing.discount_applied"
INVOICE_COMPLIMENTARY = "billing.invoice_complimentary"
INVOICE_VOIDED = "billing.invoice_voided"
PAYMENT_RECORDED = "billing.payment_recorded"
PAYMENT_REVERSED = "billing.payment_reversed"
CREDIT_NOTE_ISSUED = "billing.credit_note_issued"
CREDIT_NOTE_REPRINTED = "billing.credit_note_reprinted"
SESSION_OPENED = "cash.session_opened"
SESSION_CLOSED = "cash.session_closed"
CASH_MOVEMENT = "cash.movement"

# Inventory (Sprint 5, build plan §6.10: stock adjustments, wastage, stock count post)
INGREDIENT_CREATED = "inventory.ingredient_created"
INGREDIENT_UPDATED = "inventory.ingredient_updated"
INGREDIENT_LEVELS_UPDATED = "inventory.levels_updated"
UNIT_CREATED = "inventory.unit_created"
RECIPE_CREATED = "inventory.recipe_created"
RECIPE_UPDATED = "inventory.recipe_updated"
MODIFIER_RECIPE_UPDATED = "inventory.modifier_recipe_updated"
OPENING_STOCK_POSTED = "inventory.opening_stock_posted"
GOODS_RECEIVED = "inventory.goods_received"
WASTAGE_RECORDED = "inventory.wastage_recorded"
STOCK_ADJUSTED = "inventory.stock_adjusted"
STOCK_COUNT_STARTED = "inventory.count_started"
STOCK_COUNT_POSTED = "inventory.count_posted"
STOCK_COUNT_CANCELLED = "inventory.count_cancelled"
STOCK_NEGATIVE_OVERRIDE = "inventory.negative_stock_override"

# Day-end (Sprint 6, build plan §11)
DAY_CLOSED = "day.closed"
DAY_REPORT_PRINTED = "day.report_printed"
