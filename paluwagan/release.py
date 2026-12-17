"""Release queues: who gets money first, and who is held back.

Two queues share the rules: loan requests (money going out during the year) and the
year-end payout (each member's final amount). Each queue has its own order:
  fcfs      first come, first served (request date; for the payout, when they joined)
  manual    officers set the order (positions, moved up and down in the app)
  rotation  a fixed turn list agreed at the start of the year; anyone not on it comes after
Holds stop a release until they're cleared (an officer can still release with a reason):
  overdue   a loan of theirs is behind on payments
  savings   a member with months that have no savings credited, up to last month
  bank      a payment they made was logged but isn't on the bank statements
  manual    an officer put them on hold, with a reason
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Callable

from .coop import coop_summary, loan_views
from .db import CoopDB, dec

ORDER_MODES = {"fcfs": "First come, first served", "manual": "Officers set the order", "rotation": "Fixed rotation"}
DEFAULTS = {"order_loans": "fcfs", "order_payout": "rotation", "hold_overdue": "1", "hold_savings": "1",
            "hold_bank": "1", "hold_bank_days": "60"}
HOLD_KINDS = {"overdue": "Overdue loan", "savings": "Missing savings", "bank": "Payment not in bank", "manual": "On hold"}


def settings(db: CoopDB) -> dict[str, str]:
    return {k: db.setting(k, v) for k, v in DEFAULTS.items()}


@dataclass
class Hold:
    kind: str           # overdue / savings / bank / manual
    text: str
    hold_id: int | None = None      # manual holds only


@dataclass
class QueueItem:
    id: int
    member_id: int
    name: str
    kind: str           # member / non-member
    status: str         # waiting / released / cancelled
    holds: list[Hold] = field(default_factory=list)
    place: int = 0      # 1-based place among the waiting ones (0 when done)
    next_up: bool = False
    row: dict = field(default_factory=dict)


def _months_due(year: int, today: date) -> range:
    if year < today.year:
        return range(1, 13)
    if year > today.year:
        return range(1, 1)
    return range(1, today.month)       # this month isn't late yet


def holds_by_member(db: CoopDB, today: date | None = None,
                    bank_word: Callable[[str], str] | None = None) -> dict[int, list[Hold]]:
    """Every reason each person is held right now. bank_word(entry id) -> 'in bank' / 'not in bank' / ''
    (None when there are no statements: then the bank rule can't apply)."""
    today = today or date.today()
    st = settings(db)
    out: dict[int, list[Hold]] = {}
    add = lambda mid, h: out.setdefault(mid, []).append(h)  # noqa: E731
    if st["hold_overdue"] == "1":
        for v in loan_views(db, today):
            if v.status == "overdue" and v.loan.member_id:
                add(v.loan.member_id, Hold("overdue", f"Loan of {v.loan.released:%d %b %Y} is {v.months_behind} "
                                           f"month{'s' if v.months_behind != 1 else ''} behind (₱{v.behind:,.2f})"))
    if st["hold_savings"] == "1":
        year = int(db.meta("coop_year", today.year))
        sav = db.savings()
        due = _months_due(year, today)
        for m in db.members("member"):
            missing = [mo for mo in due if not sav.get(m.id, {}).get((year, mo))]
            if missing:
                names = ", ".join(date(2000, mo, 1).strftime("%b") for mo in missing)
                add(m.id, Hold("savings", f"No savings credited for {names} {year}"))
    if st["hold_bank"] == "1" and bank_word is not None:
        try:
            days = int(st["hold_bank_days"])
        except ValueError:
            days = 60
        for t in db.transactions():
            if not t["member_id"] or not t["date"] or Decimal(t["amount_in"]) <= 0:
                continue
            if t["type"].lower() not in ("savings", "loan payments"):
                continue
            if (today - date.fromisoformat(t["date"])).days > days:
                continue
            if bank_word(t["id"]) == "not in bank":
                add(t["member_id"], Hold("bank", f"₱{dec(t['amount_in']):,.2f} {t['type'].lower()} logged "
                                                 f"{date.fromisoformat(t['date']):%d %b} isn't on the bank statement"))
    for r in db.con.execute("SELECT * FROM holds WHERE lifted = ''"):
        add(r["member_id"], Hold("manual", r["reason"], r["id"]))
    return out


def _rotation(db: CoopDB) -> dict[int, int]:
    return {r[0]: r[1] for r in db.con.execute("SELECT member_id, position FROM rotation")}


def _order(items: list[QueueItem], mode: str, rot: dict[int, int], first_key) -> list[QueueItem]:
    if mode == "manual":
        return sorted(items, key=lambda x: (x.row["position"], first_key(x)))
    if mode == "rotation":
        big = 10 ** 9
        return sorted(items, key=lambda x: (rot.get(x.member_id, big), first_key(x)))
    return sorted(items, key=first_key)


def _place(items: list[QueueItem]) -> None:
    n, nxt = 0, False
    for x in items:
        if x.status != "waiting":
            continue
        n += 1
        x.place = n
        if not nxt and not x.holds:
            x.next_up = nxt = True


def loan_queue(db: CoopDB, holds: dict[int, list[Hold]]) -> list[QueueItem]:
    st, rot = settings(db), _rotation(db)
    names = {m.id: m for m in db.members()}
    items = []
    for r in db.con.execute("SELECT * FROM loan_requests"):
        m = names.get(r["member_id"])
        items.append(QueueItem(r["id"], r["member_id"], m.name if m else "?", m.kind if m else "", r["status"],
                               holds.get(r["member_id"], []) if r["status"] == "waiting" else [], row=dict(r)))
    waiting = _order([x for x in items if x.status == "waiting"], st["order_loans"], rot,
                     lambda x: (x.row["requested"], x.id))
    done = sorted((x for x in items if x.status != "waiting"), key=lambda x: (x.row["requested"], x.id), reverse=True)
    _place(waiting)
    return waiting + done


def payout_queue(db: CoopDB, year: int, holds: dict[int, list[Hold]]) -> list[QueueItem]:
    st, rot = settings(db), _rotation(db)
    rows = {x["id"]: x for x in coop_summary(db)["rows"]}
    items = []
    for r in db.con.execute("SELECT p.*, m.name, m.kind FROM payouts p JOIN members m ON m.id = p.member_id WHERE p.year = ?", (year,)):
        x = QueueItem(r["id"], r["member_id"], r["name"], r["kind"], r["status"],
                      holds.get(r["member_id"], []) if r["status"] == "waiting" else [], row=dict(r))
        if r["status"] == "waiting":
            s = rows.get(r["member_id"], {})
            x.row["final"] = s.get("final", Decimal("0"))
            x.row["breakdown"] = {k: s.get(k) for k in ("savings", "profit_share", "incentive", "loan_deductions")}
        items.append(x)
    waiting = _order([x for x in items if x.status == "waiting"], st["order_payout"], rot, lambda x: (x.member_id,))
    done = sorted((x for x in items if x.status != "waiting"), key=lambda x: (x.row["released"], x.id))
    _place(waiting)
    return waiting + done
