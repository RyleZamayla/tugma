"""Match the admin ledger against bank statement lines.

Passes, in order (each pass only sees what earlier passes left unmatched):
  0. Manual links saved by the user (always win).
  1. One-to-one: same direction, same amount, dates within the window.
     Outgoing transfers also match when the bank amount is the ledger amount
     minus the ₱10 InstaPay fee (admins often send "amount less fee").
  2. Many ledger rows -> one bank line (e.g. Savings + Loan Payment sent in one
     transfer, or two members' savings sent together).
  3. One ledger row -> many bank lines (e.g. a 40,000 loan released as 2×20,000).
Bank-only items (fees, interest, tax, merchant payments, phone reloads) are
kept aside as "bank charges & other" instead of being reported as missing.

The account holder's own money: the account also carries the holder's personal
money. Bank lines the user marks as personal never take part in matching; bank
lines in or out under one of the holder's own names count as personal only if
nothing in the sheet matched them (the holder may also deposit members' cash).
'Payment to Merchant' debits count as the holder's spending when
Settings.merchant_is_personal is on (the default).
"""
from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .bank import BankTxn, Statement
from .ledger import LedgerEntry

ZERO = Decimal("0")
FEE = Decimal("10.00")
BANK_ONLY_KINDS = {"fee", "interest", "tax", "merchant", "phone_reload"}


@dataclass
class Match:
    bank: list[BankTxn]
    ledger: list[LedgerEntry]
    method: str           # exact | fee-net | group | split | manual
    note: str = ""
    reason: str = ""      # why the engine believes it
    alternatives: int = 0  # group/split: how many combinations hit the same amount (1 = only this one)

    @property
    def day_gap(self) -> int:
        bd = min(b.date for b in self.bank)
        lds = [l.date for l in self.ledger if l.date]
        return (bd - min(lds)).days if lds else 0

    @property
    def diff(self) -> Decimal:
        return sum((b.amount for b in self.bank), ZERO) - sum((l.amount for l in self.ledger), ZERO)


@dataclass
class Settings:
    window_before: int = 5    # bank may post up to N days BEFORE the ledger date
    window_after: int = 10    # ...or up to N days AFTER
    group_max: int = 4
    allow_fee_net: bool = True
    max_alternatives: int = 3  # more combinations than this hitting the amount = coincidence, not suggested
    merchant_is_personal: bool = True  # 'Payment to Merchant' debits are the account holder's own spending


@dataclass
class Result:
    statements: list[Statement]
    ledger_all: list[LedgerEntry]
    ledger_scope: list[LedgerEntry]   # entries dated inside the statement coverage
    matches: list[Match]
    unmatched_bank: list[BankTxn]
    unmatched_ledger: list[LedgerEntry]
    bank_only: list[BankTxn]
    ignored_bank: dict[str, str]
    ignored_ledger: dict[str, str]
    aliases: dict[str, str]           # bank name (upper) -> member
    learned_aliases: dict[str, str]
    suggestions: list[Match]
    passthrough: list[Match]          # bank in & out of the same money, not in the sheet
    coverage: tuple[date, date] | None
    settings: Settings = field(default_factory=Settings)
    payers: Counter = field(default_factory=Counter)      # (BANK NAME, member lower) -> bank lines seen together
    rejected: list = field(default_factory=list)          # frozensets of ids the user said don't go together
    personal: list[BankTxn] = field(default_factory=list)  # the account holder's own money (not paluwagan)
    personal_reasons: dict[str, str] = field(default_factory=dict)  # id -> why it counts as personal
    holder_names: list[str] = field(default_factory=list)  # bank names (upper) that are the account holder

    # ------- convenience
    @property
    def bank_all(self) -> list[BankTxn]:
        return [t for s in self.statements for t in s.txns]

    def match_for_bank(self) -> dict[str, Match]:
        return {b.id: m for m in self.matches for b in m.bank}

    def match_for_ledger(self) -> dict[str, Match]:
        return {l.id: m for m in self.matches for l in m.ledger}


