# ADR 0005: Extracting tax from tax-inclusive prices

- Status: Accepted, pending accountant confirmation (open decision D6)
- Date: 2026-12-08
- Build plan: §10.3 step 3, test vectors V2, V3, B20 · Change from PRD §12.2

## Context

When menu prices include GST, the bill must total exactly the menu price the customer saw. The PRD computes the taxable value first (`price ÷ (1 + rate)`, rounded) and then each tax component on it. Rounding twice can add a paisa:

₹99.00 incl. 5% (2.5% CGST + 2.5% SGST)
- PRD method: taxable 94.29, CGST 2.36, SGST 2.36 → **₹99.01** ✘

## Decision

Extract the components first, then derive the taxable value as the remainder:

1. Each component = `round_half_up(discounted_amount × component_rate ÷ (1 + total_rate), 2)`
2. `taxable = discounted_amount − Σ components`

₹99.00 → CGST 2.36, SGST 2.36, taxable 94.28 → **₹99.00** ✔ (vector V3)

Discounts apply to the tax-inclusive amount before extraction (B20).

## Consequences

- The line total always equals the displayed price; any rounding difference lands in the taxable value, never on the bill total.
- The taxable value can differ by up to a paisa from `price ÷ 1.05` computed directly. The owner's accountant must confirm this before go-live (checklist §15, decision D6). If they reject it, the alternative is the PRD method with the difference absorbed into round-off.
- Vectors V2 and V3 are release-blocking tests in `tests/tax_vectors/` (Sprint 4).
