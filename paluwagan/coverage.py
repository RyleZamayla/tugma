"""Which dates have a bank statement, and which don't.

The sheet's date range is split into periods:
  covered      – a statement covers these dates, so the sheet rows are checked
  unavailable  – the user told the app BPI can't provide a statement for these
                 dates (e.g. January 2026); rows are reported as "can't be checked"
  missing      – no statement and nothing said about it: ask for the PDF
  after        – after the latest statement (the next one isn't out yet)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .bank import Statement
from .ledger import LedgerEntry

ZERO = Decimal("0")
DAY = timedelta(days=1)


@dataclass
class Period:
    start: date
    end: date
    status: str                      # covered | unavailable | missing | after
    reason: str = ""                 # for unavailable: what the user said
    statement: str = ""              # for covered: the statement label
    rows: list[LedgerEntry] = field(default_factory=list)

    @property
    def sheet_in(self) -> Decimal:
        return sum((l.deposit for l in self.rows), ZERO)

    @property
    def sheet_out(self) -> Decimal:
        return sum((l.withdrawal for l in self.rows), ZERO)


def parse_unavailable(items: list[dict]) -> list[tuple[date, date, str]]:
    out = []
    for x in items or []:
        try:
            a, b = date.fromisoformat(x["start"]), date.fromisoformat(x["end"])
        except (KeyError, ValueError):
            continue
        out.append((min(a, b), max(a, b), x.get("reason", "")))
    return sorted(out)


def unavailable_reason(d: date | None, unavailable: list[tuple[date, date, str]]) -> str | None:
    if d is None:
        return None
    for a, b, why in unavailable:
        if a <= d <= b:
            return why or "BPI couldn't provide a statement"
    return None


def periods(statements: list[Statement], ledger: list[LedgerEntry],
            unavailable_items: list[dict]) -> list[Period]:
    """The sheet's whole date range (and every statement), split by coverage."""
    unav = parse_unavailable(unavailable_items)
    dated = [l.date for l in ledger if l.date]
    starts = dated + [s.period_start for s in statements] + [a for a, _, _ in unav]
    ends = dated + [s.period_end for s in statements] + [b for _, b, _ in unav]
    if not starts:
        return []
    first, last = min(starts), max(ends)
    latest_end = max((s.period_end for s in statements), default=None)

    def status_on(d: date) -> tuple[str, str]:
        for s in statements:
            if s.period_start <= d <= s.period_end:
                return "covered", s.label
        why = unavailable_reason(d, unav)
        if why:
            return "unavailable", why
        if latest_end and d > latest_end:
            return "after", ""
        return "missing", ""

    out: list[Period] = []
    d = first
    while d <= last:
        st, info = status_on(d)
        if out and out[-1].status == st and (st != "covered" or out[-1].statement == info) \
                and (st != "unavailable" or out[-1].reason == info) and out[-1].end + DAY == d:
            out[-1].end = d
        else:
            out.append(Period(d, d, st, reason=info if st == "unavailable" else "",
                              statement=info if st == "covered" else ""))
        d += DAY
    # merge adjacent covered statements into one stretch for display
    merged: list[Period] = []
    for p in out:
        if merged and p.status == merged[-1].status == "covered":
            merged[-1].end = p.end
            merged[-1].statement = ""
        else:
            merged.append(p)
    for l in ledger:
        if l.date:
            for p in merged:
                if p.start <= l.date <= p.end:
                    p.rows.append(l)
                    break
    return merged