# ---------------------------------------------------------------- names
def _tokens(s: str) -> set[str]:
    return {t for t in re.split(r"[^a-z]+", s.lower()) if len(t) > 1}


def member_parts(member: str) -> list[str]:
    """'Liza/Nena' -> ['Liza', 'Nena'] ; 'Liza friend' stays whole too."""
    parts = [p.strip() for p in re.split(r"[/]|\s-\s|-", member) if p.strip()]
    return [member] + parts if len(parts) > 1 else [member]


def name_score(member: str, bank_name: str, aliases: dict[str, str]) -> int:
    """2 = strong (alias or full-token hit), 1 = weak token overlap, 0 = none."""
    if not member or not bank_name:
        return 0
    bn = bank_name.upper().strip()
    for part in member_parts(member):
        a = aliases.get(bn)
        if a and a.lower() == part.lower():
            return 2
    bt = _tokens(bank_name)
    best = 0
    for part in member_parts(member):
        mt = _tokens(part) - {"friend", "kapatid", "anak", "atty", "ate"}
        if mt and mt <= bt:
            best = max(best, 2)
        elif mt & bt:
            best = max(best, 1)
    return best


# ---------------------------------------------------------------- engine
def _amount_ok(b: BankTxn, l: LedgerEntry, s: Settings) -> str | None:
    if b.direction != l.direction:
        return None
    if b.amount == l.amount:
        return "exact"
    if s.allow_fee_net and b.direction == "out" and b.amount == l.amount - FEE:
        return "fee-net"
    return None


def _in_window(b: BankTxn, l: LedgerEntry, s: Settings) -> bool:
    if l.date is None:
        return False
    gap = (b.date - l.date).days
    return -s.window_before <= gap <= s.window_after


def _blocked(ids, rejected) -> bool:
    """True if the user rejected these items going together (or a subset of them)."""
    ids = set(ids)
    return any(r <= ids for r in rejected)


def payer_history(matches: list[Match]) -> Counter:
    """How many different bank lines link a bank name with a member."""
    c: Counter = Counter()
    for m in matches:
        for b in m.bank:
            if b.counterparty:
                for mem in {l.member.lower() for l in m.ledger if l.member}:
                    c[(b.counterparty.upper(), mem)] += 1
    return c


def linked_by(member: str, bank_name: str, aliases, payers) -> str:
    """How a bank name is tied to a member: 'name', 'history', 'surname' or ''."""
    if not bank_name or not member:
        return ""
    ns = name_score(member, bank_name, aliases)
    if ns == 2:
        return "name"
    if payers.get((bank_name.upper(), member.lower()), 0) >= 2:
        return "history"
    return "surname" if ns == 1 else ""


def _cost(b: BankTxn, l: LedgerEntry, aliases) -> float:
    gap = abs((b.date - l.date).days) if l.date else 99
    ns = name_score(l.member, b.counterparty, aliases)
    # a named bank line that clearly belongs to someone else is a poor match
    named_mismatch = 1 if (b.counterparty and ns == 0) else 0
    return gap - 4 * ns + 3 * named_mismatch


def _pass_one_to_one(bank, ledger, s, aliases, used_b, used_l, out, rejected=()):
    cands = []
    for b in bank:
        if b.id in used_b:
            continue
        for l in ledger:
            if l.id in used_l:
                continue
            how = _amount_ok(b, l, s)
            if how and _in_window(b, l, s) and not _blocked((b.id, l.id), rejected):
                cands.append((_cost(b, l, aliases) + (0.5 if how == "fee-net" else 0), b, l, how))
    cands.sort(key=lambda c: (c[0], c[1].date, c[2].row))
    for cost, b, l, how in cands:
        if b.id in used_b or l.id in used_l:
            continue
        used_b.add(b.id); used_l.add(l.id)
        out.append(Match([b], [l], how))


