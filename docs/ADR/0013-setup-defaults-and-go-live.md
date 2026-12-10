# ADR 0013: Set-up defaults, placeholder details and the go-live checklist

- Status: Accepted
- Date: 2026-12-09
- Build plan: §7 (Setup), §4 Sprint 2 tasks 2.1–2.4 and 2.7, decision D2 ("seed with placeholders, block go-live"), §13 go-live checklist
- Code: `apps/tenant/restaurant/migrations/0002_tenant_defaults.py`, `apps/tenant/restaurant/services.py` (`ensure_outlet_setup`, `go_live_checklist`), `apps/tenant/restaurant/management/commands/seed_desi_rasoi.py`

## Context

Every restaurant needs some rows before it can do anything:
- a profile;
- a GST configuration;
- tax categories;
- per-outlet settings;
- a default kitchen station;
- an invoice series.

Desi Rasoi's real legal details (GSTIN, legal name, FSSAI number, registration type) haven't been supplied yet. Wrong tax set-up means wrong bills, and the plan says the tax categories are templates to be checked by an accountant, not tax advice.

## Decision

**One path for defaults.**
- Tenant-wide defaults come from a **data migration** (`restaurant/0002_tenant_defaults`): the profile, the GST configuration (Regular, prices exclusive of tax, from 1 July 2017) and three template tax categories. It runs in each tenant schema, so existing tenants get them on upgrade and new tenants get them from their first `migrate` during provisioning.
- Per-outlet defaults come from `ensure_outlet_setup(outlet)`: settings with the §16 defaults, a default "Kitchen" station, and this year's invoice and credit-note series. Provisioning, `create_outlet` and the invoice-series screen call it, and it is safe to run again.
- There is no "fixture" or "initial data" command that a new tenant could miss.

**Templates, clearly labelled.**

| Template | SAC | CGST | SGST | IGST |
| --- | --- | --- | --- | --- |
| Restaurant service 5% | 996331 | 2.5 | 2.5 | 5 |
| Restaurant service 18% (with ITC) | 996331 | 9 | 9 | 18 |
| Nil-rated / exempt 0% | | 0 | 0 | 0 |

- Each is marked `is_template` and shown as "Template — verify with your accountant".
- Editing a template removes the mark: the owner has made it their own.

**Placeholders, not blanks.**
- `seed_desi_rasoi` fills the legal name, GSTIN, FSSAI number and phone with obviously fake values (`23AAAAA0000A1Z5`, `10000000000000`, `+91 00000 00000`, "(sample legal name)").
- It lists those fields in `RestaurantProfile.placeholder_fields`. A field leaves the list as soon as someone saves a real value in it.
- Screens and the checklist show which fields are still placeholders.

**Tax verification is a deliberate act.**
- An owner or admin ticks "Tax set-up verified with our accountant" (`POST settings/tax-verification`). This stores who and when.
- **Any** change to a tax configuration, category or rate clears it again, and the clearing is audited (`settings.tax_verification_cleared`, with the reason).

**Go-live checklist** (`GET settings/go-live/`). These are required:

| Code | Passes when |
| --- | --- |
| `business_details` | Legal name, address, state and phone are filled in |
| `gstin` | GSTIN present and valid for the state (skipped for Unregistered) |
| `fssai` | A 14-digit FSSAI licence number is entered |
| `no_placeholders` | No placeholder fields left |
| `tax_verified` | Tax set-up verified |
| `invoice_series` | Every active outlet has this year's invoice series |
| `menu` | At least one active item in an active category |
| `stations` | Every active outlet has a default kitchen station |
| `manager_pins` | At least one active member whose role can approve voids (`billing.void`) has an approval PIN |

`tables` (at least one table) is recommended, not required: takeaway-only outlets exist. `ready` is true when every required check passes.

The checklist **reports**; it doesn't yet block anything. Sprint 4 makes invoice issue refuse to run while `ready` is false, except in a demo/training mode. Until then, the demo can be used freely.

## Consequences

- Desi Rasoi can be demonstrated in full straight from `seed_desi_rasoi`. Its checklist correctly says it isn't ready, and names the three remaining items: placeholders, tax verification, a manager PIN.
- Changing a default for **new** tenants means a new data migration or a change to `ensure_outlet_setup`, never an edit of the old migration.
- Nothing here is tax advice. The templates are a starting point and the product says so in every place they appear.
