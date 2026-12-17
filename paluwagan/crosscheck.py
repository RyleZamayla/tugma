"""Cross-check the Trans sheet against the workbook's own Savings and Loans sheets.

Because the account also carries the account holder's personal money, the bank
alone can't say what the paluwagan *should* hold. The workbook has two more
independent records of that:

  Savings  – what each member is credited with, month by month
  Loans    – every loan released, with what the borrower has paid back

Each is compared with the Trans log, and each Trans row is followed through to
the bank (found / not in the bank / no statement for that date / set aside).
Nothing is ever written to the workbook.
"""
from __future__ import annotations

import itertools
import re
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import openpyxl

from .ledger import LedgerEntry, _dec
from .recon import Result

ZERO = Decimal("0")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
# honorifics only: "friend", "anak", "kapatid" name a *different* person ("Liza friend" isn't Liza)
TITLES = {"ate", "atty", "kuya", "tita", "tito", "mr", "mrs", "ms", "dr"}


# ---------------------------------------------------------------- names
def _tok(name: str) -> frozenset[str]:
    return frozenset(t for t in re.split(r"[^a-z]+", name.lower()) if len(t) > 1 and t not in TITLES)


def same_person(a: str, b: str) -> int:
    """3 = written the same, 2 = same words ('Liza-friend' / 'Liza friend', 'Ate Nena' / 'Nena'),
    1 = one is a shorter form of the other ('Carmen' / 'Carmen Reyes'), 0 = no."""
    na, nb = " ".join(a.lower().split()), " ".join(b.lower().split())
    if not na or not nb:
        return 0
    if na == nb:
        return 3
    ta, tb = _tok(a), _tok(b)
    if ta and tb and ta == tb:
        return 2
    if ta and tb and (ta <= tb or tb <= ta):
        return 1
    return 0


def map_names(names: list[str], targets: list[str]) -> dict[str, str]:
    """Each name -> the one target it clearly belongs to (an exact name wins; ties are left unmapped)."""
    out = {}
    for n in names:
        scored = [(same_person(n, t), t) for t in targets]
        best = max((s for s, _ in scored), default=0)
        hits = [t for s, t in scored if s == best and s > 0]
        if len(hits) == 1:
            out[n] = hits[0]
    return out


# ---------------------------------------------------------------- where a Trans row stands in the bank
def bank_status(r: Result, l: LedgerEntry, ml=None, scope=None) -> str:
    ml = ml if ml is not None else r.match_for_ledger()
    scope = scope if scope is not None else {x.id for x in r.ledger_scope}
    if l.id in ml:
        return "in bank"
    if l.id in r.ignored_ledger:
        return "set aside"
    if l.id not in scope:
        return "no statement"
    return "not in bank"


def _split(r: Result, rows: list[LedgerEntry]) -> dict[str, Decimal]:
    ml, scope = r.match_for_ledger(), {x.id for x in r.ledger_scope}
    d = defaultdict(lambda: ZERO)
    for l in rows:
        d[bank_status(r, l, ml, scope)] += l.amount
    return {k: d[k] for k in ("in bank", "not in bank", "no statement", "set aside")}