def _group_tier(b: BankTxn, combo, aliases, payers, alts: int, s: Settings) -> tuple[str, str] | None:
    """'high' (match it), 'suggested' (ask the user) or None (coincidence – say nothing)."""
    dates = [l.date for l in combo]
    span = (max(dates) - min(dates)).days
    members = {l.member.lower() for l in combo}
    links = [linked_by(l.member, b.counterparty, aliases, payers) for l in combo]
    strong = sum(1 for x in links if x in ("name", "history"))
    named = bool(b.counterparty)
    unrelated = named and not any(links)          # a named sender tied to none of the members
    unique = alts <= 1
    all_linked = strong == len(combo)
    few_alts = alts <= s.max_alternatives
    if len(members) == 1 and span <= 3 and not unrelated:
        return "high", f"same member, {len(combo)} rows"
    if span == 0 and ((strong and (all_linked or few_alts)) or (not named and unique)):
        return "high", "rows logged together on the same day"
    if strong and span <= 2 and (all_linked or few_alts):
        return "high", "bank sender is linked to the members"
    if alts > s.max_alternatives and not strong:
        return None
    return "suggested", f"amounts add up, but {len(members)} member(s) over {span} day(s)"


def _pass_group(bank, ledger, s, aliases, used_b, used_l, out, sugg, rejected=(), payers=None):
    """Several ledger rows that add up to one bank line."""
    payers = payers or Counter()
    for b in sorted(bank, key=lambda t: (t.date, t.id)):
        if b.id in used_b:
            continue
        pool = [l for l in ledger if l.id not in used_l and l.direction == b.direction
                and _in_window(b, l, s) and l.amount < b.amount + FEE]
        if len(pool) < 2:
            continue
        pool.sort(key=lambda l: (-name_score(l.member, b.counterparty, aliases),
                                 abs((b.date - l.date).days)))
        pool = pool[:18]
        targets = {b.amount}
        if b.direction == "out" and s.allow_fee_net:
            targets.add(b.amount + FEE)
        hits = []
        for k in range(2, s.group_max + 1):
            for combo in itertools.combinations(pool, k):
                if sum((l.amount for l in combo), ZERO) not in targets:
                    continue
                if _blocked([b.id] + [l.id for l in combo], rejected):
                    continue
                hits.append(combo)
        if not hits:
            continue
        best = None
        for combo in hits:
            res = _group_tier(b, combo, aliases, payers, len(hits), s)
            if res is None:
                continue
            tier, why = res
            ns = sum(name_score(l.member, b.counterparty, aliases) for l in combo)
            spread = sum(abs((b.date - l.date).days) for l in combo)
            score = (0 if tier == "high" else 1000) - ns * 10 + spread + len(combo) * 2
            if best is None or score < best[0]:
                best = (score, combo, tier, why)
        if not best:
            continue
        _, combo, tier, why = best
        m = Match([b], list(combo), "group", reason=why, alternatives=len(hits))
        if tier == "high":
            used_b.add(b.id); used_l.update(l.id for l in combo)
            out.append(m)
        else:
            sugg.append(m)


def _pass_split(bank, ledger, s, aliases, used_b, used_l, out, sugg, rejected=(), payers=None):
    """One ledger row paid/received as several bank lines."""
    for l in sorted(ledger, key=lambda e: (e.date or date.min, e.row)):
        if l.id in used_l or l.date is None:
            continue
        pool = [b for b in bank if b.id not in used_b and b.direction == l.direction
                and _in_window(b, l, s) and b.amount < l.amount]
        if len(pool) < 2:
            continue
        pool.sort(key=lambda b: (-name_score(l.member, b.counterparty, aliases),
                                 abs((b.date - l.date).days)))
        pool = pool[:14]
        hits = []
        for k in (2, 3):
            for combo in itertools.combinations(pool, k):
                tot = sum((b.amount for b in combo), ZERO)
                if (tot == l.amount or (l.direction == "out" and tot == l.amount - FEE * k)) \
                        and not _blocked([l.id] + [b.id for b in combo], rejected):
                    hits.append(combo)
        if not hits:
            continue
        found = hits[0]
        span = (max(b.date for b in found) - min(b.date for b in found)).days
        clash = any(b.counterparty and name_score(l.member, b.counterparty, aliases) == 0
                    for b in found)
        m = Match(list(found), [l], "split", alternatives=len(hits))
        if span <= 1 and not clash and len(hits) == 1:
            m.reason = f"sent/received as {len(found)} transfers the same day"
            used_l.add(l.id); used_b.update(b.id for b in found)
            out.append(m)
        elif len(hits) <= s.max_alternatives:
            m.reason = f"{len(found)} bank lines over {span} days add up"
            sugg.append(m)


