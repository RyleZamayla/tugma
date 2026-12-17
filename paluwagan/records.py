"""Every change to the coop records goes through here, and each is written to the audit log
in the same database transaction (so a change without its log entry can't happen).

Rules:
- Money is Decimal with at most 2 decimals, and more than zero (savings adjustments may be negative).
- Edits and voids need a reason. Nothing is deleted: voiding keeps the row, marked with the reason.
- Linked records move together: a savings deposit is an entry plus that member's credit for
  the month; a loan payment is an entry plus a payment on the loan; a new loan can create its
  release entry. Editing or voiding the entry updates or voids the linked record too.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import hashlib
import hmac
import os
from datetime import date
from decimal import Decimal, InvalidOperation

from . import audit
from .db import CoopDB, money

# entry types offered for new entries -> direction
ENTRY_TYPES = {"Savings": "in", "Loan Payments": "in", "Other money in": "in",
               "Loans": "out", "transfer charges": "out", "Other money out": "out", "Payout": "out"}
ZERO = Decimal("0")


def payout_id(year: int, member_id: int) -> int:
    """The same on every copy, so two copies starting the payout list make the same rows."""
    return int(year) * 10 ** 12 + int(member_id)


class RecordError(ValueError):
    """A change that isn't allowed, with a message for the person making it."""


def amount(v, allow_negative: bool = False) -> Decimal:
    try:
        d = Decimal(str(v).replace(",", "").replace("₱", "").strip())
    except (InvalidOperation, ValueError):
        raise RecordError(f"'{v}' isn't an amount.") from None
    if d != d.quantize(Decimal("0.01")):
        raise RecordError("Amounts can have at most 2 decimals (centavos).")
    if d == 0 or (d < 0 and not allow_negative):
        raise RecordError("The amount must be more than zero.")
    if abs(d) >= Decimal("100000000"):
        raise RecordError("That amount is too large – check it.")
    return d.quantize(Decimal("0.01"))


def day(v) -> date:
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v))
    except ValueError:
        raise RecordError(f"'{v}' isn't a date.") from None


def need_reason(reason: str) -> str:
    r = (reason or "").strip()
    if len(r) < 3:
        raise RecordError("Say why (a few words) – it goes in the audit log.")
    return r


# roles of the people using the app. Only a System Administrator can manage people, share or replace
# the data, change the release rules, void records and release someone on hold. While nobody is a
# System Administrator (a new set of records), everyone can do everything, so the coop can set one up.
ROLES = {"sysadmin": "System Administrator", "admin": "Admin", "officer": "Officer"}
ADMIN_ONLY = "Only the System Administrator can {}."


def check_secret(role: str, secret: str) -> str:
    """A System Administrator has a password (8+ characters); anyone else an optional 4-digit PIN."""
    secret = secret or ""
    if role == "sysadmin":
        if len(secret) < 8:
            raise RecordError("A System Administrator's password needs at least 8 characters.")
    elif secret and (not secret.isdigit() or len(secret) != 4):
        raise RecordError("A PIN is 4 digits.")
    return secret


def has_sysadmin(con) -> bool:
    return con.execute("SELECT 1 FROM users WHERE role = 'sysadmin' AND active = 1").fetchone() is not None


def is_sysadmin(con, name: str) -> bool:
    return con.execute("SELECT 1 FROM users WHERE role = 'sysadmin' AND active = 1 AND name = ?",
                       ((name or "").strip(),)).fetchone() is not None


def may_admin(con, name: str) -> bool:
    """Can this person use the System Administrator's features?"""
    return not has_sysadmin(con) or is_sysadmin(con, name)


def hash_pin(pin: str) -> str:
    salt = os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2${salt}${h}"


def pin_ok(stored: str, pin: str) -> bool:
    if not stored:
        return True
    _, salt, h = stored.split("$")
    return hmac.compare_digest(h, hashlib.pbkdf2_hmac("sha256", (pin or "").encode(), bytes.fromhex(salt), 200_000).hex())