def _load(path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return openpyxl.load_workbook(path, data_only=True, read_only=True)


# ---------------------------------------------------------------- Savings sheet
@dataclass
class SavingsRow:
    member: str
    row: int
    shares: Decimal
    months: dict[int, Decimal]           # 0 = Initial, 1..12 = Jan..Dec
    total: Decimal


def load_savings(path, sheet: str = "Savings") -> list[SavingsRow]:
    wb = _load(path)
    if sheet not in wb.sheetnames:
        wb.close()
        return []
    rows = list(wb[sheet].iter_rows(values_only=True))
    wb.close()
    hdr_i, cols = None, {}
    for i, r in enumerate(rows[:10]):
        labels = [str(c).strip().lower() if c is not None else "" for c in r]
        if "jan" in labels:
            hdr_i = i
            for j, c in enumerate(labels):
                if c[:3] in MONTHS and len(c) <= 9:
                    cols[MONTHS.index(c[:3]) + 1] = j
                elif c == "initial":
                    cols[0] = j
                elif c == "shares":
                    cols["shares"] = j
            break
    if hdr_i is None:
        return []
    name_col = 1
    for r in rows[hdr_i:hdr_i + 3]:
        for j, c in enumerate(r):
            if isinstance(c, str) and c.strip().lower() == "members":
                name_col = j
    out = []
    for i, r in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
        r = list(r) + [None] * 20
        first = str(r[0] or "").strip().lower()
        if first.startswith("total"):
            break
        name = r[name_col]
        if not isinstance(name, str) or not name.strip() or name.strip().lower() == "members":
            continue
        months = {k: _dec(r[j]) for k, j in cols.items() if isinstance(k, int)}
        out.append(SavingsRow(name.strip(), i, _dec(r[cols["shares"]]) if "shares" in cols else ZERO,
                              months, sum(months.values(), ZERO)))
    return out


def savings_check(r: Result, savings: list[SavingsRow]) -> dict:
    """Per member: credited on the Savings sheet vs Savings deposits logged in Trans, and where those are in the bank."""
    trans = [l for l in r.ledger_all if l.type.lower() == "savings" and l.direction == "in"]
    trans_members = sorted({l.member for l in trans if l.member})
    sav_names = [s.member for s in savings]
    mapping = map_names(trans_members, sav_names)
    by_member: dict[str, list[LedgerEntry]] = defaultdict(list)
    unmapped: dict[str, list[LedgerEntry]] = defaultdict(list)
    for l in trans:
        (by_member[mapping[l.member]] if l.member in mapping else unmapped[l.member or "(blank)"]).append(l)
    out = []
    for s in savings:
        rows = by_member.get(s.member, [])
        logged = sum((l.amount for l in rows), ZERO)
        sp = _split(r, rows)
        names = sorted({l.member for l in rows})
        last_month = max((m for m, v in s.months.items() if m and v), default=0)
        out.append({
            "member": s.member, "row": s.row, "credited": s.total, "logged": logged,
            "diff": s.total - logged, "rows": len(rows), "trans_names": names,
            "months_credited": sum(1 for m, v in s.months.items() if m and v),
            "credited_to": MONTHS[last_month - 1].title() if last_month else "",
            **{k.replace(" ", "_"): v for k, v in sp.items()},
            "ids": [l.id for l in rows],
        })
    extra = []
    for name, rows in sorted(unmapped.items()):
        sp = _split(r, rows)
        extra.append({"member": name, "logged": sum((l.amount for l in rows), ZERO), "rows": len(rows),
                      **{k.replace(" ", "_"): v for k, v in sp.items()}, "ids": [l.id for l in rows]})
    tot = lambda xs, k: sum((x[k] for x in xs), ZERO)  # noqa: E731
    return {
        "members": out, "not_on_savings_sheet": extra,
        "totals": {"credited": tot(out, "credited"), "logged": tot(out, "logged") + tot(extra, "logged"),
                   "in_bank": tot(out, "in_bank") + tot(extra, "in_bank"),
                   "not_in_bank": tot(out, "not_in_bank") + tot(extra, "not_in_bank"),
                   "no_statement": tot(out, "no_statement") + tot(extra, "no_statement"),
                   "set_aside": tot(out, "set_aside") + tot(extra, "set_aside")},
    }


# ---------------------------------------------------------------- Loans sheet
@dataclass
class Loan:
    row: int
    released: date | None
    name: str
    membership: str
    principal: Decimal
    term: str
    total: Decimal          # principal + interest (+ charge), as the sheet works it out
    paid: Decimal           # 'Payments' column
    balance: Decimal
    charge: Decimal
    status: str
    payments: list[Decimal] = field(default_factory=list)


def load_loans(path, sheet: str = "Loans") -> list[Loan]:
    wb = _load(path)
    if sheet not in wb.sheetnames:
        wb.close()
        return []
    rows = list(wb[sheet].iter_rows(values_only=True))
    wb.close()
    hdr_i = next((i for i, r in enumerate(rows[:10])
                  if any(isinstance(c, str) and c.strip().lower() == "principal" for c in r)), None)
    if hdr_i is None:
        return []
    h = [str(c).strip().lower().rstrip("*") if c is not None else "" for c in rows[hdr_i]]

    def col(*names, default=None):
        for n in names:
            if n in h:
                return h.index(n)
        return default
    c_date = col("month", "released date", default=1)
    c_name, c_mem, c_prin = col("name", default=2), col("membership", default=3), col("principal", default=4)
    c_term, c_total, c_paid = col("term", default=5), col("total", default=8), col("payments", default=10)
    c_bal, c_chg, c_stat = col("balance", default=11), col("transfer charge", default=12), col("status", default=13)
    c_pay0 = col("1st", default=14)
    out = []
    for i, r in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
        r = list(r) + [None] * 30
        name, prin = r[c_name], r[c_prin]
        if not isinstance(name, str) or not name.strip() or not isinstance(prin, (int, float)) or not prin:
            continue
        d = r[c_date]
        d = d.date() if isinstance(d, datetime) else d if isinstance(d, date) else None
        if d is None and isinstance(r[0], datetime):
            d = r[0].date()
        out.append(Loan(i, d, name.strip(), str(r[c_mem] or "").strip(), _dec(prin), str(r[c_term] or ""),
                        _dec(r[c_total]) if isinstance(r[c_total], (int, float)) else ZERO,
                        _dec(r[c_paid]) if isinstance(r[c_paid], (int, float)) else ZERO,
                        _dec(r[c_bal]) if isinstance(r[c_bal], (int, float)) else ZERO,
                        _dec(r[c_chg]) if isinstance(r[c_chg], (int, float)) else ZERO,
                        str(r[c_stat] or "").strip(),
                        [_dec(x) for x in r[c_pay0:c_pay0 + 12] if isinstance(x, (int, float)) and x]))
    return out


RELEASE_TYPES = {"loans", "loan", "release"}


def loans_check(r: Result, loans: list[Loan], before: int = 7, after: int = 15) -> dict:
    """Each loan on the Loans sheet vs the release logged in Trans (and that row in the bank);
    each borrower's payments on the Loans sheet vs 'Loan Payments' logged in Trans."""
    ml, scope = r.match_for_ledger(), {x.id for x in r.ledger_scope}
    releases = [l for l in r.ledger_all if l.type.lower() in RELEASE_TYPES and l.direction == "out"]
    used: set[str] = set()
    # closest candidates first, so two same-size loans to one person each get their own row
    cands = []
    for k, ln in enumerate(loans):
        for l in releases:
            ps = same_person(ln.name, l.member)
            if not ps or ln.released is None or l.date is None:
                continue
            gap = (l.date - ln.released).days
            if not (-before <= gap <= after):
                continue
            if l.amount == ln.principal:
                how = "same amount"
            elif l.amount in (ln.principal - ln.charge, ln.principal + ln.charge) and ln.charge:
                how = "amount ± transfer charge"
            else:
                continue
            cands.append((how != "same amount", 3 - ps, abs(gap), k, l, how))
    cands.sort(key=lambda c: c[:4])
    found: dict[int, tuple[list[LedgerEntry], str]] = {}
    for *_, k, l, how in cands:
        if k in found or l.id in used:
            continue
        found[k] = ([l], how)
        used.add(l.id)

    def near(ln, days, any_name=False):
        return [l for l in releases if l.id not in used and l.date and ln.released
                and -days <= (l.date - ln.released).days <= (after if days == before else days)
                and (any_name or same_person(ln.name, l.member))]
    # released in parts: 2–3 Trans releases for the same person that add up to the loan
    for k, ln in enumerate(loans):
        if k in found:
            continue
        pool = sorted(near(ln, before), key=lambda l: abs((l.date - ln.released).days))[:8]
        best = None
        for n in (2, 3):
            for combo in itertools.combinations(pool, n):
                if sum((l.amount for l in combo), ZERO) == ln.principal:
                    spread = sum(abs((l.date - ln.released).days) for l in combo)
                    if best is None or spread < best[0]:
                        best = (spread, combo)
        if best:
            found[k] = (list(best[1]), f"released in {len(best[1])} parts")
            used.update(l.id for l in best[1])
    out = []
    for k, ln in enumerate(loans):
        x = {"row": ln.row, "released": ln.released, "name": ln.name, "membership": ln.membership,
             "principal": ln.principal, "charge": ln.charge, "total": ln.total, "paid": ln.paid,
             "balance": ln.balance, "status": ln.status, "trans": None, "bank": "", "note": ""}
        if k in found:
            ls, how = found[k]
            sts = {bank_status(r, l, ml, scope) for l in ls}
            st = sts.pop() if len(sts) == 1 else "partly in bank"
            x.update(trans=",".join(l.id for l in ls), trans_rows=[l.row for l in ls],
                     trans_date=min(l.date for l in ls), trans_amount=sum((l.amount for l in ls), ZERO), bank=st,
                     note="" if how == "same amount" else
                     f"{how}: " + " + ".join(f"row {l.row} {l.date:%b %d} {l.amount:,.2f}" for l in ls)
                     if how.startswith("released") else f"logged {ls[0].amount:,.2f} ({how})")
            x["bank_ids"] = sorted({b.id for l in ls if l.id in ml for b in ml[l.id].bank})
        else:
            same = near(ln, before)
            other = [l for l in near(ln, 3, any_name=True) if l.amount == ln.principal and l not in same]
            if other:
                x["note"] = "same amount logged under another name: " + ", ".join(
                    f"row {l.row} {l.date:%b %d} {l.member}" for l in other[:3])
            elif same:
                x["note"] = "Trans has a release for this name nearby with a different amount: " + \
                    ", ".join(f"row {l.row} {l.date:%b %d} {l.amount:,.2f}" for l in same[:3])
            else:
                x["note"] = "no release logged in Trans"
        out.append(x)
    unlinked = []
    for l in sorted((l for l in releases if l.id not in used), key=lambda l: (l.date or date.min, l.row)):
        unlinked.append({"id": l.id, "row": l.row, "date": l.date, "member": l.member, "amount": l.amount,
                         "bank": bank_status(r, l, ml, scope)})

    # payments per borrower
    pays = [l for l in r.ledger_all if l.type.lower() == "loan payments" and l.direction == "in"]
    borrowers = sorted({ln.name for ln in loans}, key=str.lower)
    mapping = map_names(sorted({l.member for l in pays if l.member}), borrowers)
    by_b: dict[str, list[LedgerEntry]] = defaultdict(list)
    unmapped: dict[str, list[LedgerEntry]] = defaultdict(list)
    for l in pays:
        (by_b[mapping[l.member]] if l.member in mapping else unmapped[l.member or "(blank)"]).append(l)
    prow = []
    for b in borrowers:
        ls = [ln for ln in loans if ln.name == b]
        rows = by_b.get(b, [])
        sheet_paid = sum((ln.paid for ln in ls), ZERO)
        logged = sum((l.amount for l in rows), ZERO)
        sp = _split(r, rows)
        prow.append({"borrower": b, "loans": len(ls), "released": sum((ln.principal for ln in ls), ZERO),
                     "owed": sum((ln.total for ln in ls), ZERO), "paid_per_loans": sheet_paid,
                     "logged": logged, "diff": sheet_paid - logged,
                     "balance": sum((ln.balance for ln in ls), ZERO), "rows": len(rows),
                     "trans_names": sorted({l.member for l in rows}),
                     **{k.replace(" ", "_"): v for k, v in sp.items()}, "ids": [l.id for l in rows]})
    pextra = []
    for name, rows in sorted(unmapped.items()):
        sp = _split(r, rows)
        pextra.append({"member": name, "logged": sum((l.amount for l in rows), ZERO), "rows": len(rows),
                       **{k.replace(" ", "_"): v for k, v in sp.items()}, "ids": [l.id for l in rows]})
    tot = lambda xs, k: sum((x[k] for x in xs), ZERO)  # noqa: E731
    return {
        "loans": out, "releases_not_on_loans_sheet": unlinked,
        "payments": prow, "payments_not_on_loans_sheet": pextra,
        "totals": {
            "loans": len(out), "principal": tot(out, "principal"),
            "found": sum(1 for x in out if x["trans"]),
            "found_in_bank": sum(1 for x in out if x["bank"] == "in bank"),
            "not_logged": sum(1 for x in out if not x["trans"]),
            "not_logged_amount": sum((x["principal"] for x in out if not x["trans"]), ZERO),
            "trans_releases": sum((l.amount for l in releases), ZERO),
            "unlinked_amount": tot(unlinked, "amount"),
            "paid_per_loans": tot(prow, "paid_per_loans"),
            "payments_logged": tot(prow, "logged") + tot(pextra, "logged"),
            "payments_in_bank": tot(prow, "in_bank") + tot(pextra, "in_bank"),
            "balance": tot(prow, "balance"),
        },
    }


def run_checks(r: Result, workbook) -> dict:
    sv, lo = load_savings(workbook), load_loans(workbook)
    return {"savings": savings_check(r, sv) if sv else None, "loans": loans_check(r, lo) if lo else None}


def run_checks_db(r: Result, db) -> dict:
    """The same checks, with savings and loans from the coop database instead of the workbook."""
    from .coop import loan_views
    year = int(db.meta("coop_year", date.today().year))
    sav = db.savings()
    sv = [SavingsRow(m.name, m.id, m.shares, {mo: v for (y, mo), v in sav.get(m.id, {}).items() if y == year},
                     sum((v for (y, _), v in sav.get(m.id, {}).items() if y == year), ZERO))
          for m in db.members("member")]
    lo = [Loan(v.loan.source_row or v.loan.id, v.loan.released, v.loan.borrower, v.loan.membership, v.loan.principal,
               str(v.loan.term), v.total, v.paid, v.balance, v.loan.charge,
               "paid" if v.status == "paid" else v.status, [p.amount for p in v.payments])
          for v in loan_views(db)]
    return {"savings": savings_check(r, sv) if sv else None, "loans": loans_check(r, lo) if lo else None}