def _pass_through(bank_unmatched: list[BankTxn], max_days: int = 2) -> list[Match]:
    """Money that came in and went straight back out (same amount, or less ₱10 fee)."""
    ins = sorted([b for b in bank_unmatched if b.direction == "in"], key=lambda b: (b.date, b.id))
    outs = [b for b in bank_unmatched if b.direction == "out"]
    used: set[str] = set()
    res = []
    for bi in ins:
        best = None
        for bo in outs:
            if bo.id in used:
                continue
            gap = (bo.date - bi.date).days
            if not (0 <= gap <= max_days):
                continue
            if bo.amount in (bi.amount, bi.amount - FEE):
                key = (gap, bo.amount != bi.amount, bo.id)
                if best is None or key < best[0]:
                    best = (key, bo)
        if best:
            bo = best[1]
            used.add(bo.id); used.add(bi.id)
            res.append(Match([bi, bo], [], "pass-through",
                             reason=f"in and out within {best[0][0]} day(s)"))
    return res


def learn_aliases(matches: list[Match]) -> dict[str, str]:
    """Bank names that were matched to the same member at least twice."""
    c: Counter = Counter()
    for m in matches:
        if m.method not in ("exact", "fee-net", "manual") or len(m.ledger) != 1:
            continue
        for b in m.bank:
            if b.counterparty:
                c[(b.counterparty.upper(), m.ledger[0].member)] += 1
    best: dict[str, tuple[str, int]] = {}
    for (bn, mem), n in c.items():
        if n >= 2 and (bn not in best or n > best[bn][1]):
            best[bn] = (mem, n)
    return {bn: mem for bn, (mem, _) in best.items()}