class Records:
    def __init__(self, db: CoopDB, user: str):
        if not (user or "").strip():
            raise RecordError("Choose who you are first.")
        self.db, self.con, self.user = db, db.con, user.strip()

    # ---------------------------------------------------------------- helpers
    def _admin_only(self, what: str) -> None:
        if not may_admin(self.con, self.user):
            raise RecordError(ADMIN_ONLY.format(what))

    def _row(self, table, rid):
        r = audit.row_dict(self.con, table, rid)
        if r is None:
            raise RecordError(f"That {table[:-1].replace('_', ' ')} doesn't exist.")
        return r

    def _log(self, action, table, rid, reason="", before=None):
        audit.append(self.con, self.user, action, table, rid, reason, before, audit.row_dict(self.con, table, rid))

    def _update(self, table, rid, changes: dict, reason: str, action: str = "edit") -> dict:
        before = self._row(table, rid)
        changes = {k: v for k, v in changes.items() if before.get(k) != v}
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            self.con.execute(f"UPDATE {table} SET {sets} WHERE {audit.TRACKED[table]} = ?",  # noqa: S608 – fixed names
                             (*changes.values(), rid))
            self._log(action, table, rid, reason, before)
        return changes

    def _member(self, member_id) -> dict:
        return self._row("members", int(member_id))

    def _ins(self, sql: str, args=(), rid=None):
        """INSERT with an id from this copy's block (or the id given), so copies can be merged."""
        t = re.match(r"\s*INSERT INTO (\w+)\(", sql).group(1)
        rid = self.db.new_id(t) if rid is None else rid
        self.con.execute(sql.replace(f"INSERT INTO {t}(", f"INSERT INTO {t}(id, ", 1).replace("VALUES(", "VALUES(?, ", 1),
                         (rid, *args))
        return SimpleNamespace(lastrowid=rid)

    def _next_txn_id(self) -> str:
        return self.db.new_txn_id()

    def _coop_year(self) -> int:
        return int(self.db.meta("coop_year", date.today().year))

    def _insert_txn(self, type_: str, when: date, amt: Decimal, member: dict | None, admin: str, note: str,
                    loan_id=None) -> str:
        tid = self._next_txn_id()
        inn = ENTRY_TYPES.get(type_, "in") == "in"
        self.con.execute(
            "INSERT INTO transactions(id, date, date_raw, type, member, member_id, admin, amount_in, amount_out, note,"
            " loan_id, source) VALUES(?,?,?,?,?,?,?,?,?,?,?, 'app')",
            (tid, when.isoformat(), when.isoformat(), type_, member["name"] if member else "",
             member["id"] if member else None, (admin or self.user).strip(), money(amt) if inn else "0.00",
             "0.00" if inn else money(amt), (note or "").strip(), loan_id))
        self._log("add", "transactions", tid)
        return tid

    # ---------------------------------------------------------------- entries
    def add_entry(self, type_: str, when, amt, member_id=None, admin: str = "", note: str = "",
                  loan_id=None, month: int | None = None, year: int | None = None) -> str:
        """Record money in or out. Savings also credit the member's month; Loan Payments go on the loan."""
        if type_ not in ENTRY_TYPES:
            raise RecordError(f"Unknown entry type '{type_}'.")
        if type_ == "Loans":
            raise RecordError("Record a loan release with New loan, so the loan is created too.")
        if type_ == "Payout":
            raise RecordError("Pay out a member from the Release page, so the payout list stays right.")
        when, amt = day(when), amount(amt)
        with self.con:
            if type_ == "Savings":
                if not member_id:
                    raise RecordError("Choose the member the savings are for.")
                m = self._member(member_id)
                if m["kind"] != "member":
                    raise RecordError(f"{m['name']} isn't a member, so can't have savings.")
                month = when.month if month in (None, "") else int(month)
                year = self._coop_year() if year in (None, "") else int(year)
                if not 0 <= month <= 12:
                    raise RecordError("The month must be 1–12 (or 0 for the initial deposit).")
                tid = self._insert_txn(type_, when, amt, m, admin, note)
                cur = self._ins("INSERT INTO savings_credits(member_id, year, month, amount, transaction_id, source)"
                                       " VALUES(?,?,?,?,?, 'app')", (m["id"], year, month, money(amt), tid))
                self._log("add", "savings_credits", cur.lastrowid)
                return tid
            if type_ == "Loan Payments":
                if not loan_id:
                    raise RecordError("Choose the loan this payment is for.")
                ln = self._row("loans", int(loan_id))
                if ln["voided"]:
                    raise RecordError("That loan was voided.")
                m = self._member(ln["member_id"]) if ln["member_id"] else None
                tid = self._insert_txn(type_, when, amt, m, admin, note, ln["id"])
                seq = self.con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM loan_payments WHERE loan_id = ?",
                                       (ln["id"],)).fetchone()[0]
                cur = self._ins("INSERT INTO loan_payments(loan_id, seq, amount, date, transaction_id, source)"
                                       " VALUES(?,?,?,?,?, 'app')", (ln["id"], seq, money(amt), when.isoformat(), tid))
                self._log("add", "loan_payments", cur.lastrowid)
                return tid
            m = self._member(member_id) if member_id else None
            return self._insert_txn(type_, when, amt, m, admin, note)

    def _links(self, tid: str):
        credit = self.con.execute("SELECT id FROM savings_credits WHERE transaction_id = ? AND voided = ''", (tid,)).fetchone()
        pay = self.con.execute("SELECT id FROM loan_payments WHERE transaction_id = ? AND voided = ''", (tid,)).fetchone()
        return (credit[0] if credit else None), (pay[0] if pay else None)

    def edit_entry(self, tid: str, changes: dict, reason: str) -> dict:
        """changes: any of date, amount, member_id, admin, note, month, year (month/year: savings only)."""
        reason = need_reason(reason)
        with self.con:
            t = self._row("transactions", tid)
            if t["voided"]:
                raise RecordError("This entry was voided, so it can't be edited. Record a new one instead.")
            inn = Decimal(t["amount_in"]) > 0
            new: dict = {}
            if "date" in changes:
                new["date"] = day(changes["date"]).isoformat()
                new["date_raw"] = new["date"]
            if "amount" in changes:
                new["amount_in" if inn else "amount_out"] = money(amount(changes["amount"]))
            if "member_id" in changes:
                if changes["member_id"] in (None, ""):
                    if t["type"].lower() == "savings":
                        raise RecordError("Savings must belong to a member.")
                    new.update(member_id=None)
                else:
                    m = self._member(changes["member_id"])
                    new.update(member_id=m["id"], member=m["name"])
            for k in ("admin", "note"):
                if k in changes:
                    new[k] = (changes[k] or "").strip()
            credit, pay = self._links(tid)
            if t["type"] == "Payout" and ({"amount_in", "amount_out", "member_id"} & new.keys()):
                raise RecordError("A payout's amount and member can't be changed. Void it (the member goes back on the payout list) and pay out again.")
            if pay and "member_id" in new:
                raise RecordError("A loan payment's member is the borrower. Void it and record it on the right loan.")
            done = self._update("transactions", tid, new, reason)
            if credit:
                c = self._row("savings_credits", credit)
                cc = {"amount": done.get("amount_in", c["amount"])}
                if "member_id" in done:
                    if self._member(done["member_id"])["kind"] != "member":
                        raise RecordError("Savings can only be credited to a member.")
                    cc["member_id"] = done["member_id"]
                if changes.get("month") not in (None, ""):
                    cc["month"] = int(changes["month"])
                if changes.get("year") not in (None, ""):
                    cc["year"] = int(changes["year"])
                done.update({f"credit_{k}": v for k, v in self._update("savings_credits", credit, cc, reason).items()})
            if pay:
                pc = {}
                if "date" in done:
                    pc["date"] = done["date"]
                if "amount_in" in done:
                    pc["amount"] = done["amount_in"]
                self._update("loan_payments", pay, pc, reason)
            if not done:
                raise RecordError("Nothing was changed.")
            return done

    def void_entry(self, tid: str, reason: str) -> None:
        self._admin_only("void entries")
        reason = need_reason(reason)
        with self.con:
            t = self._row("transactions", tid)
            if t["voided"]:
                raise RecordError("This entry is already voided.")
            credit, pay = self._links(tid)
            self._update("transactions", tid, {"voided": reason}, reason, "void")
            if credit:
                self._update("savings_credits", credit, {"voided": reason}, reason, "void")
            if pay:
                self._update("loan_payments", pay, {"voided": reason}, reason, "void")
            po = self.con.execute("SELECT id FROM payouts WHERE transaction_id = ? AND status = 'released'", (tid,)).fetchone()
            if po:
                self._update("payouts", po[0], {"status": "waiting", "amount": "", "released": "", "transaction_id": None},
                             f"payout entry voided: {reason}", "reopen")

    # ---------------------------------------------------------------- loans
    def add_loan(self, released, principal, term, member_id=None, new_borrower: str = "", kind: str = "non-member",
                 charge="0", rate="0.05", release_entry: bool = True, admin: str = "", note: str = "") -> int:
        released, principal = day(released), amount(principal)
        charge = amount(charge) if str(charge or "0").strip() not in ("", "0", "0.00") else ZERO
        try:
            term, rate = int(term), Decimal(str(rate))
        except (ValueError, InvalidOperation):
            raise RecordError("The term must be a whole number of months.") from None
        if not 1 <= term <= 60:
            raise RecordError("The term must be 1 to 60 months.")
        if not ZERO <= rate <= Decimal("0.5"):
            raise RecordError("The interest rate looks wrong (5% a month is 0.05).")
        with self.con:
            return self._add_loan(released, principal, term, rate, charge, member_id, new_borrower, kind,
                                  release_entry, admin, note)

    def _add_loan(self, released, principal, term, rate, charge, member_id, new_borrower, kind,
                  release_entry, admin, note) -> int:
        if member_id:
            m = self._member(member_id)
        elif (new_borrower or "").strip():
            m = self._member(self._add_member(new_borrower, kind, ZERO, False, "added with a loan"))
        else:
            raise RecordError("Choose the borrower, or type a new borrower's name.")
        total = principal + (principal * rate * term).quantize(Decimal("0.01")) + charge
        membership = "Member" if m["kind"] == "member" else "Non-Member"
        cur = self._ins(
            "INSERT INTO loans(borrower, member_id, membership, released, principal, term, rate, charge, total, note, source)"
            " VALUES(?,?,?,?,?,?,?,?,?,?, 'app')",
            (m["name"], m["id"], membership, released.isoformat(), money(principal), term, str(rate), money(charge),
             money(total), (note or "").strip()))
        lid = cur.lastrowid
        self._log("add", "loans", lid)
        if release_entry:
            tid = self._insert_txn("Loans", released, principal, m, admin, note or "loan release", lid)
            self._update("loans", lid, {"release_txn": tid}, "release entry recorded with the loan", "link")
        return lid

    def edit_loan(self, loan_id, changes: dict, reason: str) -> dict:
        """changes: any of released, principal, term, charge, rate, member_id, note. Total is worked out again."""
        reason = need_reason(reason)
        with self.con:
            ln = self._row("loans", int(loan_id))
            if ln["voided"]:
                raise RecordError("This loan was voided.")
            new: dict = {}
            if "released" in changes:
                new["released"] = day(changes["released"]).isoformat()
            if "principal" in changes:
                new["principal"] = money(amount(changes["principal"]))
            if "term" in changes:
                t = int(changes["term"])
                if not 1 <= t <= 60:
                    raise RecordError("The term must be 1 to 60 months.")
                new["term"] = t
            if "charge" in changes:
                c = str(changes["charge"] or "0").strip()
                new["charge"] = money(amount(c)) if c not in ("0", "0.00", "") else "0.00"
            if "rate" in changes:
                new["rate"] = str(Decimal(str(changes["rate"])))
            if changes.get("member_id"):
                m = self._member(changes["member_id"])
                new.update(member_id=m["id"], borrower=m["name"],
                           membership="Member" if m["kind"] == "member" else "Non-Member")
            if "note" in changes:
                new["note"] = (changes["note"] or "").strip()
            if {"principal", "term", "charge", "rate"} & new.keys():
                p, t = Decimal(new.get("principal", ln["principal"])), int(new.get("term", ln["term"]))
                r, c = Decimal(new.get("rate", ln["rate"])), Decimal(new.get("charge", ln["charge"]))
                new["total"] = money(p + (p * r * t).quantize(Decimal("0.01")) + c)
            done = self._update("loans", ln["id"], new, reason)
            if not done:
                raise RecordError("Nothing was changed.")
            return done

    def void_loan(self, loan_id, reason: str) -> None:
        self._admin_only("void loans")
        reason = need_reason(reason)
        with self.con:
            ln = self._row("loans", int(loan_id))
            if ln["voided"]:
                raise RecordError("This loan is already voided.")
            n = self.con.execute("SELECT COUNT(*) FROM loan_payments WHERE loan_id = ? AND voided = ''", (ln["id"],)).fetchone()[0]
            if n:
                raise RecordError(f"This loan has {n} payment(s). Void those entries first if they were wrong.")
            self._update("loans", ln["id"], {"voided": reason}, reason, "void")
            rq = self.con.execute("SELECT id FROM loan_requests WHERE loan_id = ? AND status = 'released'", (ln["id"],)).fetchone()
            if rq:
                self._update("loan_requests", rq[0], {"status": "waiting", "loan_id": None},
                             f"loan voided: {reason}", "reopen")
            if ln["release_txn"]:
                t = self._row("transactions", ln["release_txn"])
                if not t["voided"]:
                    self._update("transactions", t["id"], {"voided": reason}, reason, "void")

    # ---------------------------------------------------------------- members & savings
    def _add_member(self, name, kind, shares, officer, note) -> int:
        name = " ".join((name or "").split())
        if not name:
            raise RecordError("Type a name.")
        if kind not in ("member", "non-member"):
            raise RecordError("Choose member or non-member.")
        if self.con.execute("SELECT 1 FROM members WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
            raise RecordError(f"There's already someone called {name}.")
        cur = self._ins("INSERT INTO members(name, kind, shares, officer, note, source) VALUES(?,?,?,?,?, 'app')",
                               (name, kind, money(shares or 0), int(bool(officer)), (note or "").strip()))
        self._log("add", "members", cur.lastrowid)
        return cur.lastrowid

    def add_member(self, name, kind="member", shares="0", officer=False, note="") -> int:
        sh = Decimal(str(shares or 0))
        if sh < 0:
            raise RecordError("Shares can't be negative.")
        with self.con:
            return self._add_member(name, kind, sh, officer, note)

    def edit_member(self, member_id, changes: dict, reason: str) -> dict:
        """changes: any of name, kind, shares, officer, note. A new name is copied onto their entries and loans."""
        reason = need_reason(reason)
        with self.con:
            m = self._member(member_id)
            new: dict = {}
            if "name" in changes:
                n = " ".join((changes["name"] or "").split())
                if not n:
                    raise RecordError("Type a name.")
                if n.lower() != m["name"].lower() and self.con.execute(
                        "SELECT 1 FROM members WHERE name = ? COLLATE NOCASE", (n,)).fetchone():
                    raise RecordError(f"There's already someone called {n}.")
                new["name"] = n
            if "kind" in changes:
                if changes["kind"] not in ("member", "non-member"):
                    raise RecordError("Choose member or non-member.")
                new["kind"] = changes["kind"]
            if "shares" in changes:
                sh = Decimal(str(changes["shares"] or 0))
                if sh < 0:
                    raise RecordError("Shares can't be negative.")
                new["shares"] = money(sh)
            if "officer" in changes:
                new["officer"] = int(bool(changes["officer"]))
            if "note" in changes:
                new["note"] = (changes["note"] or "").strip()
            done = self._update("members", m["id"], new, reason)
            if not done:
                raise RecordError("Nothing was changed.")
            if "name" in done:     # keep the name on their entries and loans in step
                for (tid,) in self.con.execute("SELECT id FROM transactions WHERE member_id = ?", (m["id"],)).fetchall():
                    self._update("transactions", tid, {"member": done["name"]}, f"member renamed: {reason}")
                for (lid,) in self.con.execute("SELECT id FROM loans WHERE member_id = ?", (m["id"],)).fetchall():
                    self._update("loans", lid, {"borrower": done["name"]}, f"member renamed: {reason}")
            return done

    def adjust_savings(self, member_id, year: int, month: int, amt, reason: str) -> int:
        """Correct a member's credited savings for a month without an entry (e.g. a mistake on the old sheet)."""
        reason = need_reason(reason)
        a = amount(amt, allow_negative=True)
        if not 0 <= int(month) <= 12:
            raise RecordError("The month must be 1–12 (or 0 for initial).")
        with self.con:
            m = self._member(member_id)
            if m["kind"] != "member":
                raise RecordError(f"{m['name']} isn't a member.")
            cur = self._ins("INSERT INTO savings_credits(member_id, year, month, amount, source, note)"
                                   " VALUES(?,?,?,?, 'adjust', ?)", (m["id"], int(year), int(month), money(a), reason))
            audit.append(self.con, self.user, "adjust", "savings_credits", cur.lastrowid, reason, None,
                         audit.row_dict(self.con, "savings_credits", cur.lastrowid))
            return cur.lastrowid

    # ---------------------------------------------------------------- people using the app
    def add_user(self, name: str, role: str = "officer", pin: str = "") -> int:
        if has_sysadmin(self.con):
            self._admin_only("add people")
        name = " ".join((name or "").split())
        if not name:
            raise RecordError("Type a name.")
        role = role if role in ROLES else "officer"
        pin = check_secret(role, pin)
        with self.con:
            if self.con.execute("SELECT 1 FROM users WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
                raise RecordError(f"{name} is already on the list.")
            cur = self._ins("INSERT INTO users(name, role, pin) VALUES(?,?,?)", (name, role, hash_pin(pin) if pin else ""))
            self._log("add", "users", cur.lastrowid)
            return cur.lastrowid

    def set_role(self, user_id: int, role: str, reason: str, password: str = "") -> None:
        """Change what someone may do. Making someone System Administrator needs a password for them."""
        self._admin_only("change someone's role")
        reason = need_reason(reason)
        if role not in ROLES:
            raise RecordError("Choose a role.")
        with self.con:
            u = self._row("users", int(user_id))
            if u["role"] == role:
                raise RecordError(f"{u['name']} is already {ROLES[role]}.")
            changes = {"role": role}
            if u["role"] == "sysadmin":
                n = self.con.execute("SELECT COUNT(*) FROM users WHERE role = 'sysadmin' AND active = 1").fetchone()[0]
                if n <= 1:
                    raise RecordError("There must always be a System Administrator. Make someone else one first.")
                changes["pin"] = ""          # their password was for the System Administrator; they can set a PIN
            if role == "sysadmin":
                changes["pin"] = hash_pin(check_secret("sysadmin", password))
            self._update("users", u["id"], changes, reason, "role")

    def set_pin(self, user_id: int, old: str, new: str) -> None:
        """Someone changes their own PIN (or password, for a System Administrator)."""
        with self.con:
            u = self._row("users", int(user_id))
            if u["name"] != self.user:
                raise RecordError("Only that person can change their own PIN.")
            word = "password" if u["role"] == "sysadmin" else "PIN"
            if not pin_ok(u["pin"], old):
                raise RecordError(f"The current {word} is wrong.")
            new = check_secret(u["role"], new)
            self._update("users", u["id"], {"pin": hash_pin(new) if new else ""},
                         f"{word} changed" if new else f"{word} removed", "pin")

    def clear_pin(self, user_id: int, reason: str) -> None:
        """The System Administrator clears someone's forgotten PIN (logged)."""
        self._admin_only("reset a PIN")
        reason = need_reason(reason)
        with self.con:
            u = self._row("users", int(user_id))
            if u["role"] == "sysadmin":
                raise RecordError("A System Administrator's password can't be cleared here. "
                                  "If it's forgotten, set a new one with the command: paluwagan admin <workspace folder>")
            self._update("users", u["id"], {"pin": ""}, reason, "pin cleared")

    def setup_sysadmin(self, name: str, password: str) -> int:
        """Command line only (`paluwagan admin`): make someone System Administrator with a new password,
        adding them if needed. It's how the first one is set up and how a forgotten password is reset;
        it's logged like any other change."""
        name = " ".join((name or "").split())
        if not name:
            raise RecordError("Type a name.")
        secret = hash_pin(check_secret("sysadmin", password))
        with self.con:
            u = self.con.execute("SELECT id FROM users WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
            if u is None:
                cur = self._ins("INSERT INTO users(name, role, pin) VALUES(?,?,?)", (name, "sysadmin", secret))
                self._log("add", "users", cur.lastrowid, "System Administrator set up from the command line")
                return cur.lastrowid
            self._update("users", u[0], {"role": "sysadmin", "pin": secret, "active": 1},
                         "System Administrator set up from the command line", "role")
            return u[0]

    # ---------------------------------------------------------------- release queues
    def _check_holds(self, held: list[str], override: str) -> str:
        """Releasing someone on hold needs a reason; it's logged with the release."""
        if not held:
            return ""
        if not may_admin(self.con, self.user):
            raise RecordError("They're on hold (" + "; ".join(held) + "). " + ADMIN_ONLY.format("release someone on hold"))
        if len((override or "").strip()) < 3:
            raise RecordError("They're on hold (" + "; ".join(held) + "). Say why they should be released anyway.")
        return "released despite hold: " + override.strip() + " [held: " + "; ".join(held) + "]"

    def add_request(self, amount_, term, requested=None, member_id=None, new_borrower: str = "",
                    kind: str = "non-member", note: str = "") -> int:
        a = amount(amount_)
        try:
            term = int(term)
        except (TypeError, ValueError):
            raise RecordError("The term must be a whole number of months.") from None
        if not 1 <= term <= 60:
            raise RecordError("The term must be 1 to 60 months.")
        when = day(requested or date.today())
        with self.con:
            if member_id:
                m = self._member(member_id)
            elif (new_borrower or "").strip():
                m = self._member(self._add_member(new_borrower, kind, ZERO, False, "added with a loan request"))
            else:
                raise RecordError("Choose who is asking, or type a new borrower's name.")
            pos = self.con.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM loan_requests").fetchone()[0]
            cur = self._ins("INSERT INTO loan_requests(member_id, amount, term, requested, position, note)"
                                   " VALUES(?,?,?,?,?,?)", (m["id"], money(a), term, when.isoformat(), pos, (note or "").strip()))
            self._log("add", "loan_requests", cur.lastrowid)
            return cur.lastrowid

    def edit_request(self, req_id, changes: dict, reason: str) -> dict:
        reason = need_reason(reason)
        with self.con:
            r = self._row("loan_requests", int(req_id))
            if r["status"] != "waiting":
                raise RecordError("Only a waiting request can be changed.")
            new = {}
            if "amount" in changes:
                new["amount"] = money(amount(changes["amount"]))
            if "term" in changes:
                t = int(changes["term"])
                if not 1 <= t <= 60:
                    raise RecordError("The term must be 1 to 60 months.")
                new["term"] = t
            if "requested" in changes:
                new["requested"] = day(changes["requested"]).isoformat()
            if "note" in changes:
                new["note"] = (changes["note"] or "").strip()
            done = self._update("loan_requests", r["id"], new, reason)
            if not done:
                raise RecordError("Nothing was changed.")
            return done

    def cancel_request(self, req_id, reason: str) -> None:
        reason = need_reason(reason)
        with self.con:
            r = self._row("loan_requests", int(req_id))
            if r["status"] != "waiting":
                raise RecordError("Only a waiting request can be cancelled.")
            self._update("loan_requests", r["id"], {"status": "cancelled", "closed_reason": reason}, reason, "cancel")

    def release_request(self, req_id, released, charge="0", rate="0.05", admin: str = "", note: str = "",
                        held: list[str] | None = None, override: str = "") -> int:
        """Release a waiting request as a loan (with its release entry)."""
        why = self._check_holds(held or [], override)
        released = day(released)
        charge = amount(charge) if str(charge or "0").strip() not in ("", "0", "0.00") else ZERO
        with self.con:
            r = self._row("loan_requests", int(req_id))
            if r["status"] != "waiting":
                raise RecordError("This request isn't waiting any more.")
            lid = self._add_loan(released, Decimal(r["amount"]), int(r["term"]), Decimal(str(rate)), charge,
                                 r["member_id"], "", "", True, admin, note or r["note"])
            self._update("loan_requests", r["id"], {"status": "released", "loan_id": lid}, why or "released", "release")
            return lid

    def move(self, kind: str, item_id, direction: int) -> None:
        """Officers' order: move a waiting item up (-1) or down (+1)."""
        table = {"loan": "loan_requests", "payout": "payouts"}[kind]
        with self.con:
            ids = [r[0] for r in self.con.execute(
                f"SELECT id FROM {table} WHERE status = 'waiting' ORDER BY position, id")]  # noqa: S608
            i = ids.index(int(item_id))
            j = i + (1 if direction > 0 else -1)
            if not 0 <= j < len(ids):
                return
            ids[i], ids[j] = ids[j], ids[i]
            for pos, rid in enumerate(ids, 1):
                if self.con.execute(f"SELECT position FROM {table} WHERE id = ?", (rid,)).fetchone()[0] != pos:  # noqa: S608
                    self._update(table, rid, {"position": pos}, "moved " + ("down" if direction > 0 else "up")
                                 if rid == int(item_id) else "order shifted", "move")

    def start_payouts(self, year: int) -> int:
        """Put every member on the year's payout list (members already on it are skipped)."""
        n = 0
        with self.con:
            pos = self.con.execute("SELECT COALESCE(MAX(position), 0) FROM payouts WHERE year = ?", (int(year),)).fetchone()[0]
            for (mid,) in self.con.execute("SELECT id FROM members WHERE kind = 'member' AND id NOT IN "
                                           "(SELECT member_id FROM payouts WHERE year = ?) ORDER BY id", (int(year),)).fetchall():
                pos += 1
                cur = self._ins("INSERT INTO payouts(member_id, year, position) VALUES(?,?,?)", (mid, int(year), pos),
                                rid=payout_id(int(year), mid))
                self._log("add", "payouts", cur.lastrowid, f"payout list for {year}")
                n += 1
        return n

    def release_payout(self, payout_id, when, amt, admin: str = "", note: str = "",
                       held: list[str] | None = None, override: str = "") -> str:
        why = self._check_holds(held or [], override)
        when, a = day(when), amount(amt)
        with self.con:
            p = self._row("payouts", int(payout_id))
            if p["status"] != "waiting":
                raise RecordError("This member was already paid out.")
            m = self._member(p["member_id"])
            tid = self._insert_txn("Payout", when, a, m, admin, note or f"year-end payout {p['year']}")
            self._update("payouts", p["id"], {"status": "released", "amount": money(a), "released": when.isoformat(),
                                              "transaction_id": tid}, why or "paid out", "release")
            return tid

    def add_hold(self, member_id, reason: str) -> int:
        reason = need_reason(reason)
        with self.con:
            m = self._member(member_id)
            if self.con.execute("SELECT 1 FROM holds WHERE member_id = ? AND lifted = ''", (m["id"],)).fetchone():
                raise RecordError(f"{m['name']} is already on hold. Lift that hold first, or add to its reason.")
            cur = self._ins("INSERT INTO holds(member_id, reason, since) VALUES(?,?,?)",
                                   (m["id"], reason, date.today().isoformat()))
            self._log("hold", "holds", cur.lastrowid, reason)
            return cur.lastrowid

    def lift_hold(self, hold_id, reason: str) -> None:
        reason = need_reason(reason)
        with self.con:
            h = self._row("holds", int(hold_id))
            if h["lifted"]:
                raise RecordError("This hold was already lifted.")
            self._update("holds", h["id"], {"lifted": reason}, reason, "lift")

    def set_setting(self, key: str, value: str, reason: str = "") -> None:
        self._admin_only("change the release rules")
        from .release import DEFAULTS, ORDER_MODES
        if key not in DEFAULTS:
            raise RecordError(f"Unknown setting '{key}'.")
        value = str(value)
        if key.startswith("order_") and value not in ORDER_MODES:
            raise RecordError("Choose one of the three ways to order.")
        if key.startswith("hold_") and key != "hold_bank_days" and value not in ("0", "1"):
            raise RecordError("That setting is on or off.")
        if key == "hold_bank_days" and not (value.isdigit() and 1 <= int(value) <= 366):
            raise RecordError("Days must be 1 to 366.")
        with self.con:
            if self.con.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone():
                self._update("settings", key, {"value": value}, reason or "setting changed")
            else:
                self.con.execute("INSERT INTO settings(key, value) VALUES(?, ?)", (key, value))
                audit.append(self.con, self.user, "set", "settings", key, reason or f"was {DEFAULTS[key]} (default)",
                             None, audit.row_dict(self.con, "settings", key))

    def set_rotation(self, member_ids: list[int], reason: str = "") -> None:
        """The fixed turn list, first to last. People left out are removed from it."""
        self._admin_only("change the rotation")
        ids = [int(x) for x in member_ids]
        if len(set(ids)) != len(ids):
            raise RecordError("Someone is on the rotation twice.")
        with self.con:
            for mid in ids:
                self._member(mid)
            have = {r[0]: r[1] for r in self.con.execute("SELECT member_id, position FROM rotation")}
            for mid, pos in list(have.items()):
                if mid not in ids:
                    before = audit.row_dict(self.con, "rotation", mid)
                    self.con.execute("DELETE FROM rotation WHERE member_id = ?", (mid,))
                    audit.append(self.con, self.user, "remove", "rotation", mid, reason or "taken off the rotation", before, None)
            for pos, mid in enumerate(ids, 1):
                if mid not in have:
                    self.con.execute("INSERT INTO rotation(member_id, position) VALUES(?, ?)", (mid, pos))
                    self._log("add", "rotation", mid, reason or "added to the rotation")
                elif have[mid] != pos:
                    self._update("rotation", mid, {"position": pos}, reason or "rotation reordered", "move")
