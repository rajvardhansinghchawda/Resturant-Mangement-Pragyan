# Restaurant OS documentation

Start here. This folder explains what the system is, how it's built, why it's built that way, and what has been done so far.

## Reading order for someone new

1. **[Sprint 0 report](sprints/SPRINT_0.md)**: what was built first, why, how to check it works, and what went wrong along the way. Read this first.
2. **[Sprint 1 report](sprints/SPRINT_1.md)**: restaurants (tenants) created by provisioning, sign-in, roles and permissions, outlet access, manager PIN, audit log, and the sign-in screens.
3. **[Sprint 2 report](sprints/SPRINT_2.md)**: restaurant set-up (profile, outlets, tables, kitchen stations, GST, invoice numbering, outlet rules), the menu, CSV import, the Desi Rasoi demo seed, and the Settings and Menu screens.
4. **[Sprint 3 report](sprints/SPRINT_3.md)**: taking orders and running the kitchen: orders, KOTs per station, the kitchen display, cancel and void with a manager's PIN, table states, idempotency keys, and the POS, Orders and Kitchen screens.
   Then **[Sprint 4](sprints/SPRINT_4.md)** (billing, payments, refunds, the cash drawer) and **[Sprint 5](sprints/SPRINT_5.md)** (inventory: stock, recipes, automatic consumption, wastage and counts).
5. **[Architecture](ARCHITECTURE.md)**: the services, how a request travels through them, how tenants are kept apart, and where code goes.
6. **[Development guide](DEVELOPMENT.md)**: set up a machine, run the stack, create restaurants and staff, run the tests, add new code, fix common problems.
7. **[Sign-in, permissions, approvals and audit](AUTH_AND_PERMISSIONS.md)**: how access control works, and the code to write when you add an endpoint.
8. **[API contract](API_CONTRACT.md)**: the rules every endpoint follows (errors, money, pagination, request IDs, versions and 409s, health checks) and the list of endpoints so far.
9. **[Decision records (ADRs)](ADR/)**: one short file per important decision, with the reasons and the options turned down.
10. **[Build status](BUILD_STATUS.md)**: the official progress log, with the real output of every gate check.

## Product and planning documents (repo root)

| Document | What it is |
| --- | --- |
| [PRD](../PRD%20—%20Multi-Tenant%20Restaurant%20Management%20SaaS%20(1).md) | The full product specification. The long version of everything. |
| [Phase 1 build plan](../Restaurant_OS_Phase1_Core_POS_Build_Plan.md) | What to build first, in what order (sprints 0–6), with edge cases and "done when" rules. Section numbers like "§6.4" in code comments refer to this plan unless they say "PRD". |
| [Competitor analysis](../Competitor%20Analysis%20—%20Restaurant%20OS.md) | Why some features were pulled into Phase 1. |

## Words used across these docs