def reconcile(statements: list[Statement], ledger: list[LedgerEntry], *,
              aliases: dict[str, str] | None = None,
              manual_links: list[tuple[list[str], list[str], str]] | None = None,
              ignored_bank: dict[str, str] | None = None,
              ignored_ledger: dict[str, str] | None = None,
              settings: Settings | None = None,
              rejected: list[list[str]] | None = None,
              personal_bank: dict[str, str] | None = None,
              holder_names: list[str] | None = None) -> Result:
    s = settings or Settings()
    personal_bank = personal_bank or {}
    holder = sorted({n.upper().strip() for n in (holder_names or []) if n.strip()})
    aliases = {k.upper(): v for k, v in (aliases or {}).items()}
    ignored_bank = ignored_bank or {}
    ignored_ledger = ignored_ledger or {}
    rejected = [frozenset(x) for x in (rejected or []) if x]
    bank_all = [t for st in statements for t in st.txns]
    cov = (min(st.period_start for st in statements),
           max(st.period_end for st in statements)) if statements else None

    periods = [(st.period_start, st.period_end) for st in statements]

    def in_cov(l: LedgerEntry) -> bool:
        # inside a statement's dates (a gap between statements is not covered)
        return l.date is not None and any(a <= l.date <= b for a, b in periods)

    scope = [l for l in ledger if in_cov(l) and l.type.lower() != "transfer charges"]
    bank_only = [b for b in bank_all if b.kind in BANK_ONLY_KINDS]
    bank = [b for b in bank_all if b.kind not in BANK_ONLY_KINDS and b.id not in ignored_bank
            and b.id not in personal_bank]
    # ledger rows near the edges can match bank lines just outside — allow the
    # whole ledger as candidates but only report scope rows as missing
    cand_ledger = [l for l in ledger if l.date and l.id not in ignored_ledger
                   and l.type.lower() != "transfer charges"]

    bmap = {b.id: b for b in bank_all}
    lmap = {l.id: l for l in ledger}
    used_b: set[str] = set()
    used_l: set[str] = set()
    matches: list[Match] = []
    for bids, lids, note in manual_links or []:
        bs = [bmap[i] for i in bids if i in bmap and i not in personal_bank]
        ls = [lmap[i] for i in lids if i in lmap]
        if bs and ls:
            matches.append(Match(bs, ls, "manual", note))
            used_b.update(b.id for b in bs); used_l.update(l.id for l in ls)

    def run(al, payers):
        ub, ul, ms, sg = set(used_b), set(used_l), list(matches), []
        _pass_one_to_one(bank, cand_ledger, s, al, ub, ul, ms, rejected)
        _pass_group(bank, cand_ledger, s, al, ub, ul, ms, sg, rejected, payers)
        _pass_split(bank, cand_ledger, s, al, ub, ul, ms, sg, rejected, payers)
        return ub, ul, ms, sg

    # first run with user aliases; learn names and who-pays-for-whom from it, then run again
    _, _, ms1, sg1 = run(aliases, Counter())
    learned = {k: v for k, v in learn_aliases(ms1).items() if k not in aliases}
    payers = payer_history(ms1 + sg1)
    ub, ul, ms, sugg = run({**learned, **aliases}, payers)
    for m in ms:
        if not m.reason:
            m.reason = {"exact": "same amount", "fee-net": "amount less ₱10 InstaPay fee",
                        "manual": "linked by you"}.get(m.method, "")
    # drop suggestions that touch something matched later, and let each item be in one suggestion only
    sugg = [m for m in sugg if not any(b.id in ub for b in m.bank)
            and not any(l.id in ul for l in m.ledger)]
    kept, seen = [], set()
    for m in sorted(sugg, key=lambda m: (m.alternatives, len(m.ledger) + len(m.bank))):
        ids = {x.id for x in m.bank + m.ledger}
        if ids & seen:
            continue
        seen |= ids
        kept.append(m)
    sugg = sorted(kept, key=lambda m: min(b.date for b in m.bank))

    pt = _pass_through([b for b in bank if b.id not in ub])
    pt_ids = {b.id for m in pt for b in m.bank}
    rest = [b for b in bank if b.id not in ub and b.id not in pt_ids]
    reasons = {i: (why or "marked by you as the account holder's own money")
               for i, why in personal_bank.items() if i in bmap and bmap[i].kind not in BANK_ONLY_KINDS}
    for b in rest:
        if b.counterparty and b.counterparty.upper().strip() in holder:
            reasons[b.id] = f"{'from' if b.direction == 'in' else 'to'} {b.counterparty} – the account holder's own name"
    unmatched_bank = [b for b in rest if b.id not in reasons]
    personal = sorted((bmap[i] for i in reasons), key=lambda b: (b.date, b.id))
    unmatched_ledger = [l for l in scope if l.id not in ul and l.id not in ignored_ledger]
    ms.sort(key=lambda m: (min(b.date for b in m.bank), m.bank[0].id))
    return Result(statements, ledger, scope, ms, unmatched_bank, unmatched_ledger,
                  bank_only, ignored_bank, ignored_ledger, aliases, learned, sugg, pt, cov, s,
                  payer_history(ms), rejected, personal, reasons, holder)


