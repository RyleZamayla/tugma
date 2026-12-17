"""Import the Paluwagan workbook into the coop database (once, while moving off the spreadsheet).

    plan = read_workbook(path)      # reads everything, changes nothing
    plan.report                     # what was found and what doesn't add up
    apply(plan, folder, backup)     # writes tugma.db (an existing one is backed up first)

Read: Trans (every row, ids kept as R<row>), Savings (members, shares, monthly savings),
Loans (every loan and its payments), Summary (shares used for profit share, officers, the
sheet's own totals to compare with). The Bank Accounts and Final sheets hold account and
phone numbers the app doesn't need, so they are never read. The workbook is never changed.
"""
from __future__ import annotations

import re
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

import openpyxl

from .crosscheck import Loan, SavingsRow, _tok, load_loans, load_savings, loans_check
from . import audit
from .db import DB_FILE, CoopDB, dec, iso, money, seed_users
from .ledger import LedgerEntry, load_ledger

ZERO = Decimal("0")
INTEREST_RATE = Decimal("0.05")     # per month
OFFICER_RATE = Decimal("0.05")      # of gross loan profit, shared by the officers
SKIPPED_SHEETS = ("Bank Accounts", "Final")


# ---------------------------------------------------------------- names
def _same(a: str, b: str) -> bool:
    """Same person for importing: written the same, or the same words ('Ate Nena' / 'Nena').
    A shorter form ('Liza' / 'Liza friend') is NOT enough here."""
    na, nb = " ".join(a.lower().split()), " ".join(b.lower().split())
    if not na or not nb:
        return False
    return na == nb or (bool(_tok(a)) and _tok(a) == _tok(b))


def _find(name: str, names: list[str]) -> str | None:
    hits = [n for n in names if _same(name, n)]
    exact = [n for n in hits if " ".join(n.lower().split()) == " ".join(name.lower().split())]
    return exact[0] if exact else hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- the plan
@dataclass
class Check:
    level: str          # good / warn / info
    title: str
    detail: str = ""


@dataclass
class PlanMember:
    name: str
    kind: str
    shares: Decimal
    officer: bool
    note: str = ""


@dataclass
class PlanLoan:
    loan: Loan
    borrower: str               # member name it's filed under
    term: int
    payments: list[dict]        # {amount, date, txn}
    release_txns: list[str]     # the Trans release row(s); more than one when released in parts


@dataclass
class Plan:
    workbook: str
    year: int
    members: list[PlanMember]
    ledger: list[LedgerEntry]
    txn_member: dict[str, str]                 # R<row> -> member name
    savings: dict[str, dict[int, Decimal]]     # member -> month (0 = initial) -> amount
    loans: list[PlanLoan]
    sheet: dict                                # the Summary sheet's own figures
    report: list[Check] = field(default_factory=list)

    def counts(self) -> dict:
        return {"members": sum(1 for m in self.members if m.kind == "member"),
                "non_members": sum(1 for m in self.members if m.kind == "non-member"),
                "transactions": len(self.ledger), "loans": len(self.loans),
                "payments": sum(len(x.payments) for x in self.loans),
                "savings_months": sum(1 for v in self.savings.values() for a in v.values() if a)}


class _NoBank:
    """Just enough of a recon Result for loans_check() to link loans to Trans rows without a bank."""
    def __init__(self, ledger):
        self.ledger_all, self.ledger_scope, self.ignored_ledger = ledger, [], {}

    def match_for_ledger(self):
        return {}


def _summary_sheet(wb, path: Path) -> dict:
    """Member rows (shares, officer incentive, loan deductions) and the coop totals, as the sheet has them."""
    out = {"members": {}, "totals": {}, "divisor": None}
    if "Summary" not in wb.sheetnames:
        return out
    ws = wb["Summary"]
    rows = list(ws.iter_rows(min_row=1, max_row=120, values_only=True))
    hdr = [str(c).strip().lower() if c is not None else "" for c in rows[0]] if rows else []
    col = {k: hdr.index(k) for k in ("members", "shares", "officer incentive", "loan deductions") if k in hdr}
    if "members" in col:
        for r in rows[1:]:
            r = list(r) + [None] * 20
            n = r[col["members"]]
            if not isinstance(n, str) or not n.strip() or n.strip().lower() == "total":
                continue
            num = lambda k: dec(r[col[k]]) if k in col and isinstance(r[col[k]], (int, float)) else ZERO  # noqa: E731
            out["members"][n.strip()] = {"shares": num("shares"), "incentive": num("officer incentive"),
                                         "deductions": num("loan deductions")}
    labels = {"coop savings": "savings", "loan profit": "loan_profit", "share/head": "share_per_head",
              "officer incentive": "officer_incentive", "unpaid loans": "unpaid", "expected coh": "expected_coh"}
    for r in rows[:30]:
        if len(r) > 2 and isinstance(r[1], str) and r[1].strip().lower() in labels and isinstance(r[2], (int, float)):
            out["totals"][labels[r[1].strip().lower()]] = money(r[2])
    with warnings.catch_warnings():     # the divisor is only visible in the formula
        warnings.simplefilter("ignore")
        wf = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        for r in wf["Summary"].iter_rows(min_row=1, max_row=30, max_col=3, values_only=True):
            if isinstance(r[1], str) and r[1].strip().lower() == "share/head" and isinstance(r[2], str):
                m = re.search(r"/\s*(\d+(?:\.\d+)?)\s*$", r[2])
                out["divisor"] = m.group(1) if m else None
    finally:
        wf.close()
    return out


