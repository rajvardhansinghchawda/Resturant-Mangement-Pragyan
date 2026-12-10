# ADR 0012: Invoice numbering now, and offline number blocks later

- Status: Accepted for online numbering (format decided 2026-12-10, Sprint 4.2); offline blocks proposed, not built (build plan §6.9 asks for this ADR now)
- Date: 2026-12-09, format section 2026-12-10
- Build plan: §10.2, §6.9, edge cases S3, S4, B13 · PRD §12.4, POS-16
- Code: `common/numbering.py`, `apps/tenant/restaurant/services.py` (`ensure_series`, `allocate_number`, `update_series_prefix`), `restaurant/migrations/0003_short_series_prefixes.py`, `apps/tenant/billing/services.py` (`issue_invoice`)

## Context

GST invoices need numbers that are unique within a financial year (1 April to 31 March), consecutive, and never reused. Two cashiers may issue at the same moment. A later phase adds offline billing, where a POS issues bills with no server to ask.

## Decision (built in Sprint 2)

- **One row per series:** `InvoiceSeries(outlet, kind, fy, prefix, next_number)`, unique on `(outlet, kind, fy)`. `kind` is `INVOICE` or `CREDIT_NOTE`; credit notes have their own series (PRD §12.4).
- **Taking a number:** `allocate_number(outlet, kind, at)` locks the row (`SELECT … FOR UPDATE`), reads `next_number`, adds 1 and saves. All of this happens inside the caller's transaction. If the invoice isn't saved, the transaction rolls back and the number is never used, so there are no gaps.
  - It is never `MAX()+1`, and never a Python counter.
- **Drafts have no number.** A number is given only at issue (Sprint 4), so abandoned bills leave no gaps.
- **Which financial year (S4):** taken from the moment of **issue**, in the outlet's time zone. An order opened at 23:50 on 31 March and billed at 00:10 on 1 April gets a new-year number.
  - This is the calendar date, not the business date (ADR 0004): GST years follow the calendar.
- **A new year** creates its series row on first use, starting at 1 with the previous year's prefix. Settings and provisioning also create the current year's rows, so they can be checked before the first bill.
- **Prefix:** see "The format" below.
  - The prefix can change only until the first number of that year is issued (S3: 409 `invalid_transition`). After that, it changes from the next year.
  - Every change is audited.

## The format (decided 2026-12-10, built in Sprint 4.2)

CGST Rule 46(b) limits an invoice's serial number to **16 characters** (letters, digits, `-` and `/`), unique within the financial year. The PRD's own example, `DRV/2026-27/000123`, is 18 characters, and `DRV-CN/2026-27/000007` is 21, so the PRD format could not be used.

**Decision (the owner chose "short FY, 5 digits"):** `PREFIX/YYYY/NNNNN`.

| | Example | Length |
| --- | --- | --- |
| Invoice | `DRV/2627/00123` | 14 |
| Credit note | `DRVC/2627/00007` | 15 |
| Longest possible | `AAAAA/2627/99999` | 16 |

- `YYYY` is the financial year in short form: 2026-27 is `2627`.
- **Prefix:** 1–5 characters `A–Z 0–9 -`, starting with a letter or digit (`common.numbering.PREFIX_PATTERN`).
  - The default comes from the outlet code: `MAIN` / `MAINC`, `VIJAYNAGAR` → `VIJAY` / `VIJAC`. The credit-note prefix is the invoice prefix cut to 4 characters plus `C`, or plus `R` when that would equal the invoice prefix (`ABCDC` → `ABCDR`).
  - The Desi Rasoi seed sets `DRV` and `DRVC`.
- **Prefixes are unique within a financial year across all of a restaurant's series.** With prefixes cut to 5 characters, two outlets could otherwise both get `VIJAY` and issue the same number. `ensure_series` picks a free one (`VIJA2`, `VIJA3`, …), and `update_series_prefix` refuses a prefix another series already uses that year.
- **A series holds 99,999 numbers a year.** `allocate_number` refuses the 100,000th with a clear message rather than make a 17-character number. A busy outlet that needs more gets a second prefix in a later release.
- Migration `restaurant 0003` renamed the prefixes of series that had not issued a number yet (all of them; no invoice existed). Series that had issued numbers would have been left alone.
- A test asserts that the longest possible number is 16 characters (`tests/test_setup_rules.py`).
- **Still to confirm:** the accountant signs off the format at go-live (item D2, "Invoice prefix and FY confirmed"). Only `format_number()` and the prefix rule would change.

The formats that were considered:

| Format | Example | Length |
| --- | --- | --- |
| Short FY, 5 digits | `DRV/2627/00123` | 14 (prefix ≤ 5) |
| No FY in the number (the FY is printed elsewhere on the bill; numbers restart each year) | `DRV/000123` | 10 (prefix ≤ 9) |
| Compact credit notes | `DRVC/2627/00007` | 15 |

The chosen format keeps the financial year visible in the number, which accountants and GST officers expect, at the cost of a short prefix.

## Proposed for offline billing (LATER, not built)

- When online, a POS device asks the server to **reserve a block**: `NumberBlock(series, device_id, start, end, issued_up_to)`. The series' `next_number` jumps past the block in the same locked transaction, so blocks never overlap.
- Offline, the device numbers bills from its block in order. When it syncs, each bill is sent with its number and the device's ID, under idempotency (§6.9). The server checks that the number is inside that device's block and not already used.
- A block is small (e.g. 50), and is topped up when half used.
- When the year changes, unused numbers from the old year's block are **void**: they are reported with a reason ("reserved for device X, not used") instead of being reused. GST allows gaps that are explained, but never reuse. Reports show these gaps.
- A device never invents numbers outside a block. If its block runs out while offline, it saves bills as "pending number" and numbers them on sync.

**Consequence for today's code:** nothing in the online path changes. `next_number` keeps its meaning ("the first number nobody has"), and a block is just a jump in it.

## Consequences

- PRD acceptance POS-16 (gap-controlled, safe under concurrency) is met by the lock and by the unique constraint on `(series, number)`. Since Sprint 4.2 it is also tested with real parallel requests: `tools/concurrency_check.py` bills 20 orders at the same moment and expects 20 consecutive numbers, then bills one order twice at once and expects one invoice.
- A failed issue rolls back the number with it (`tests/test_billing.py`, "full series rollback").
- Changing the prefix after the first invoice is impossible by design. Support can't "fix" a series mid-year either, except by a new outlet or a new year.