# ---------------------------------------------------------------- summaries
def monthly_summary(r: Result) -> list[dict]:
    rows: dict[str, dict] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for b in r.bank_all:
        k = b.date.strftime("%Y-%m")
        rows[k]["bank_in"] += b.credit
        rows[k]["bank_out"] += b.debit
        if b.kind in BANK_ONLY_KINDS:
            rows[k]["bank_other"] += b.credit - b.debit
    for l in r.ledger_scope:
        k = l.date.strftime("%Y-%m")
        rows[k]["sheet_in"] += l.deposit
        rows[k]["sheet_out"] += l.withdrawal
    for b in r.unmatched_bank:
        k = b.date.strftime("%Y-%m")
        rows[k]["unm_bank_in"] += b.credit
        rows[k]["unm_bank_out"] += b.debit
    for l in r.unmatched_ledger:
        k = l.date.strftime("%Y-%m")
        rows[k]["unm_sheet_in"] += l.deposit
        rows[k]["unm_sheet_out"] += l.withdrawal
    out = []
    for k in sorted(rows):
        d = rows[k]
        out.append({"month": k, **{x: d[x] for x in (
            "bank_in", "bank_out", "sheet_in", "sheet_out", "bank_other",
            "unm_bank_in", "unm_bank_out", "unm_sheet_in", "unm_sheet_out")}})
    return out


def statement_summary(r: Result) -> list[dict]:
    out = []
    for st in r.statements:
        led = [l for l in r.ledger_scope if st.period_start < l.date <= st.period_end] if st is not r.statements[0] \
            else [l for l in r.ledger_scope if st.period_start <= l.date <= st.period_end]
        sin = sum((l.deposit for l in led), ZERO)
        sout = sum((l.withdrawal for l in led), ZERO)
        out.append({
            "statement": st.label, "file": st.file,
            "bank_in": st.total_credit, "bank_out": st.total_debit,
            "bank_net": st.total_credit - st.total_debit,
            "sheet_in": sin, "sheet_out": sout, "sheet_net": sin - sout,
            "opening": st.beginning, "closing": st.ending,
            "problems": st.problems,
        })
    return out


def member_summary(r: Result) -> list[dict]:
    mb = r.match_for_ledger()
    d: dict[str, dict] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for l in r.ledger_scope:
        x = d[l.member or "(blank)"]
        x["in"] += l.deposit
        x["out"] += l.withdrawal
        x["rows"] += 1
        if l.id in mb:
            x["matched"] += 1
        elif l.id not in r.ignored_ledger:
            x["unmatched_amt"] += l.amount
            x["unmatched"] += 1
    rev: dict[str, list[str]] = defaultdict(list)
    for bn, mem in {**r.learned_aliases, **r.aliases}.items():
        rev[mem].append(bn)
    out = []
    for mem, x in d.items():
        out.append({"member": mem, "rows": int(x["rows"]), "in": x["in"], "out": x["out"],
                    "matched": int(x["matched"]), "unmatched": int(x["unmatched"]),
                    "unmatched_amt": x["unmatched_amt"], "bank_names": ", ".join(rev.get(mem, []))})
    out.sort(key=lambda r_: (-r_["unmatched_amt"], r_["member"]))
    return out


MERCHANT_PERSONAL = "Account holder's card/shop payments ('Payment to Merchant')"
MERCHANT_PLAIN = "'Payment to Merchant' debits (not in sheet)"


def holder_summary(r: Result) -> dict:
    """The account holder's own money that went through the account, over the statements.

    net > 0: the holder put in more of their own money than they took out, so part
    of the bank balance is theirs. net < 0: they took out more than they put in,
    i.e. the difference came out of paluwagan money unless it's explained otherwise.
    """
    p_in = sum((b.credit for b in r.personal), ZERO)
    p_out = sum((b.debit for b in r.personal), ZERO)
    merchant = sum((b.debit - b.credit for b in r.bank_only if b.kind == "merchant"), ZERO) \
        if r.settings.merchant_is_personal else ZERO
    return {"in": p_in, "out": p_out, "merchant": merchant, "net": p_in - p_out - merchant,
            "lines": len(r.personal), "merchant_lines": sum(1 for b in r.bank_only if b.kind == "merchant")
            if r.settings.merchant_is_personal else 0,
            "marked": sum(1 for i in r.personal_reasons if "account holder's own name" not in r.personal_reasons[i]),
            "by_name": sum(1 for i in r.personal_reasons if "account holder's own name" in r.personal_reasons[i])}


