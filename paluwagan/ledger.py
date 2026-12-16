"""Read the admin-logged ledger (the 'Trans' sheet) from the Paluwagan workbook.

Columns: A Date | B Transaction | C Member | D Admin | E Deposit (in)
         F Withdrawal (out) | G *Balance | H checked flag | I note
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

MONTH_WORDS = {m.lower(): i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}


@dataclass
class LedgerEntry:
    id: str            # "R<row>" – the spreadsheet row number, so people can find it
    row: int
    date: date | None
    date_raw: str
    type: str
    member: str
    admin: str
    deposit: Decimal
    withdrawal: Decimal
    sheet_balance: Decimal | None
    checked: bool
    note: str

    @property
    def amount(self) -> Decimal:
        return self.deposit if self.deposit else self.withdrawal

    @property
    def direction(self) -> str:
        return "in" if self.deposit else "out"


def _dec(v) -> Decimal:
    if v in (None, "", " "):
        return Decimal("0")
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except Exception:
        return Decimal("0")


def _to_date(v, year: int) -> tuple[date | None, str]:
    if isinstance(v, datetime):
        return v.date(), v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v, v.isoformat()
    if isinstance(v, str) and v.strip():
        s = v.strip()
        mi = MONTH_WORDS.get(s[:3].lower())
        if mi:   # e.g. "March" on monthly transfer-charge rows -> last day of month
            import calendar
            return date(year, mi, calendar.monthrange(year, mi)[1]), s
        return None, s
    return None, ""


def load_ledger(path: str | Path, sheet: str = "Trans", year: int | None = None) -> list[LedgerEntry]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb[sheet]
    out: list[LedgerEntry] = []
    for r_idx, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        r = list(r) + [None] * 10
        dep, wd = _dec(r[4]), _dec(r[5])
        if not dep and not wd:
            continue
        if year is None:
            year = r[0].year if isinstance(r[0], datetime) else date.today().year
        d, raw = _to_date(r[0], year)
        bal = r[6]
        note = " ".join(str(x) for x in (r[8], r[9]) if x not in (None, "", " "))
        out.append(LedgerEntry(
            id=f"R{r_idx}", row=r_idx, date=d, date_raw=raw,
            type=str(r[1] or "").strip(), member=str(r[2] or "").strip(),
            admin=str(r[3] or "").strip(), deposit=dep, withdrawal=wd,
            sheet_balance=_dec(bal) if isinstance(bal, (int, float)) else None,
            checked=bool(r[7]) if isinstance(r[7], bool) else False, note=note,
        ))
    wb.close()
    return out
