"""Invoice and credit-note numbers (build plan §10.2, PRD §12.4, ADR 0012).

    DRV/2627/00123        invoice
    DRVC/2627/00007       credit note

- GST Rule 46(b) allows at most 16 characters (letters, digits, ``-`` and ``/``) in the
  serial number. The format is ``PREFIX/YYYY/NNNNN``: a prefix of 1-5 characters, the
  financial year written short (2026-27 -> ``2627``) and 5 digits, so the longest
  number is exactly 16 characters. A series holds at most 99,999 numbers a year.
- The Indian financial year runs 1 April to 31 March. It is taken from the moment the
  document is ISSUED, in the outlet's time zone (edge case S4), not from when the order
  was opened. The database keeps the long form (``fy = "2026-27"``).
- Numbers are given only at issue, never to drafts, so there are no gaps from abandoned
  bills. The series row is locked (SELECT ... FOR UPDATE) while a number is taken, so two
  cashiers issuing at the same moment get consecutive numbers, never the same one.
- The first issue in a new financial year creates that year's series row, starting at 1
  with the same prefix as the year before.

``allocate_number`` lives in ``apps.tenant.restaurant.services``; this module holds the
pure rules so they can be tested without a database.
"""

from __future__ import annotations

import re
from datetime import date

MAX_NUMBER_LENGTH = 16  # CGST Rule 46(b)
PREFIX_MAX = 5
NUMBER_DIGITS = 5
MAX_NUMBER = 10**NUMBER_DIGITS - 1
PREFIX_PATTERN = re.compile(rf"^[A-Z0-9][A-Z0-9-]{{0,{PREFIX_MAX - 1}}}$")


def financial_year(on: date) -> str:
    """'2026-27' for any date from 1 Apr 2026 to 31 Mar 2027."""
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def financial_year_start(fy: str) -> date:
    return date(int(fy[:4]), 4, 1)


def short_fy(fy: str) -> str:
    """'2026-27' -> '2627' (the form printed in document numbers)."""
    return f"{fy[2:4]}{fy[5:7]}"


def format_number(prefix: str, fy: str, number: int) -> str:
    return f"{prefix}/{short_fy(fy)}/{number:0{NUMBER_DIGITS}d}"


def prefix_errors(prefix: str) -> list[str]:
    if not PREFIX_PATTERN.match(prefix):
        return [
            f"Use 1-{PREFIX_MAX} capital letters, digits or hyphens, "
            "starting with a letter or digit."
        ]
    return []


def default_prefixes(stem: str) -> tuple[str, str]:
    """(invoice, credit note) prefixes from an outlet code or an old, longer prefix:
    'MAIN' -> ('MAIN', 'MAINC'); 'VIJAYNAGAR' -> ('VIJAY', 'VIJAC'); 'DRV-CN' is read
    as 'DRV'. The two always differ."""
    cleaned = re.sub(r"[^A-Z0-9-]", "", stem.upper())
    if cleaned.endswith("-CN"):
        cleaned = cleaned[:-3]
    invoice = cleaned.strip("-")[:PREFIX_MAX].rstrip("-") or "INV"
    credit = f"{invoice[: PREFIX_MAX - 1].rstrip('-')}C"
    if credit == invoice:  # 'ABCDC' would give 'ABCDC' again
        credit = f"{invoice[: PREFIX_MAX - 1].rstrip('-')}R"
    return invoice, credit