def sheet_balance_on(r: Result, day: date) -> Decimal:
    """What the sheet says the paluwagan holds at the end of `day`: every row up to it
    (transfer charges included, like the sheet's own *Balance column)."""
    return sum((l.deposit - l.withdrawal for l in r.ledger_all if l.date and l.date <= day), ZERO)


def fund_position(r: Result) -> dict | None:
    """Does the bank hold what the sheet says the paluwagan should have?

    paluwagan money in the bank = closing balance − the holder's own money left in it
    (holder_summary net). Compared with the sheet's running total on the same day.
    The start line shows how far apart they already were on the first statement's day.
    """
    if not r.statements:
        return None
    first, last = r.statements[0], r.statements[-1]
    h = holder_summary(r)
    in_bank = last.ending - h["net"]
    sheet_end = sheet_balance_on(r, last.period_end)
    sheet_start = sheet_balance_on(r, first.period_start - timedelta(days=1))
    return {
        "start": first.period_start, "end": last.period_end,
        "opening": first.beginning, "sheet_start": sheet_start, "start_diff": first.beginning - sheet_start,
        "closing": last.ending, "holder_net": h["net"], "in_bank": in_bank,
        "sheet_end": sheet_end, "diff": in_bank - sheet_end,
    }


def gap_breakdown(r: Result) -> list[tuple[str, Decimal]]:
    """Explain (bank net change) − (sheet net change) over the statement coverage.
    The parts always add up exactly to the total."""
    def bnet(xs):
        return sum((x.credit - x.debit for x in xs), ZERO)

    def lnet(xs):
        return sum((x.deposit - x.withdrawal for x in xs), ZERO)
    if not r.statements:
        return []
    bank_net = r.statements[-1].ending - r.statements[0].beginning
    sheet_net = lnet(r.ledger_scope)
    scope_ids = {l.id for l in r.ledger_scope}
    ign_l = [l for l in r.ledger_scope if l.id in r.ignored_ledger]
    ign_b = [b for b in r.bank_all if b.id in r.ignored_bank]
    m_b = [b for m in r.matches for b in m.bank]
    m_l_in = [l for m in r.matches for l in m.ledger if l.id in scope_ids]
    m_l_out = [l for m in r.matches for l in m.ledger if l.id not in scope_ids]
    merchant = [b for b in r.bank_only if b.kind == "merchant"]
    other = [b for b in r.bank_only if b.kind != "merchant"]
    p_in = [b for b in r.personal if b.direction == "in"]
    p_out = [b for b in r.personal if b.direction == "out"]
    parts = [
        ("Account holder's own money put in", bnet(p_in)),
        ("Account holder's own money taken out", bnet(p_out)),
        (MERCHANT_PERSONAL if r.settings.merchant_is_personal else MERCHANT_PLAIN, bnet(merchant)),
        ("Bank lines with no sheet row (net in − out)", bnet(r.unmatched_bank)),
        ("Sheet rows with no bank line (reverses their net)", -lnet(r.unmatched_ledger)),
        ("InstaPay fees, reloads, interest & tax (net)", bnet(other)),
        ("Pass-through pairs (in vs out)", bnet([b for m in r.passthrough for b in m.bank])),
        ("Matched items: amount differences (e.g. less ₱10 fee)", bnet(m_b) - lnet(m_l_in) - lnet(m_l_out)),
        ("Matched to sheet rows dated outside the statements", lnet(m_l_out)),
        ("Items you marked as ignored (bank − sheet)", bnet(ign_b) - lnet(ign_l)),
        ("Bank movement between statements (no statement for those dates)",
         sum((b.beginning - a.ending for a, b in zip(r.statements, r.statements[1:])), ZERO)),
    ]
    parts = [(k, v) for k, v in parts if v]
    total = bank_net - sheet_net
    rest = total - sum((v for _, v in parts), ZERO)
    if rest:
        parts.append(("Unexplained remainder", rest))
    return [("Bank net change", bank_net), ("Sheet net change", sheet_net)] + parts + \
        [("Gap (bank − sheet)", total)]
