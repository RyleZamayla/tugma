"""Why the app thinks a bank transaction and sheet entries go together – in plain words.

Every match or suggestion gets a list of checks (good / warn / bad / info) and an
overall confidence:  strong  – everything lines up
                     likely  – lines up, with something worth a glance
                     weak    – a guess; check it before accepting
Unmatched items get "why not" reasons: the near misses and what stopped them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .bank import BankTxn
from .ledger import LedgerEntry
from .recon import BANK_ONLY_KINDS, FEE, Match, Result, linked_by, name_score

ZERO = Decimal("0")


@dataclass
class Check:
    level: str      # good | warn | bad | info
    text: str


@dataclass
class Evidence:
    confidence: str                     # strong | likely | weak
    checks: list[Check] = field(default_factory=list)

    @property
    def label(self) -> str:
        return {"strong": "Strong match", "likely": "Likely match", "weak": "Weak – check before accepting"}[self.confidence]


def peso(x: Decimal) -> str:
    return f"₱{x:,.2f}"


def ddate(d: date | None) -> str:
    return f"{d.day} {d:%b %Y}" if d else "?"


def days_text(n: int) -> str:
    return "the same day" if n == 0 else f"{abs(n)} day{'s' if abs(n) != 1 else ''} {'after' if n > 0 else 'before'}"


class Explainer:
    def __init__(self, r: Result):
        self.r = r
        self.aliases = {**r.learned_aliases, **r.aliases}
        self.mb = r.match_for_bank()
        self.ml = r.match_for_ledger()
        self.sugg_b = {b.id: m for m in r.suggestions for b in m.bank}
        self.sugg_l = {l.id: m for m in r.suggestions for l in m.ledger}
        self.s = r.settings
        self.ledger = [l for l in r.ledger_all if l.date and l.type.lower() != "transfer charges"]
        self.bank = [b for b in r.bank_all if b.kind not in BANK_ONLY_KINDS]

    # ------------------------------------------------------------------ who
    def _who(self, m: Match, out: list[Check]) -> str:
        """Adds the name checks; returns 'good', 'warn', 'bad' or 'none'."""
        named = [b for b in m.bank if b.counterparty]
        members = sorted({l.member for l in m.ledger if l.member}, key=str.lower)
        if not named:
            kinds = {b.kind for b in m.bank}
            if kinds & {"interbank_in", "remittance_in"}:
                out.append(Check("info", "BPI doesn't show who sent this – it came from another bank (InstaPay/ELINK), "
                                         "so the name can't be checked."))
            elif kinds & {"transfer_out"}:
                out.append(Check("info", "BPI doesn't show who received this – it went to another bank, "
                                         "so the name can't be checked."))
            else:
                out.append(Check("info", "No name on the bank transaction, so the name can't be checked."))
            return "none"
        worst = "good"
        for b in named:
            verb = "Sent by" if b.direction == "in" else "Sent to"
            for mem in members:
                how = linked_by(mem, b.counterparty, self.aliases, self.r.payers)
                cp = b.counterparty.upper()
                if how == "name":
                    src = "you said so on the Bank names page" if self.r.aliases.get(cp, "").lower() == mem.lower() else \
                        "the app learned this from earlier matches" if self.r.learned_aliases.get(cp, "").lower() == mem.lower() else \
                        "the names match"
                    out.append(Check("good", f"{verb} {b.counterparty}, who is {mem} ({src})."))
                elif how == "history":
                    n = self.r.payers.get((cp, mem.lower()), 0)
                    out.append(Check("good", f"{verb} {b.counterparty}, who has paid for {mem} before "
                                             f"({n} bank transactions)."))
                elif how == "surname":
                    out.append(Check("warn", f"{verb} {b.counterparty}. Only part of the name matches {mem}. "
                                             "It could be a relative paying for them."))
                    worst = "warn" if worst == "good" else worst
                else:
                    out.append(Check("bad", f"{verb} {b.counterparty}, a different name from {mem}, "
                                            "and they haven't paid for each other before."))
                    worst = "bad"
        return worst

    # ------------------------------------------------------------------ alternatives
    def same_amount_nearby(self, b: BankTxn, exclude: set[str]) -> list[LedgerEntry]:
        lo, hi = self.s.window_before, self.s.window_after
        return [l for l in self.ledger if l.id not in exclude and l.direction == b.direction
                and l.amount in (b.amount, b.amount + FEE if b.direction == "out" else b.amount)
                and -lo <= (b.date - l.date).days <= hi]

    # ------------------------------------------------------------------ evidence
    def evidence(self, m: Match) -> Evidence:
        c: list[Check] = []
        tb = sum((b.amount for b in m.bank), ZERO)
        tl = sum((l.amount for l in m.ledger), ZERO)

        # amount
        if m.method == "pass-through":
            return Evidence("likely", [Check("info", "The same money came in and went back out within 2 days. "
                                                     "Neither transaction is in the sheet.")])
        if tb == tl:
            if len(m.ledger) > 1:
                c.append(Check("good", f"{len(m.ledger)} sheet entries add up exactly to the bank amount ({peso(tb)})."))
            elif len(m.bank) > 1:
                c.append(Check("good", f"{len(m.bank)} bank transactions add up exactly to the sheet amount ({peso(tl)})."))
            else:
                c.append(Check("good", f"Same amount on both sides ({peso(tb)})."))
        elif tl - tb == FEE * len(m.bank) and m.bank[0].direction == "out":
            c.append(Check("good", f"The bank sent {peso(tb)}, ₱10 less than the sheet's {peso(tl)}: "
                                   "the InstaPay fee was taken out of the transfer."))
        else:
            c.append(Check("warn", f"Amounts differ: bank {peso(tb)}, sheet {peso(tl)} "
                                   f"({'bank' if tb > tl else 'sheet'} higher by {peso(abs(tb - tl))})."))

        # dates
        bd = min(b.date for b in m.bank)
        gaps = [(bd - l.date).days for l in m.ledger if l.date]
        if gaps:
            worst = max(gaps, key=abs)
            inside = all(-self.s.window_before <= g <= self.s.window_after for g in gaps)
            if all(g == 0 for g in gaps):
                c.append(Check("good", "Same date on the bank and in the sheet."))
            elif inside:
                c.append(Check("good" if abs(worst) <= 3 else "warn",
                               f"The bank date is {days_text(worst)} the sheet date"
                               + (" (furthest entry)." if len(gaps) > 1 else ".")))
            else:
                c.append(Check("warn", f"Dates are far apart: the bank date is {days_text(worst)} the sheet date."))
        if len(m.bank) > 1:
            span = (max(b.date for b in m.bank) - bd).days
            if span:
                c.append(Check("warn" if span > 1 else "good", f"The bank transactions are spread over {span + 1} days."))

        # who
        who = self._who(m, c)

        # groups: logged together? coincidence?
        if len(m.ledger) > 1:
            dates = {l.date for l in m.ledger}
            admins = {l.admin for l in m.ledger if l.admin}
            members = {l.member.lower() for l in m.ledger}
            if len(members) == 1:
                c.append(Check("good", f"All {len(m.ledger)} sheet entries are for the same member."))
            if len(dates) == 1:
                c.append(Check("good", f"The sheet entries were logged on the same day"
                                       + (f" by {', '.join(sorted(admins))}." if admins else ".")))
            else:
                c.append(Check("warn", f"The sheet entries were logged on {len(dates)} different days."))
        if m.alternatives > 1:
            what = "sheet entries" if len(m.ledger) > 1 else "bank transactions"
            c.append(Check("bad" if m.alternatives > self.s.max_alternatives else "warn",
                           f"{m.alternatives - 1} other combination{'s' if m.alternatives > 2 else ''} of {what} "
                           f"also add up to this amount, so it could be a coincidence."))

        # one-to-one ambiguity
        if len(m.bank) == 1 and len(m.ledger) == 1 and m.method != "manual":
            b, l = m.bank[0], m.ledger[0]
            others = self.same_amount_nearby(b, {l.id})
            free = [x for x in others if x.id not in self.ml]
            if free:
                c.append(Check("warn", f"{len(free)} other unmatched sheet entr{'y has' if len(free) == 1 else 'ies have'} "
                                       f"the same amount around this date ({', '.join(f'row {x.row} {x.member}' for x in free[:3])}"
                                       f"{'…' if len(free) > 3 else ''}). The app picked the closest one."))
            elif others and who in ("none",):
                c.append(Check("info", f"{len(others)} other sheet entr{'y has' if len(others) == 1 else 'ies have'} the same amount "
                                       "around this date, already matched elsewhere. The pairing could be swapped "
                                       "without changing any totals."))
            elif not others:
                c.append(Check("good", "It's the only sheet entry with this amount around this date."))

        if m.method == "manual":
            c.insert(0, Check("good", "You matched these yourself" + (f": “{m.note}”" if m.note else ".")))
            return Evidence("strong", c)

        levels = [x.level for x in c]
        if "bad" in levels:
            conf = "weak"
        elif levels.count("warn") >= 2 or (levels.count("warn") and who == "none" and m.alternatives > 1):
            conf = "weak" if m in self.r.suggestions else "likely"
        elif "warn" in levels:
            conf = "likely"
        else:
            conf = "strong"
        return Evidence(conf, c)

    # ------------------------------------------------------------------ why not matched
    def why_not(self, x: BankTxn | LedgerEntry) -> list[Check]:
        """Near misses on the other side and what stopped each one."""
        out: list[Check] = []
        is_bank = isinstance(x, BankTxn)
        if not is_bank and x.date is None:
            return [Check("info", "This sheet entry has no usable date, so it can't be matched automatically.")]
        lo, hi = self.s.window_before, self.s.window_after
        if is_bank:
            pool = [l for l in self.ledger if l.direction == x.direction]
            gap = lambda y: (x.date - y.date).days  # noqa: E731  bank − sheet
        else:
            pool = [b for b in self.bank if b.direction == x.direction]
            gap = lambda y: (y.date - x.date).days  # noqa: E731
        amount_ok = lambda y: y.amount == x.amount or (  # noqa: E731
            x.direction == "out" and abs(y.amount - x.amount) == FEE)
        same = [y for y in pool if amount_ok(y)]
        same.sort(key=lambda y: abs(gap(y)))
        if not same:
            out.append(Check("info", f"No {'sheet entry' if is_bank else 'bank transaction'} anywhere has this amount "
                                     f"({peso(x.amount)}, {'in' if x.direction == 'in' else 'out'})."))
        shown = 0
        for y in same:
            g = gap(y)
            other = self.ml.get(y.id) if is_bank else self.mb.get(y.id)
            ref = (f"sheet row {y.row} ({y.member}, {y.type}, {ddate(y.date)})" if is_bank
                   else f"bank {ddate(y.date)} {y.counterparty or y.description}")
            if not (-lo <= g <= hi):
                if abs(g) > 45:
                    continue
                out.append(Check("warn", f"{ref} has the same amount, but the dates are {abs(g)} days apart. "
                                         f"The app only matches when the bank date is up to {lo} days before or "
                                         f"{hi} days after the sheet date."))
            elif other is not None:
                partner = ", ".join(f"bank {ddate(b.date)} {b.counterparty or ''}".strip() for b in other.bank) if is_bank \
                    else ", ".join(f"sheet row {l.row} ({l.member})" for l in other.ledger)
                out.append(Check("info", f"{ref} has the same amount but is already matched to {partner}."))
            elif y.id in (self.sugg_l if is_bank else self.sugg_b):
                out.append(Check("info", f"{ref} has the same amount and is part of a possible match waiting for you."))
            elif any(r <= {x.id, y.id} for r in self.r.rejected):
                out.append(Check("info", f"{ref} has the same amount, but you said they don't go together."))
            elif y.id in self.r.ignored_ledger or y.id in self.r.ignored_bank:
                out.append(Check("info", f"{ref} has the same amount, but you set it aside."))
            else:
                out.append(Check("warn", f"{ref} has the same amount and is also unmatched. It may be this one."))
            shown += 1
            if shown >= 4:
                break
        if is_bank and x.counterparty:
            mem = self.aliases.get(x.counterparty.upper())
            if mem:
                out.append(Check("info", f"{x.counterparty} is known as {mem}. Look for {mem}'s entries around {ddate(x.date)}."))
            else:
                out.append(Check("info", f"The app doesn't know who {x.counterparty} is. Telling it on the "
                                         "Bank names page helps future matching."))
        if not is_bank and x.member:
            names = sorted(k for k, v in self.aliases.items() if v.lower() == x.member.lower())
            if names:
                out.append(Check("info", f"{x.member} usually pays from: {', '.join(names)}."))
        if not out:
            out.append(Check("info", "Nothing close was found."))
        return out