| Word | Meaning |
| --- | --- |
| Tenant | One restaurant business. It gets its own PostgreSQL schema and its own subdomain (e.g. `desirasoi.localhost`). |
| Public schema | The shared part of the database: the tenant list, domains and user accounts. |
| Outlet | One physical branch inside a tenant. |
| KOT | Kitchen Order Ticket: the slip that tells a kitchen station what to cook. |
| Business date | The trading day an order belongs to. With a 04:00 cutoff, an order at 00:40 counts for the previous day (ADR 0004). |
| Gate | The check a sprint must pass before the next one starts. Results go into BUILD_STATUS.md. |
| ADR | Architecture Decision Record: a short note of a decision and why it was made. |
| Idempotency key | A unique ID sent with a write (e.g. "send to kitchen", "take payment") so a retried request can't run twice. Made when the person starts the action and reused for every retry (ADR 0014). |
| Health check | A URL or command that says whether a service is working; Docker uses them to know when the stack is ready. |
| Provisioning | Creating a new restaurant: its schema, roles, first outlet and owner account, in recorded steps that can be resumed if one fails. |
| Membership | The link between a person (one account) and a restaurant, with one role. A person can be a member of several restaurants. |
| Role | One of OWNER, ADMIN, MANAGER, CASHIER, KITCHEN, WAITER, INVENTORY. Decides which permission codes a person has. |
| Permission code | A named right such as `orders.create` or `billing.void`. Codes ending in `.request` mean "may ask for it with a manager's PIN". |
| Outlet access | Which outlets a person works at. Owner and Admin see all; everyone else only theirs. |
| Manager PIN | A 4–6 digit code a manager types on a cashier's device to approve one action (void, cancel after KOT, complimentary). |
| Audit log | The record of who did what and when. It can only be added to, never changed or deleted. |
| 86 | Kitchen slang for "sold out". An item that is 86'd is switched off at one outlet until someone switches it back on. |
| Short code | A few letters that identify a menu item, e.g. `PBM` for Paneer Butter Masala. Unique per restaurant, ignoring case; cashiers type it to find the item. |
| Variant | A size or form of one item with its own price, e.g. Veg Biryani Half ₹150 / Full ₹220. |
| Modifier | An option added to an item, sometimes with a price change, e.g. "Extra cheese +₹30". Modifiers come in groups with a minimum and maximum number of choices. |
| Kitchen station | A place in the kitchen that cooks some items (Tandoor, Beverages). Each outlet has one default station; KOTs are split by station. |
| GSTIN | The 15-character GST registration number. Its first two digits are the state code. |
| FSSAI | The 14-digit food licence number printed on every bill. |
| HSN/SAC | The tax classification code of goods (HSN) or services (SAC); restaurant service is SAC 996331. |
| Financial year (FY) | The Indian tax year, 1 April to 31 March, written `2026-27`. Invoice numbers restart each FY. |
| Effective date | The day from which a tax rate or tax set-up applies. Rates are never edited in place for the past; a new rate starts on a new date. |
| Placeholder | An obviously fake value (e.g. a sample GSTIN) put in by the demo seed so screens work. Go-live stays blocked until it is replaced. |
| Template (tax) | A starting tax category the system provides, labelled "verify with your accountant". It isn't tax advice. |
| Go-live checklist | The list of things that must be true before a restaurant takes real orders (real GSTIN, tax checked, numbering set, menu, PINs). Shown under Settings. |
| Version (of an object) | A counter on every editable record. A save must name the version it was based on; if someone saved in between, it is refused with `409 concurrent_update` instead of overwriting their change. |
| Order statuses | `DRAFT` (being taken, not sent) → `PLACED` (sent, numbered) → `ACCEPTED` → `PREPARING` → `READY` → `SERVED` → `CLOSED` (paid, Sprint 4); or `CANCELLED` (before cooking) / `VOIDED` (after). |
| Place | Send a draft to the kitchen for the first time. It gets its order number (per outlet, per business day) and one KOT per station. |
| Add-on KOT | A later KOT for items added to an order already in the kitchen. An order that was ready or served goes back to preparing. |
| Cancel slip (CANCEL KOT) | A KOT that tells a station to stop making items that were cancelled. Printed and shown like any KOT, marked CANCEL. |
| Cancel vs void | Cancel: before the kitchen starts (no cost). Void: after it started (a walk-out, a complaint); needs a manager, and records whether the food was made. |
| Bump | Clearing a finished ticket off the kitchen display (status DONE). |
| Kitchen display (KDS) | The kitchen screen: live tickets oldest first, coloured amber and red as they age, tapped to Start, Ready and Bump. |
| Reprint | Any print of a KOT after the first. It says REPRINT and is written to the audit log. |
| Hold | Park an order (e.g. a takeaway the customer will finish later). It keeps its table and items; resume it from the POS. |
| Floor | All tables of an outlet with their state: FREE, OCCUPIED (an open order), and from Sprint 4 BILL_PRINTED. Worked out from orders, never stored. |
| Snapshot | A copy of the menu data (name, price, modifiers, tax) taken onto an order line when it is added, so later menu changes don't alter it. |
