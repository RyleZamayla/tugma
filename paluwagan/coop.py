"""The coop's rules, worked out from the database.

Loans (confirmed with the coop): the term is in months and paid monthly.
    interest    = principal × rate (5%) × term
    total       = principal + interest + transfer charge    (an imported loan keeps the sheet's total)
    instalment  = total ÷ term, due one month after release, then monthly
    balance     = total − payments

Profit share (the Summary sheet's rules, with shares and officers counted, not typed in):
    loan profit        = interest on every loan of the coop year
    officer incentive  = 5% of loan profit, split equally between the officers
    share per head     = (loan profit − officer incentive) ÷ total members' shares
    member's final     = savings + shares × share per head (+ incentive) − unpaid loans
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .db import CoopDB, LoanRec, Member, PaymentRec, dec

ZERO = Decimal("0")
CENT = Decimal("0.01")


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def r2(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- loans
@dataclass
class LoanView:
    loan: LoanRec
    payments: list[PaymentRec]
    interest: Decimal
    total: Decimal
    paid: Decimal
    balance: Decimal
    instalment: Decimal
    due_date: date                 # last instalment
    due_so_far: Decimal            # what should have been paid by today
    behind: Decimal                # due so far − paid (0 if not behind)
    months_behind: int
    next_due: date | None
    status: str                    # paid / overdue / active
    expected_total: Decimal        # principal × (1 + rate × term) + charge
    notes: list[str] = field(default_factory=list)


def loan_view(ln: LoanRec, pays: list[PaymentRec], today: date) -> LoanView:
    term = max(ln.term, 1)
    interest = r2(ln.principal * ln.rate * term)
    expected = ln.principal + interest + ln.charge
    total = ln.total or expected
    paid = sum((p.amount for p in pays), ZERO)
    balance = total - paid
    inst = r2(total / term)
    due_dates = [add_months(ln.released, k) for k in range(1, term + 1)]
    n_due = sum(1 for dd in due_dates if dd <= today)
    due_so_far = total if n_due >= term else min(total, inst * n_due)
    behind = max(ZERO, due_so_far - paid) if balance > 0 else ZERO
    months_behind = 0
    if behind > 0:
        months_behind = min(n_due, int((behind / inst).to_integral_value(rounding="ROUND_CEILING")) if inst else n_due)
    nxt = next((dd for dd in due_dates if dd > today), None) if balance > 0 else None
    status = "paid" if balance <= 0 else "overdue" if behind > 0 else "active"
    notes = []
    if total != expected:
        notes.append(f"The recorded total ₱{total:,.2f} isn't principal × {ln.rate * 100:g}% × {term} months"
                     f"{' + charge' if ln.charge else ''} (₱{expected:,.2f}).")
    if balance < 0:
        notes.append(f"Paid ₱{-balance:,.2f} more than the total.")
    if any(p.date is None for p in pays):
        notes.append(f"{sum(1 for p in pays if p.date is None)} payment(s) have no date (imported from the Loans sheet).")
    return LoanView(ln, pays, total - ln.principal - ln.charge, total, paid, balance, inst, due_dates[-1],
                    due_so_far, behind, months_behind, nxt, status, expected, notes)


def loan_views(db: CoopDB, today: date | None = None) -> list[LoanView]:
    today = today or date.today()
    by_loan: dict[int, list[PaymentRec]] = defaultdict(list)
    for p in db.payments():
        by_loan[p.loan_id].append(p)
    return [loan_view(ln, by_loan.get(ln.id, []), today) for ln in db.loans()]


# ---------------------------------------------------------------- coop summary
def coop_summary(db: CoopDB, today: date | None = None) -> dict:
    today = today or date.today()
    year = int(db.meta("coop_year", today.year))
    officer_rate = Decimal(db.meta("officer_rate", "0.05"))
    members = db.members()
    sav = db.savings()
    loans = loan_views(db, today)

    saved = {m.id: sum((v for (y, _), v in sav.get(m.id, {}).items() if y == year), ZERO) for m in members}
    savings_total = sum(saved.values(), ZERO)
    year_loans = [v for v in loans if v.loan.released.year == year]
    profit = sum((v.interest for v in year_loans), ZERO)
    unpaid = sum((max(v.balance, ZERO) for v in loans), ZERO)
    officers = [m for m in members if m.officer and m.kind == "member"]
    incentive = r2(profit * officer_rate)
    per_officer = r2(incentive / len(officers)) if officers else ZERO
    shares = sum((m.shares for m in members if m.kind == "member"), ZERO)
    per_share = (profit - incentive) / shares if shares else ZERO

    owed: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for v in loans:
        if v.loan.member_id and v.balance > 0:
            owed[v.loan.member_id] += v.balance
    rows = []
    for m in members:
        if m.kind != "member":
            continue
        share = r2(m.shares * per_share)
        inc = per_officer if m.officer else ZERO
        rows.append({"id": m.id, "name": m.name, "shares": m.shares, "officer": m.officer, "savings": saved[m.id],
                     "profit_share": share, "incentive": inc, "total": saved[m.id] + share + inc,
                     "loan_deductions": owed[m.id], "final": saved[m.id] + share + inc - owed[m.id]})

    # cash on hand per admin: what each admin logged in minus out, every transaction
    coh: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for t in db.transactions():
        coh[t["admin"] or "(no admin)"] += dec(t["amount_in"]) - dec(t["amount_out"])
    total_funds = savings_total + profit
    expected_coh = total_funds - unpaid
    actual_coh = sum(coh.values(), ZERO)

    status = defaultdict(int)
    for v in loans:
        status[v.status] += 1
    sheet = db.meta_json("sheet_summary", {}) or {}
    return {
        "year": year, "members": len(rows), "non_members": sum(1 for m in members if m.kind == "non-member"),
        "savings": savings_total, "loan_profit": profit, "officer_incentive": incentive, "officers": len(officers),
        "per_officer": per_officer, "shares": shares, "share_per_head": r2(per_share),
        "unpaid": unpaid, "total_funds": total_funds, "expected_coh": expected_coh,
        "actual_coh": actual_coh, "coh_by_admin": dict(sorted(coh.items())), "coh_diff": actual_coh - expected_coh,
        "loans": {"count": len(loans), "active": status["active"], "overdue": status["overdue"], "paid": status["paid"],
                  "released": sum((v.loan.principal for v in year_loans), ZERO),
                  "behind": sum((v.behind for v in loans), ZERO)},
        "rows": rows,
        "totals": {k: sum((r[k] for r in rows), ZERO)
                   for k in ("savings", "profit_share", "incentive", "total", "loan_deductions", "final")},
        "sheet": sheet,
        "rates": {"interest": Decimal(db.meta("interest_rate", "0.05")), "officer": officer_rate},
    }


# ---------------------------------------------------------------- one member
def member_statement(db: CoopDB, member_id: int, today: date | None = None) -> dict:
    today = today or date.today()
    m: Member | None = next((x for x in db.members() if x.id == member_id), None)
    if m is None:
        raise ValueError("No such member.")
    year = int(db.meta("coop_year", today.year))
    months = {mo: v for (y, mo), v in db.savings().get(member_id, {}).items() if y == year}
    loans = [v for v in loan_views(db, today) if v.loan.member_id == member_id]
    cs = coop_summary(db, today)
    row = next((r for r in cs["rows"] if r["id"] == member_id), None)
    txns = [t for t in db.transactions() if t["member_id"] == member_id]
    logged_savings = sum((dec(t["amount_in"]) for t in txns if t["type"].lower() == "savings"), ZERO)
    return {"member": m, "year": year, "months": months, "saved": sum(months.values(), ZERO),
            "logged_savings": logged_savings, "loans": loans, "summary": row, "transactions": txns}