def _year(wb, ledger) -> int:
    if "Savings" in wb.sheetnames:
        for r in wb["Savings"].iter_rows(min_row=1, max_row=3, values_only=True):
            for c in r:
                m = re.search(r"\b(20\d\d)\b", str(c or ""))
                if m:
                    return int(m.group(1))
    ds = [l.date for l in ledger if l.date]
    return max(ds).year if ds else date.today().year


# ---------------------------------------------------------------- read
def read_workbook(path: str | Path, sheet: str = "Trans") -> Plan:
    path = Path(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        raise ValueError(f"{path.name} has no '{sheet}' sheet")
    ledger = load_ledger(path, sheet)
    sav: list[SavingsRow] = load_savings(path)
    loans: list[Loan] = load_loans(path)
    sm = _summary_sheet(wb, path)
    year = _year(wb, ledger)
    wb.close()
    rep: list[Check] = []

    # members: everyone on the Savings sheet; shares as the Summary sheet uses them for profit share
    members: list[PlanMember] = []
    sm_names = list(sm["members"])
    share_diff = 0
    for s in sav:
        k = _find(s.member, sm_names)
        row = sm["members"].get(k) if k else None
        shares = row["shares"] if row and row["shares"] else s.shares
        if row and row["shares"] and row["shares"] != s.shares:
            share_diff += 1
        members.append(PlanMember(s.member, "member", shares, bool(row and row["incentive"])))
    names = [m.name for m in members]

    # borrowers who aren't members (or aren't on the Savings sheet) become their own records
    plan_loans: list[PlanLoan] = []
    for ln in loans:
        who = _find(ln.name, names)
        if who is None:
            kind = "member" if ln.membership.lower().startswith("member") else "non-member"
            note = "On the Loans sheet as a Member, but not on the Savings sheet." if kind == "member" else ""
            members.append(PlanMember(ln.name, kind, ZERO, False, note))
            names.append(ln.name)
            who = ln.name
        try:
            t = Decimal(ln.term)
            term = int(t) if t == int(t) and t > 0 else 0
        except Exception:  # noqa: BLE001
            term = 0
        plan_loans.append(PlanLoan(ln, who, term, [], []))

    # each Trans row -> member (only when the name is clearly one person)
    txn_member = {}
    for l in ledger:
        m = _find(l.member, names) if l.member else None
        if m:
            txn_member[l.id] = m

    # release rows: the same linking the Cross-checks page used, without the bank
    lc = loans_check(_NoBank(ledger), loans)
    for pl, x in zip(plan_loans, lc["loans"]):
        pl.release_txns = x["trans"].split(",") if x["trans"] else []

    # payment dates: the Loans sheet has amounts only; take dates from 'Loan Payments' rows in Trans
    pays = sorted((l for l in ledger if l.type.lower() == "loan payments" and l.direction == "in" and l.date),
                  key=lambda l: (l.date, l.row))
    used: set[str] = set()
    linked = 0
    for pl in sorted(plan_loans, key=lambda p: (p.loan.released or date.min, p.loan.row)):
        for amt in pl.loan.payments:
            hit = next((l for l in pays if l.id not in used and txn_member.get(l.id) == pl.borrower
                        and l.amount == amt and pl.loan.released and l.date >= pl.loan.released), None)
            if hit:
                used.add(hit.id)
                linked += 1
            pl.payments.append({"amount": amt, "date": hit.date if hit else None, "txn": hit.id if hit else None})

    savings = {s.member: dict(s.months) for s in sav}
    plan = Plan(path.name, year, members, ledger, txn_member, savings, plan_loans, sm, rep)

    # ---------------- the report
    c = plan.counts()
    rep.append(Check("info", "What will be imported",
                     f"{c['members']} members, {c['non_members']} non-member borrowers, {c['transactions']} Trans entries, "
                     f"{c['loans']} loans with {c['payments']} payments, savings for {year}."))
    tot_sav = sum((v for m in savings.values() for v in m.values()), ZERO)
    profit = sum((p.loan.total - p.loan.principal - p.loan.charge for p in plan_loans), ZERO)
    unpaid = sum((p.loan.balance for p in plan_loans), ZERO)
    for key, label, mine in (("savings", "Coop savings", tot_sav), ("loan_profit", "Loan profit", profit),
                             ("unpaid", "Unpaid loans", unpaid)):
        theirs = sm["totals"].get(key)
        if theirs is None:
            continue
        if dec(theirs) == mine:
            rep.append(Check("good", f"{label} agrees with the Summary sheet", f"₱{mine:,.2f}"))
        else:
            rep.append(Check("warn", f"{label} differs from the Summary sheet",
                             f"Imported ₱{mine:,.2f}, the sheet shows ₱{dec(theirs):,.2f}."))

    shares_counted = sum((m.shares for m in members if m.kind == "member"), ZERO)
    shares_savings = sum((s.shares for s in sav), ZERO)
    officers = sum(1 for m in members if m.officer)
    div = sm["divisor"]
    detail = f"Members' shares add up to {shares_counted:g}"
    if shares_savings != shares_counted:
        detail += f" (the Savings sheet's Shares column adds up to {shares_savings:g}; {share_diff} member(s) differ)"
    if div and Decimal(div) != shares_counted:
        detail += (f". The Summary sheet divides loan profit by a typed-in {div}, so its share per head is lower than "
                   f"the app's. The app divides by the members' shares")
        rep.append(Check("warn", "Total shares differ from the Summary sheet", detail + "."))
    else:
        rep.append(Check("good", "Total shares", detail + "."))
    rep.append(Check("info" if officers else "warn", f"{officers} officer(s)",
                     "Members with an officer incentive on the Summary sheet. The incentive (5% of loan profit) is split "
                     "between them." if officers else "No officer incentive found on the Summary sheet."))

    bad_total = [p for p in plan_loans if p.term and
                 (p.loan.principal * (1 + INTEREST_RATE * p.term) + p.loan.charge).quantize(Decimal("0.01")) != p.loan.total]
    if bad_total:
        rep.append(Check("warn", f"{len(bad_total)} loan(s) don't follow principal × 5% × term",
                         "Kept as the sheet has them: " + ", ".join(f"Loans row {p.loan.row}" for p in bad_total) + "."))
    bad_term = [p for p in plan_loans if not p.term]
    if bad_term:
        rep.append(Check("warn", f"{len(bad_term)} loan(s) with an unclear term",
                         ", ".join(f"Loans row {p.loan.row} ('{p.loan.term}')" for p in bad_term) + "."))
    bad_bal = [p for p in plan_loans if p.loan.total - p.loan.paid != p.loan.balance]
    if bad_bal:
        rep.append(Check("warn", f"{len(bad_bal)} loan(s) where balance ≠ total − payments",
                         "The app works the balance out from the payments: "
                         + ", ".join(f"Loans row {p.loan.row}" for p in bad_bal) + "."))
    n_pay = sum(len(p.payments) for p in plan_loans)
    rep.append(Check("good" if linked == n_pay else "info", f"Payment dates: {linked} of {n_pay} found in Trans",
                     "The Loans sheet only has payment amounts. Dates come from matching 'Loan Payments' rows in Trans; "
                     "the rest are imported without a date." if linked != n_pay else ""))
    no_rel = [p for p in plan_loans if not p.release_txns]
    if no_rel:
        rep.append(Check("info", f"{len(no_rel)} loan(s) with no release row in Trans",
                         "Often logged under a different name or amount. They're shown on the Loans page."))
    if lc["releases_not_on_loans_sheet"]:
        rep.append(Check("info", f"{len(lc['releases_not_on_loans_sheet'])} release row(s) in Trans with no loan",
                         "Imported as transactions; shown on the Loans page."))
    logged_sav = defaultdict(lambda: ZERO)
    for l in ledger:
        if l.type.lower() == "savings" and l.direction == "in" and l.id in txn_member:
            logged_sav[txn_member[l.id]] += l.amount
    diff_members = [s.member for s in sav if sum(s.months.values(), ZERO) != logged_sav.get(s.member, ZERO)]
    if diff_members:
        rep.append(Check("info", f"{len(diff_members)} member(s): Savings sheet ≠ Savings rows in Trans",
                         "Both are imported as they are. Each member's page shows credited vs logged."))
    unnamed = sum(1 for l in ledger if l.member and l.id not in txn_member)
    if unnamed:
        rep.append(Check("info", f"{unnamed} Trans entries with a name that isn't clearly one member",
                         "Imported with the name as written; they can be assigned later."))
    rep.append(Check("info", "Not imported: " + ", ".join(SKIPPED_SHEETS),
                     "These sheets hold bank account and phone numbers. The app doesn't need them, so they aren't read."))
    return plan


# ---------------------------------------------------------------- write
def apply(plan: Plan, folder: str | Path, backup: Callable[[Path], None] | None = None, user: str = "Tugma") -> Path:
    """Write the plan to <folder>/tugma.db. An existing database is handed to backup() (moved away) first."""
    folder = Path(folder)
    dbp = folder / DB_FILE
    if dbp.exists():
        if backup is None:
            raise FileExistsError(f"{dbp} already exists")
        backup(dbp)
    tmp = folder / (DB_FILE + ".importing")
    if tmp.exists():
        tmp.unlink()
    db = CoopDB(tmp)
    try:
        with db.con:
            ids = {}
            for m in plan.members:
                cur = db.con.execute("INSERT INTO members(name, kind, shares, officer, note, source) VALUES(?,?,?,?,?, 'import')",
                                     (m.name, m.kind, money(m.shares), int(m.officer), m.note))
                ids[m.name] = cur.lastrowid
            for l in plan.ledger:
                who = plan.txn_member.get(l.id)
                db.con.execute(
                    "INSERT INTO transactions(id, date, date_raw, type, member, member_id, admin, amount_in, amount_out,"
                    " checked, note, source, source_row) VALUES(?,?,?,?,?,?,?,?,?,?,?, 'import', ?)",
                    (l.id, iso(l.date), l.date_raw, l.type, l.member, ids.get(who) if who else None, l.admin,
                     money(l.deposit), money(l.withdrawal), int(l.checked), l.note, l.row))
            for name, months in plan.savings.items():
                for mo, amt in months.items():
                    if amt:
                        db.con.execute("INSERT INTO savings_credits(member_id, year, month, amount, source)"
                                       " VALUES(?,?,?,?, 'import')", (ids[name], plan.year, mo, money(amt)))
            for p in plan.loans:
                ln = p.loan
                cur = db.con.execute(
                    "INSERT INTO loans(borrower, member_id, membership, released, principal, term, rate, charge, total,"
                    " release_txn, source, source_row) VALUES(?,?,?,?,?,?,?,?,?,?, 'import', ?)",
                    (ln.name, ids[p.borrower], ln.membership, iso(ln.released), money(ln.principal), p.term or 1,
                     str(INTEREST_RATE), money(ln.charge), money(ln.total),
                     p.release_txns[0] if p.release_txns else None, ln.row))
                lid = cur.lastrowid
                for t in p.release_txns:
                    db.con.execute("UPDATE transactions SET loan_id = ? WHERE id = ?", (lid, t))
                for k, x in enumerate(p.payments, start=1):
                    db.con.execute("INSERT INTO loan_payments(loan_id, seq, amount, date, transaction_id, source)"
                                   " VALUES(?,?,?,?,?, 'import')", (lid, k, money(x["amount"]), iso(x["date"]), x["txn"]))
                    if x["txn"]:
                        db.con.execute("UPDATE transactions SET loan_id = ? WHERE id = ?", (lid, x["txn"]))
            db.set_meta("imported_from", plan.workbook)
            db.set_meta("imported_at", datetime.now().isoformat(timespec="seconds"))
            db.set_meta("coop_year", str(plan.year))
            db.set_meta("interest_rate", str(INTEREST_RATE))
            db.set_meta("officer_rate", str(OFFICER_RATE))
            db.set_meta("sheet_summary", {"totals": plan.sheet["totals"], "divisor": plan.sheet["divisor"]})
            db.set_meta("import_report", [c.__dict__ for c in plan.report])
            seed_users(db.con, user)
            audit.baseline(db.con, user, "import", f"Imported from {plan.workbook}: "
                           + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in plan.counts().items()))
    finally:
        db.close()
    tmp.replace(dbp)
    return dbp
