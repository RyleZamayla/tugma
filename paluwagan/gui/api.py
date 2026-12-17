"""Everything the window asks Python for. Methods are called from JavaScript.

Money leaves Python as strings (exact Decimal text); the page only formats it.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import traceback
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .. import audit
from ..bank import BankTxn
from ..coverage import parse_unavailable, periods, unavailable_reason
from ..evidence import Explainer
from ..coop import coop_summary, loan_views, member_statement
from ..crosscheck import same_person
from ..ledger import LedgerEntry
from ..records import ADMIN_ONLY, ENTRY_TYPES, ROLES, RecordError, Records, has_sysadmin, may_admin, pin_ok
from .. import release as rel
from .. import sync
from .. import desktop
from ..desktop import copy_text, open_path
from ..recon import (BANK_ONLY_KINDS, MERCHANT_PERSONAL, Match, fund_position, gap_breakdown, holder_summary,
                     member_summary, monthly_summary)
from ..report import export
from ..store import Workspace

ZERO = Decimal("0")

# gap_breakdown label -> (plain title, plain explanation, list to open)
GAP_TEXT = {
    "Account holder's own money put in": (
        "Account holder's own money put in",
        "Deposits you marked as the account holder's personal money, or sent from the holder's own name.", "personal"),
    "Account holder's own money taken out": (
        "Account holder's own money taken out",
        "Withdrawals and transfers you marked as the account holder's personal money.", "personal"),
    MERCHANT_PERSONAL: (
        "Account holder's card and shop payments",
        "'Payment to Merchant' debits, counted as the account holder's own spending. You can turn this off on this page.",
        "personal"),
    "Bank lines with no sheet row (net in − out)": (
        "Bank money not recorded in the sheet",
        "Transfers in or out of the account that nobody logged in the sheet.", "bank"),
    "Sheet rows with no bank line (reverses their net)": (
        "Sheet entries the bank doesn't show",
        "Entries logged in the sheet with no matching bank transaction, e.g. cash payments or typos.", "sheet"),
    "'Payment to Merchant' debits (not in sheet)": (
        "Shop payments from the account",
        "'Payment to Merchant' debits. These are never in the sheet.", "charges"),
    "InstaPay fees, reloads, interest & tax (net)": (
        "Bank fees, phone reloads, interest and tax",
        "Charged or paid by the bank itself.", "charges"),
    "Pass-through pairs (in vs out)": (
        "Money in and straight back out",
        "Came in and was sent out again within 2 days. It nets to almost zero.", "passthrough"),
    "Matched items: amount differences (e.g. less ₱10 fee)": (
        "Small differences on matched items",
        "Usually the ₱10 transfer fee taken out of a payout.", "matched"),
    "Matched to sheet rows dated outside the statements": (
        "Matched to sheet entries just outside the statement dates",
        "The bank line is inside a statement but the sheet date is just before or after it.", "matched"),
    "Items you marked as ignored (bank − sheet)": (
        "Items you set aside",
        "Things you dismissed with a reason, like cash paid to an admin.", "dismissed"),
    "Bank movement between statements (no statement for those dates)": (
        "Bank movement on dates with no statement",
        "The balance changed between two statements, so a statement is missing.", "files"),
    "Unexplained remainder": (
        "Not explained",
        "This should always be zero. If it isn't, a statement may have been read wrongly.", ""),
}

STATUS_TEXT = {
    "matched": "Matched", "linked": "Matched by you", "suggested": "Possible match",
    "unmatched-bank": "Not in sheet", "unmatched-sheet": "Not found in bank",
    "ignored": "Set aside", "pass-through": "In and straight out",
    "bank charge": "Bank charge", "no statement": "No statement yet",
    "unavailable": "No statement from BPI", "transfer charges": "Fee row",
    "personal": "Account holder's own",
}

KIND_TEXT = {
    "fee": "InstaPay transfer fee", "interest": "Interest earned", "tax": "Tax withheld on interest",
    "merchant": "Shop payment (Payment to Merchant)", "phone_reload": "Phone reload",
    "interbank_in": "Transfer in from another bank", "remittance_in": "Remittance in",
    "transfer_out": "Transfer out to another bank", "fund_in": "BPI transfer in",
    "fund_out": "BPI transfer out", "payroll_in": "Payroll credit", "atm_deposit": "Cash deposit at ATM",
}


def money(x) -> str:
    return f"{Decimal(x):.2f}"


def iso(d) -> str:
    return d.isoformat() if isinstance(d, date) else ""


def _app_version() -> str:
    try:
        from importlib.metadata import version
        return version("paluwagan-reconciler")
    except Exception:
        return ""


def _count_by(changes) -> dict:
    out: dict[str, int] = {}
    for c in changes:
        k = sync.TABLE_LABEL.get(c.table, c.table)
        out[k] = out.get(k, 0) + 1
    return out


class Api:
    def __init__(self, ws: Workspace):
        self._ws = ws
        self._r = None
        self._window = None
        self._lock = threading.RLock()
        self._error = ""
        self._names: dict = {}
        self._user = ""        # who is using the app (chosen on open); stamped on every change
        self._sync = None      # an opened backup file waiting to be merged: (Incoming, Plan)

    # ------------------------------------------------------------------ helpers
    def _safe(fn):  # noqa: N805 – decorator
        def wrap(self, *a, **k):
            with self._lock:
                try:
                    return fn(self, *a, **k)
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    return {"error": str(e)}
        wrap.__name__ = fn.__name__
        return wrap

    def _ensure(self):
        if self._r is None:
            self._run()
        return self._r

    def _run(self):
        self._r = None
        has_st, has_wb = self._ws.has_files()
        if not (has_st and has_wb):
            return None
        self._r = self._ws.run()
        r = self._r
        self._mb = r.match_for_bank()
        self._ml = r.match_for_ledger()
        self._sugg_b = {b.id: m for m in r.suggestions for b in m.bank}
        self._sugg_l = {l.id: m for m in r.suggestions for l in m.ledger}
        self._pass_b = {b.id: m for m in r.passthrough for b in m.bank}
        self._bmap = {b.id: b for b in r.bank_all}
        self._lmap = {l.id: l for l in r.ledger_all}
        self._scope_ids = {l.id for l in r.ledger_scope}
        self._unav = parse_unavailable(self._ws.state.unavailable)
        self._label = self._ws.ledger_label()
        self._ex = Explainer(r)
        self._ev = {}
        return r

    def _evidence(self, m: Match):
        key = id(m)
        if key not in self._ev:
            self._ev[key] = self._ex.evidence(m)
        return self._ev[key]

    def _status_bank(self, b: BankTxn) -> str:
        r = self._r
        if b.id in r.ignored_bank:
            return "ignored"
        if b.id in self._mb:
            return "linked" if self._mb[b.id].method == "manual" else "matched"
        if b.kind == "merchant" and r.settings.merchant_is_personal:
            return "personal"
        if b.kind in BANK_ONLY_KINDS:
            return "bank charge"
        if b.id in r.personal_reasons:
            return "personal"
        if b.id in self._pass_b:
            return "pass-through"
        if b.id in self._sugg_b:
            return "suggested"
        return "unmatched-bank"

    def _status_sheet(self, l: LedgerEntry) -> str:
        r = self._r
        if l.id in r.ignored_ledger:
            return "ignored"
        if l.id in self._ml:
            return "linked" if self._ml[l.id].method == "manual" else "matched"
        if l.type.lower() == "transfer charges":
            return "transfer charges"
        if l.id not in self._scope_ids:
            return "unavailable" if unavailable_reason(l.date, self._unav) else "no statement"
        if l.id in self._sugg_l:
            return "suggested"
        return "unmatched-sheet"

    def _bank_dict(self, b: BankTxn, with_match=True) -> dict:
        st = self._status_bank(b)
        d = {
            "id": b.id, "side": "bank", "date": iso(b.date), "dir": b.direction,
            "amount": money(b.amount), "name": b.counterparty,
            "what": KIND_TEXT.get(b.kind) or b.description.title(),
            "details": b.details, "bankText": b.description, "status": st, "statusText": STATUS_TEXT[st],
            "kind": b.kind, "members": self._bank_members(b),
            "note": self._ws.state.notes.get(b.id, ""),
            "reason": self._r.ignored_bank.get(b.id, "") or self._r.personal_reasons.get(b.id, "") or (
                "card/shop payment, counted as the holder's spending" if st == "personal" else ""),
            "personalByYou": b.id in self._ws.state.personal_bank,
            "statement": b.statement,
            "ref": {"file": b.statement, "page": b.page, "line": b.raw, "balance": money(b.balance),
                    "text": f"BPI statement {b.statement}, page {b.page}: {iso(b.date)} "
                            f"{'credit' if b.direction == 'in' else 'debit'} {money(b.amount)}, "
                            f"balance after {money(b.balance)} – “{b.raw}”"},
        }
        if with_match and b.id in self._mb:
            d["partners"] = [self._sheet_dict(l, False) for l in self._mb[b.id].ledger]
            d["matchWhy"] = self._mb[b.id].reason
        return d

    def _bank_members(self, b: BankTxn) -> list[str]:
        mem = set()
        if b.counterparty:
            al = self._r.aliases.get(b.counterparty.upper()) or self._r.learned_aliases.get(b.counterparty.upper())
            if al:
                mem.add(al)
        for m in (self._mb.get(b.id), self._sugg_b.get(b.id)):
            if m:
                mem.update(l.member for l in m.ledger if l.member)
        return sorted(mem)

    def _sheet_dict(self, l: LedgerEntry, with_match=True) -> dict:
        st = self._status_sheet(l)
        d = {
            "id": l.id, "side": "sheet", "row": l.row, "date": iso(l.date), "dateRaw": l.date_raw,
            "dir": l.direction, "amount": money(l.amount), "name": l.member,
            "what": l.type, "admin": l.admin, "sheetNote": l.note,
            "status": st, "statusText": STATUS_TEXT[st], "members": [l.member] if l.member else [],
            "note": self._ws.state.notes.get(l.id, ""),
            "reason": self._r.ignored_ledger.get(l.id, "") or (
                unavailable_reason(l.date, self._unav) if st == "unavailable" else ""),
            "ref": {"sheet": self._ws.sheet, "row": l.row, "checked": l.checked, "entry": l.id,
                    "text": (f"{self._label}, {self._ws.sheet} row {l.row} (cells A{l.row}:J{l.row}): " if l.row
                             else f"Tugma entry {l.id}: ") +
                            f"{l.date_raw or iso(l.date)} · {l.type} · {l.member} · "
                            f"{'deposit' if l.direction == 'in' else 'withdrawal'} {money(l.amount)}"
                            f"{' · logged by ' + l.admin if l.admin else ''}"
                            f"{' · checked ✓' if l.checked else ''}"},
        }
        if with_match and l.id in self._ml:
            d["partners"] = [self._bank_dict(b, False) for b in self._ml[l.id].bank]
            d["matchWhy"] = self._ml[l.id].reason
        return d

    def _match_dict(self, m: Match, n: int = 0) -> dict:
        ev = self._evidence(m)
        return {"n": n, "bank": [self._bank_dict(b, False) for b in m.bank],
                "sheet": [self._sheet_dict(l, False) for l in m.ledger],
                "why": m.reason or m.method, "method": m.method, "note": m.note,
                "diff": money(m.diff), "confidence": ev.confidence, "label": ev.label,
                "checks": [{"level": c.level, "text": c.text} for c in ev.checks]}

    # ------------------------------------------------------------------ files
    @_safe
    def files(self) -> dict:
        infos = self._ws.statement_infos()
        has_st, has_wb = self._ws.has_files()
        wb = None
        rows = []
        if has_wb:
            name = "?"
            try:
                name = self._ws.ledger_label()
                rows = self._ws.load_ledger()
                dated = [l.date for l in rows if l.date]
                wb = {"name": name, "rows": len(rows), "db": self._ws.uses_db(),
                      "first": iso(min(dated)) if dated else "", "last": iso(max(dated)) if dated else ""}
            except Exception as e:  # noqa: BLE001
                wb = {"name": name, "error": str(e)}
        try:
            book = self._ws.workbook_path().name
        except FileNotFoundError:
            book = ""
        sts = [st for _, st, _ in infos if st]
        stmts = []
        for p, st, err in infos:
            if st is None:
                stmts.append({"file": p.name, "error": err})
            else:
                stmts.append({"file": p.name, "start": iso(st.period_start), "end": iso(st.period_end),
                              "label": st.label, "account": st.account, "lines": len(st.txns),
                              "problems": st.problems})
        stmts.sort(key=lambda x: x.get("start", ""))
        accounts = sorted({s.account for s in sts if s.account})
        pers = periods(sts, rows, self._ws.state.unavailable)
        return {
            "folder": str(self._ws.folder), "sheet": self._ws.sheet,
            "statements": stmts, "workbook": wb, "accounts": accounts,
            "periods": [{"start": iso(p.start), "end": iso(p.end), "status": p.status,
                         "reason": p.reason, "rows": len(p.rows),
                         "in": money(p.sheet_in), "out": money(p.sheet_out)} for p in pers],
            "unavailable": self._ws.state.unavailable,
            "ready": bool(sts) and bool(wb) and "error" not in (wb or {}),
            "coop": self._coop_info(), "bookOnDisk": book,
            "platform": sys.platform,
            "homeNote": desktop.HOME_NOTE,
        }

    def _dialog(self, multiple: bool, types: tuple[str, ...]):
        import webview
        if not self._window:
            return []
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=multiple,
                                             file_types=types)
        return list(res or [])

    def pick_statements(self) -> dict:
        paths = self._dialog(True, ("BPI statements (*.pdf;*.PDF)",))
        return self.add_files(paths)

    def pick_workbook(self) -> dict:
        paths = self._dialog(False, ("Excel workbook (*.xlsx;*.xlsm)",))
        return self.add_files(paths)

    @_safe
    def add_files(self, paths: list[str]) -> dict:
        msgs = []
        for x in paths or []:
            suf = Path(x).suffix.lower()
            if suf in (".xlsx", ".xlsm"):
                ok, m = self._ws.set_workbook(x)
            elif suf == ".pdf":
                ok, m = self._ws.add_statement(x)
            else:
                ok, m = False, f"{Path(x).name}: not a PDF or Excel file, so it was skipped"
            msgs.append({"ok": ok, "text": m})
        if paths:
            self._r = None
        return {"messages": msgs}

    @_safe
    def remove_statement(self, name: str) -> dict:
        self._ws.remove_statement(name)
        self._r = None
        return {"messages": [{"ok": True, "text": f"Removed {name}. A copy is kept in the workspace's old/ folder."}]}

    @_safe
    def mark_unavailable(self, start: str, end: str, reason: str) -> dict:
        self._ws.mark_unavailable(start, end, reason)
        self._r = None
        return {"ok": True}

    @_safe
    def unmark_unavailable(self, start: str, end: str) -> dict:
        self._ws.unmark_unavailable(start, end)
        self._r = None
        return {"ok": True}

    # ------------------------------------------------------------------ start over
    @_safe
    def backups(self) -> dict:
        return {"backups": self._ws.list_backups()}

    @_safe
    def start_over(self, clear_files: bool) -> dict:
        if (no := self._admin_gate("start over")):
            return no
        d = self._ws.start_over(bool(clear_files))
        self._r = None
        where = f"backups/{d.name}" if d else ""
        return {"ok": True, "backup": where}

    @_safe
    def restore_backup(self, name: str) -> dict:
        if (no := self._admin_gate("restore a backup")):
            return no
        self._ws.restore_backup(name)
        self._r = None
        return {"ok": True}

    # ------------------------------------------------------------------ summary
    @_safe
    def summary(self) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        st = r.statements
        bank_net = st[-1].ending - st[0].beginning
        gb = gap_breakdown(r)
        sheet_net = gb[1][1]
        gap = gb[-1][1]
        parts = []
        for k, v in gb[2:-1]:
            title, expl, target = GAP_TEXT.get(k, (k, "", ""))
            parts.append({"title": title, "explain": expl, "amount": money(v), "target": target})
        n_scope = len([l for l in r.ledger_scope])
        n_found = len([l for l in r.ledger_scope if l.id in self._ml])
        n_set = len([l for l in r.ledger_scope if l.id in r.ignored_ledger])
        pers = periods(st, r.ledger_all, self._ws.state.unavailable)
        outside = [{"start": iso(p.start), "end": iso(p.end), "status": p.status, "reason": p.reason,
                    "rows": len(p.rows), "in": money(p.sheet_in), "out": money(p.sheet_out)}
                   for p in pers if p.status != "covered" and p.rows]
        months = []
        for x in monthly_summary(r):
            months.append({"month": x["month"],
                           "bankIn": money(x["bank_in"]), "sheetIn": money(x["sheet_in"]),
                           "bankOut": money(x["bank_out"]), "sheetOut": money(x["sheet_out"]),
                           "openBank": money(x["unm_bank_in"] + x["unm_bank_out"]),
                           "openSheet": money(x["unm_sheet_in"] + x["unm_sheet_out"])})
        problems = [f"{s.file}: {p}" for s in st for p in s.problems]
        return {
            "start": iso(st[0].period_start), "end": iso(st[-1].period_end),
            "statements": len(st), "verified": not problems, "problems": problems,
            "opening": money(st[0].beginning), "closing": money(st[-1].ending),
            "bankNet": money(bank_net), "sheetNet": money(sheet_net), "gap": money(gap),
            "parts": parts,
            "sheetRows": n_scope, "sheetFound": n_found, "sheetSetAside": n_set,
            "counts": self._counts(),
            "outside": outside, "months": months,
            "workbook": self._label,
            "holder": self._holder(), "fund": self._fund(),
        }

    def _holder(self) -> dict:
        r = self._r
        h = holder_summary(r)
        return {"in": money(h["in"]), "out": money(h["out"]), "merchant": money(h["merchant"]),
                "net": money(h["net"]), "lines": h["lines"], "merchantLines": h["merchant_lines"],
                "marked": h["marked"], "byName": h["by_name"], "names": r.holder_names,
                "merchantIsPersonal": r.settings.merchant_is_personal}

    def _fund(self) -> dict | None:
        fp = fund_position(self._r)
        if not fp:
            return None
        return {k: (iso(v) if isinstance(v, date) else money(v)) for k, v in fp.items()}

    def _counts(self) -> dict:
        r = self._r
        return {
            "suggestions": len(r.suggestions),
            "bank": len(r.unmatched_bank), "bankAmount": money(sum((b.amount for b in r.unmatched_bank), ZERO)),
            "sheet": len(r.unmatched_ledger),
            "sheetAmount": money(sum((l.amount for l in r.unmatched_ledger), ZERO)),
            "passthrough": len(r.passthrough),
            "charges": len(r.bank_only),
            "chargesAmount": money(sum((b.debit - b.credit for b in r.bank_only), ZERO)),
            "matched": len(r.matches),
            "dismissed": len(r.ignored_bank) + len(r.ignored_ledger),
            "check": sum(1 for m in r.matches if m.method != "manual" and self._evidence(m).confidence == "weak"),
            "rejected": len(self._ws.state.rejected),
            "personal": len(self._personal_items()),
        }

    def _personal_items(self) -> list[BankTxn]:
        r = self._r
        xs = list(r.personal)
        if r.settings.merchant_is_personal:
            xs += [b for b in r.bank_only if b.kind == "merchant"]
        return sorted(xs, key=lambda b: (b.date, b.id))

    # ------------------------------------------------------------------ filters
    STATUS_GROUPS = {
        "matched": {"matched", "linked"}, "possible": {"suggested"},
        "unmatched": {"unmatched-bank", "unmatched-sheet"}, "aside": {"ignored"},
        "passthrough": {"pass-through"}, "charges": {"bank charge", "transfer charges"},
        "nostatement": {"no statement", "unavailable"}, "personal": {"personal"},
    }

    @staticmethod
    def _norm(f: dict | None) -> dict:
        f = dict(f or {})
        out: dict = {}
        if f.get("dir") in ("in", "out"):
            out["dir"] = f["dir"]
        if f.get("side") in ("bank", "sheet"):
            out["side"] = f["side"]
        for k in ("from", "to"):
            try:
                if f.get(k):
                    out[k] = date.fromisoformat(f[k]).isoformat()
            except ValueError:
                pass
        for k in ("min", "max"):
            try:
                v = str(f.get(k, "")).replace(",", "").replace("₱", "").strip()
                if v:
                    out[k] = Decimal(v)
            except InvalidOperation:
                pass
        for k in ("status", "types", "kinds", "confidence"):
            if f.get(k):
                out[k] = set(f[k])
        for k in ("member", "admin"):
            if f.get(k):
                out[k] = str(f[k]).lower()
        return out

    def _ok(self, d: dict, f: dict) -> bool:
        if not f:
            return True
        if "dir" in f and d["dir"] != f["dir"]:
            return False
        if "side" in f and d["side"] != f["side"]:
            return False
        if "from" in f and (not d["date"] or d["date"] < f["from"]):
            return False
        if "to" in f and (not d["date"] or d["date"] > f["to"]):
            return False
        amt = Decimal(d["amount"])
        if "min" in f and amt < f["min"]:
            return False
        if "max" in f and amt > f["max"]:
            return False
        if "status" in f and not any(d["status"] in self.STATUS_GROUPS.get(g, ()) for g in f["status"]):
            return False
        if "types" in f and not (d["side"] == "sheet" and d["what"] in f["types"]):
            return False
        if "kinds" in f and not (d["side"] == "bank" and d.get("kind") in f["kinds"]):
            return False
        if "member" in f and f["member"] not in {m.lower() for m in d.get("members", [])}:
            return False
        if "admin" in f and (d.get("admin") or "").lower() != f["admin"]:
            return False
        return True

    def _pair_ok(self, m: dict, f: dict) -> bool:
        if not f:
            return True
        if "confidence" in f and m.get("confidence") not in f["confidence"]:
            return False
        g = {k: v for k, v in f.items() if k not in ("confidence", "status", "side")}
        if not g:
            return True
        # date & direction come from the bank side; anything else may hit either side
        bank, rest = m.get("bank", []), m.get("bank", []) + m.get("sheet", [])
        dg = {k: v for k, v in g.items() if k in ("dir", "from", "to")}
        og = {k: v for k, v in g.items() if k not in ("dir", "from", "to")}
        return any(self._ok(x, dg) for x in bank) and (not og or any(self._ok(x, og) for x in rest))

    @_safe
    def facets(self) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        dates = sorted([l.date for l in r.ledger_all if l.date] + [b.date for b in r.bank_all])
        months = sorted({d.strftime("%Y-%m") for d in dates})
        kinds = Counter(b.kind for b in r.bank_all)
        return {
            "members": sorted({l.member for l in r.ledger_all if l.member}, key=str.lower),
            "admins": sorted({l.admin for l in r.ledger_all if l.admin}, key=str.lower),
            "types": sorted({l.type for l in r.ledger_all if l.type}, key=str.lower),
            "kinds": [{"key": k, "label": KIND_TEXT.get(k, k.replace("_", " ").title()), "n": n}
                      for k, n in kinds.most_common()],
            "months": months,
            "statements": [{"label": st.label, "from": iso(st.period_start), "to": iso(st.period_end)}
                           for st in r.statements],
            "first": iso(dates[0]) if dates else "", "last": iso(dates[-1]) if dates else "",
        }

    # ------------------------------------------------------------------ lists
    def _list(self, kind: str) -> list:
        r = self._r
        if kind == "suggestions":
            return [self._match_dict(m, i) for i, m in enumerate(r.suggestions, 1)]
        if kind == "check":
            weak = [m for m in r.matches if m.method != "manual" and self._evidence(m).confidence == "weak"]
            weak.sort(key=lambda m: min(b.date for b in m.bank))
            return [self._match_dict(m, i) for i, m in enumerate(weak, 1)]
        if kind == "bank":
            return [self._bank_dict(b) for b in sorted(r.unmatched_bank, key=lambda b: (b.date, b.id))]
        if kind == "sheet":
            return [self._sheet_dict(l) for l in sorted(r.unmatched_ledger, key=lambda l: (l.date, l.row))]
        if kind == "passthrough":
            return [self._match_dict(m, i) for i, m in enumerate(r.passthrough, 1)]
        if kind == "charges":
            return [self._bank_dict(b) for b in sorted(r.bank_only, key=lambda b: (b.date, b.id))]
        if kind == "matched":
            return [self._match_dict(m) for m in sorted(r.matches, key=lambda m: min(b.date for b in m.bank),
                                                        reverse=True)]
        if kind == "rejected":
            out = []
            for i, x in enumerate(self._ws.state.rejected):
                out.append({"index": i, "at": x.get("at", ""),
                            "bank": [self._bank_dict(self._bmap[j], False) for j in x["bank"] if j in self._bmap],
                            "sheet": [self._sheet_dict(self._lmap[j], False) for j in x["ledger"] if j in self._lmap]})
            return out
        if kind == "personal":
            return [self._bank_dict(b) for b in self._personal_items()]
        if kind == "dismissed":
            return [self._bank_dict(self._bmap[i]) for i in r.ignored_bank if i in self._bmap] + \
                   [self._sheet_dict(self._lmap[i]) for i in r.ignored_ledger if i in self._lmap]
        return []

    def _filtered(self, kind: str, f: dict) -> list:
        xs = self._list(kind)
        if not f:
            return xs
        if kind in ("suggestions", "check", "passthrough", "matched", "rejected"):
            return [m for m in xs if self._pair_ok(m, f)]
        return [x for x in xs if self._ok(x, f)]

    @_safe
    def items(self, kind: str, filters: dict | None = None) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        f = self._norm(filters)
        out = self._filtered(kind, f)
        res = {"items": out, "counts": self._counts(), "filtered": bool(f)}
        if f:
            tabs = ("suggestions", "check", "bank", "sheet", "passthrough") \
                if kind in ("suggestions", "check", "bank", "sheet", "passthrough") \
                else ("matched", "personal", "dismissed", "charges", "rejected")
            res["shown"] = {t: len(self._filtered(t, f)) for t in tabs}
        return res

    @_safe
    def candidates(self, item_id: str, query: str = "") -> dict:
        """Opposite-side entries that could go with this one, best first."""
        self._ensure()
        x = self._bmap.get(item_id) or self._lmap.get(item_id)
        if x is None:
            return {"items": []}
        is_bank = isinstance(x, BankTxn)
        if is_bank:
            pool = [l for l in self._r.ledger_all if l.date and l.direction == x.direction
                    and l.type.lower() != "transfer charges"]
        else:
            pool = [b for b in self._r.bank_all if b.direction == x.direction and b.kind not in BANK_ONLY_KINDS]
        q = query.strip().lower()
        scored = []
        for y in pool:
            if x.date is None:
                continue
            gap = abs((y.date - x.date).days)
            st = self._status_sheet(y) if is_bank else self._status_bank(y)
            free = st in ("unmatched-sheet", "unmatched-bank", "suggested", "pass-through", "no statement", "personal")
            if q:
                hay = f"{y.id} {getattr(y, 'member', '')} {getattr(y, 'type', '')} {getattr(y, 'counterparty', '')} " \
                      f"{getattr(y, 'description', '')} {y.amount} {iso(y.date)}".lower()
                if not all(t in hay for t in q.split()):
                    continue
                score = gap + (0 if free else 200)
            else:
                if gap > 31:
                    continue
                diff = abs(y.amount - x.amount)
                if diff > max(x.amount * Decimal("0.5"), Decimal(10)) and y.amount > x.amount:
                    continue
                score = (0 if free else 200) + float(diff / max(x.amount, Decimal(1))) * 40 + gap
            scored.append((score, y))
        scored.sort(key=lambda z: z[0])
        mk = self._sheet_dict if is_bank else self._bank_dict
        return {"items": [mk(y) for _, y in scored[:40]]}

    # ------------------------------------------------------------------ decisions
    @_safe
    def link(self, bank_ids: list[str], sheet_ids: list[str], note: str = "") -> dict:
        self._ensure()
        if not bank_ids or not sheet_ids:
            return {"error": "Pick at least one bank transaction and one sheet entry."}
        tb = sum((self._bmap[i].amount for i in bank_ids if i in self._bmap), ZERO)
        tl = sum((self._lmap[i].amount for i in sheet_ids if i in self._lmap), ZERO)
        self._ws.link(bank_ids, sheet_ids, note)
        self._run()
        return {"ok": True, "diff": money(tb - tl)}

    @_safe
    def dismiss(self, item_id: str, reason: str) -> dict:
        if not reason.strip():
            return {"error": "Please give a reason so others know why."}
        self._ws.ignore(item_id, reason.strip())
        self._run()
        return {"ok": True}

    @_safe
    def dismiss_pair(self, bank_ids: list[str], reason: str) -> dict:
        for i in bank_ids:
            self._ws.ignore(i, reason)
        self._run()
        return {"ok": True}

    @_safe
    def why(self, item_id: str) -> dict:
        self._ensure()
        x = self._bmap.get(item_id) or self._lmap.get(item_id)
        if x is None:
            return {"checks": []}
        return {"checks": [{"level": c.level, "text": c.text} for c in self._ex.why_not(x)]}

    @_safe
    def reject(self, bank_ids: list[str], sheet_ids: list[str]) -> dict:
        self._ws.reject(bank_ids, sheet_ids)
        self._run()
        return {"ok": True}

    @_safe
    def confirm(self, bank_ids: list[str], sheet_ids: list[str]) -> dict:
        self._ws.link(bank_ids, sheet_ids, "checked and confirmed")
        self._run()
        return {"ok": True}

    @_safe
    def unreject(self, index: int) -> dict:
        self._ws.unreject(int(index))
        self._run()
        return {"ok": True}

    @_safe
    def copy_text(self, text: str) -> dict:
        return {"ok": copy_text(text)}

    @_safe
    def open_statement(self, file: str) -> dict:
        p = (self._ws.folder / "statements" / Path(file).name)
        return {"ok": p.is_file() and open_path(p)}

    @_safe
    def open_workbook(self) -> dict:
        try:
            return {"ok": open_path(self._ws.workbook_path())}
        except FileNotFoundError:
            return {"error": "The workbook isn't in the workspace any more. The entries now live in the coop records."}

    @_safe
    def mark_personal(self, bank_id: str, reason: str = "") -> dict:
        self._ensure()
        b = self._bmap.get(bank_id)
        if b is None:
            return {"error": "Only bank transactions can be marked as the account holder's own money."}
        if b.kind in BANK_ONLY_KINDS:
            return {"error": "Bank charges and shop payments are handled separately."}
        self._ws.mark_personal(bank_id, reason)
        self._run()
        return {"ok": True}

    @_safe
    def set_holder(self, name: str, is_holder: bool) -> dict:
        self._ws.set_holder_name(name, bool(is_holder))
        self._run()
        return {"ok": True}

    @_safe
    def set_merchant_personal(self, on: bool) -> dict:
        self._ws.state.settings["merchant_is_personal"] = bool(on)
        self._ws.save()
        self._run()
        return {"ok": True}

    @_safe
    def crosschecks(self) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        cc = self._ws.checks(r)

        def out(v):
            if isinstance(v, Decimal):
                return money(v)
            if isinstance(v, date):
                return iso(v)
            if isinstance(v, dict):
                return {k: out(x) for k, x in v.items()}
            if isinstance(v, list):
                return [out(x) for x in v]
            return v
        return out(cc)

    @_safe
    def undo(self, item_id: str) -> dict:
        self._ensure()
        if item_id in self._ws.state.personal_bank:
            self._ws.unmark_personal(item_id)
        elif item_id in self._r.personal_reasons:
            return {"error": "This is under the account holder's own name. Change that on the Bank names page, "
                             "or use Find match if it's paluwagan money."}
        elif item_id in self._r.ignored_bank or item_id in self._r.ignored_ledger:
            self._ws.unignore(item_id)
        elif not self._ws.unlink(item_id):
            return {"error": "Only matches you made yourself can be undone."}
        self._run()
        return {"ok": True}

    @_safe
    def set_note(self, item_id: str, note: str) -> dict:
        self._ws.set_note(item_id, note)
        return {"ok": True}

    # ------------------------------------------------------------------ members & names
    @_safe
    def members(self) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        out = []
        for x in member_summary(r):
            out.append({"member": x["member"], "rows": x["rows"], "in": money(x["in"]), "out": money(x["out"]),
                        "found": x["matched"], "open": x["unmatched"], "openAmount": money(x["unmatched_amt"]),
                        "bankNames": x["bank_names"]})
        out.sort(key=lambda m: m["member"].lower())
        return {"members": out}

    @_safe
    def member_rows(self, member: str) -> dict:
        self._ensure()
        rows = [l for l in self._r.ledger_all if (l.member or "(blank)") == member]
        rows.sort(key=lambda l: (l.date or date.min, l.row))
        return {"items": [self._sheet_dict(l) for l in rows]}

    @_safe
    def names(self) -> dict:
        r = self._ensure()
        if r is None:
            return {"notReady": True}
        agg: dict[str, list] = defaultdict(lambda: [Counter(), ZERO, None])
        for b in r.bank_all:
            if b.counterparty:
                a = agg[b.counterparty.upper()]
                a[0][b.direction] += 1
                a[1] += b.amount
                a[2] = max(a[2] or b.date, b.date)
        user, learned = self._ws.state.aliases, r.learned_aliases
        out = []
        for name in sorted(agg):
            c, tot, last = agg[name]
            src = "you" if name in user else "learned" if name in learned else ""
            out.append({"name": name, "in": c["in"], "out": c["out"], "total": money(tot), "last": iso(last),
                        "member": user.get(name) or learned.get(name, ""), "source": src,
                        "holder": name in r.holder_names})
        members = sorted({l.member for l in r.ledger_all if l.member}, key=str.lower)
        return {"names": out, "members": members}

    @_safe
    def set_alias(self, name: str, member: str) -> dict:
        self._ws.set_alias(name, member)
        self._run()
        return {"ok": True}

    # ------------------------------------------------------------------ coop records
    @staticmethod
    def _out(v):
        """Decimals -> exact strings, dates -> ISO, recursively."""
        if isinstance(v, Decimal):
            return money(v)
        if isinstance(v, date):
            return iso(v)
        if isinstance(v, dict):
            return {str(k): Api._out(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [Api._out(x) for x in v]
        return v

    def _coop_info(self) -> dict:
        if not self._ws.has_db():
            return {"db": False}
        db = self._ws.db()
        try:
            return {"db": True, "from": db.meta("imported_from", ""), "at": db.meta("imported_at", ""),
                    "year": db.meta("coop_year", ""), "report": db.meta_json("import_report", [])}
        finally:
            db.close()

    def _bank_word(self, txn_id: str | None) -> str:
        """Where a ledger entry stands in the bank, in one word ('' when there are no statements yet)."""
        if not txn_id or self._r is None or txn_id not in self._lmap:
            return ""
        st = self._status_sheet(self._lmap[txn_id])
        return {"matched": "in bank", "linked": "in bank", "unmatched-sheet": "not in bank", "suggested": "possible match",
                "ignored": "set aside", "no statement": "no statement", "unavailable": "no statement",
                "transfer charges": ""}.get(st, "")

    def _ready_quiet(self):
        """Run the matching if the files are there; coop pages work without statements too."""
        try:
            return self._ensure()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return None

    @_safe
    def import_preview(self) -> dict:
        try:
            plan = self._ws.import_preview()
        except FileNotFoundError:
            return {"error": "Add the Paluwagan workbook on the Files page first."}
        return {"workbook": plan.workbook, "year": plan.year, "counts": plan.counts(),
                "report": [c.__dict__ for c in plan.report], "replaces": self._ws.has_db(),
                "changes": self._ws.app_changes()}

    @_safe
    def import_run(self, discard_changes: bool = False) -> dict:
        if (no := self._admin_gate("import the workbook again")):
            return no
        try:
            _, moved = self._ws.import_workbook(user=self._user or "Tugma", discard_changes=bool(discard_changes))
        except PermissionError as e:
            return {"error": str(e), "locked": True}
        self._r = None
        return {"ok": True, "backup": f"backups/{moved.name}" if moved else ""}

    # ---- sharing: one password-protected backup file, merged on import (sync.py)
    def _save_dialog(self, name: str, types: tuple[str, ...]):
        if not self._window:
            return self._ws.folder / name
        import webview
        res = self._window.create_file_dialog(webview.FileDialog.SAVE, directory=str(Path.home() / "Documents"),
                                              save_filename=name, file_types=types)
        if not res:
            return None
        return Path(res if isinstance(res, str) else res[0])

    def backup_export(self, password: str) -> dict:
        """Save everything into one .tugma file, encrypted with the password."""
        if (no := self._admin_gate("export a backup")):
            return no
        if len(password or "") < sync.MIN_PASSWORD:
            return {"error": f"Use a password of at least {sync.MIN_PASSWORD} characters."}
        path = self._save_dialog(f"Tugma backup {datetime.now():%Y-%m-%d %H%M}{sync.EXT}",
                                 (f"Tugma backup (*{sync.EXT})",))
        if path is None:
            return {"cancelled": True}
        if path.suffix.lower() != sync.EXT:
            path = path.with_name(path.name + sync.EXT)
        try:
            ws_folder = self._ws.folder.resolve()
            if ws_folder == path.parent.resolve() or ws_folder in path.parent.resolve().parents:
                return {"error": "Save the backup outside the workspace folder (e.g. Documents), so it isn't "
                                 "mixed in with the records it holds."}
        except OSError:
            pass
        with self._lock:
            try:
                out = sync.export(self._ws, path, password, self._user or "", _app_version())
            except sync.SyncError as e:
                return {"error": str(e)}
        return {"ok": True, "path": out["path"], "name": path.name, "size": out["size"],
                "statements": out["statements"], "records": out["records"], "fingerprint": out.get("fingerprint", "")}

    def backup_pick(self) -> dict:
        if (no := self._admin_gate("import a backup")):
            return no
        if not self._window:
            return {"cancelled": True}
        import webview
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                              file_types=(f"Tugma backup (*{sync.EXT})", "All files (*.*)"))
        if not res:
            return {"cancelled": True}
        p = res if isinstance(res, str) else res[0]
        return {"path": str(p), "name": Path(p).name}

    @_safe
    def backup_preview(self, path: str, password: str) -> dict:
        """Open the file and work out what importing it would change. Nothing is changed yet."""
        if (no := self._admin_gate("import a backup")):
            return no
        self._backup_close()
        try:
            inc = sync.open_backup(path, password)
        except sync.SyncError as e:
            return {"error": str(e)}
        try:
            plan = sync.plan(self._ws, inc)
        except sync.SyncError as e:
            inc.close()
            return {"error": str(e)}
        self._sync = (inc, plan)
        m = plan.manifest
        new = [c for c in plan.take if c.kind == "new"]
        return self._out({
            "kind": plan.kind, "name": inc.name, "nothing": plan.nothing_to_do(),
            "from": {"by": m.get("by", ""), "made": m.get("made", ""), "copy": m.get("replica", ""), "app": m.get("app", ""),
                     "intact": m.get("intact", True), "fingerprint": m.get("fingerprint", "")},
            "new": len(new), "updated": len(plan.take) - len(new), "kept": plan.kept,
            "newByType": _count_by(new), "updatedByType": _count_by([c for c in plan.take if c.kind != "new"]),
            "conflicts": [sync.describe(c) for c in plan.conflicts], "log": len(plan.audit_new),
            "decisions": plan.state_added, "notes": plan.state_notes,
            "statements": [f.name for f in plan.files_new], "statementsKept": plan.files_kept,
            "workbook": plan.workbook_new.name if plan.workbook_new else "",
            "user": self._user,
        })

    @_safe
    def backup_apply(self, choices: dict) -> dict:
        if (no := self._admin_gate("import a backup")):
            return no
        if not getattr(self, "_sync", None):
            return {"error": "Open the backup again."}
        if not self._user:
            return {"error": "Choose who you are first.", "needUser": True}
        inc, plan = self._sync
        try:
            res = sync.apply(self._ws, inc, plan, choices or {}, self._user)
        except sync.SyncError as e:
            return {"error": str(e)}
        self._backup_close()
        self._r = None
        return {"ok": True, **res}

    @_safe
    def backup_cancel(self) -> dict:
        self._backup_close()
        return {"ok": True}

    def _backup_close(self) -> None:
        cur = getattr(self, "_sync", None)
        if cur:
            cur[0].close()
        self._sync = None

    @_safe
    def coop(self) -> dict:
        info = self._coop_info()
        if not info["db"]:
            try:
                book = self._ws.workbook_path().name
            except FileNotFoundError:
                book = ""
            return {"noDb": True, "workbook": book}
        db = self._ws.db()
        try:
            cs = coop_summary(db)
            views = loan_views(db)
        finally:
            db.close()
        overdue = sorted((v for v in views if v.status == "overdue"), key=lambda v: -v.behind)
        soon = sorted((v for v in views if v.status == "active" and v.next_due and
                       (v.next_due - date.today()).days <= 14), key=lambda v: v.next_due)
        bank = None
        if self._ready_quiet() is not None:
            sm = self.summary()
            if "error" not in sm:
                c = sm["counts"]
                bank = {"gap": sm["gap"], "start": sm["start"], "end": sm["end"], "verified": sm["verified"],
                        "left": c["suggestions"] + c["check"] + c["bank"] + c["sheet"], "fund": sm.get("fund")}
        db = self._ws.db()
        try:
            chk = audit.verify(db.con)
            waiting = db.con.execute("SELECT COUNT(*) FROM loan_requests WHERE status = 'waiting'").fetchone()[0]
        finally:
            db.close()
        return self._out({**cs, "import": info, "bank": bank, "user": self._user, "requestsWaiting": waiting,
                          "audit": {"ok": chk["ok"], "entries": chk["entries"], "fingerprint": chk["fingerprint"]},
                          "overdue": [self._loan_row(v) for v in overdue],
                          "dueSoon": [self._loan_row(v) for v in soon]})

    def _loan_row(self, v, detail: bool = False) -> dict:
        ln = v.loan
        d = {"id": ln.id, "borrower": ln.borrower, "memberId": ln.member_id, "membership": ln.membership,
             "released": ln.released, "principal": ln.principal, "term": ln.term, "rate": ln.rate * 100,
             "charge": ln.charge, "interest": v.interest, "total": v.total, "paid": v.paid, "balance": v.balance,
             "instalment": v.instalment, "dueDate": v.due_date, "nextDue": v.next_due, "behind": v.behind,
             "monthsBehind": v.months_behind, "status": v.status, "notes": v.notes, "row": ln.source_row,
             "payments": len(v.payments), "releaseTxn": ln.release_txn, "releaseBank": self._bank_word(ln.release_txn)}
        if detail:
            d["paymentList"] = [{"seq": p.seq, "amount": p.amount, "date": p.date, "txn": p.transaction_id,
                                 "bank": self._bank_word(p.transaction_id)} for p in v.payments]
        return d

    @_safe
    def loans(self) -> dict:
        if not self._ws.has_db():
            return {"noDb": True}
        self._ready_quiet()
        db = self._ws.db()
        try:
            views = loan_views(db)
            loose = [t for t in db.transactions()
                     if t["type"].lower() in ("loans", "loan", "release") and Decimal(t["amount_out"]) and not t["loan_id"]]
        finally:
            db.close()
        rows = [self._loan_row(v) for v in views]
        return self._out({
            "loans": rows,
            "unlinked": [{"id": t["id"], "date": t["date"], "member": t["member"], "amount": Decimal(t["amount_out"]),
                          "row": t["source_row"], "bank": self._bank_word(t["id"])} for t in loose],
            "statementsReady": self._r is not None,
        })

    @_safe
    def loan(self, loan_id: int) -> dict:
        self._ready_quiet()
        db = self._ws.db()
        try:
            v = next((x for x in loan_views(db) if x.loan.id == int(loan_id)), None)
            if v is None:
                return {"error": "That loan doesn't exist."}
            pays = [str(r[0]) for r in db.con.execute("SELECT id FROM loan_payments WHERE loan_id = ?", (v.loan.id,))]
            hist = self._history(db, [("loans", str(v.loan.id))] + [("loan_payments", i) for i in pays])
        finally:
            db.close()
        return self._out(self._loan_row(v, detail=True) | {"history": hist, "user": self._user})

    def _bank_names_for(self, name: str) -> list[str]:
        if self._r is None:
            al = self._ws.state.aliases
        else:
            al = {**self._r.learned_aliases, **self._ws.state.aliases}
        return sorted(k for k, v in al.items() if v and same_person(v, name) >= 2)

    @_safe
    def coop_members(self) -> dict:
        if not self._ws.has_db():
            return {"noDb": True}
        r = self._ready_quiet()
        db = self._ws.db()
        try:
            cs = coop_summary(db)
            views = loan_views(db)
            members = db.members()
            txns = db.transactions()
            year = cs["year"]
            sav = db.savings()
        finally:
            db.close()
        rows = {x["id"]: x for x in cs["rows"]}
        by_m = defaultdict(list)
        for t in txns:
            if t["member_id"]:
                by_m[t["member_id"]].append(t)
        out = []
        for m in members:
            ls = [v for v in views if v.loan.member_id == m.id]
            ts = by_m.get(m.id, [])
            found = open_ = 0
            if r is not None:
                for t in ts:
                    w = self._bank_word(t["id"])
                    found += w == "in bank"
                    open_ += w == "not in bank"
            logged = sum((Decimal(t["amount_in"]) for t in ts if t["type"].lower() == "savings"), ZERO)
            saved = sum((v for (y, _), v in sav.get(m.id, {}).items() if y == year), ZERO)
            row = rows.get(m.id, {})
            out.append({"id": m.id, "name": m.name, "kind": m.kind, "shares": m.shares, "officer": m.officer,
                        "savings": saved, "logged": logged, "loans": len(ls),
                        "owed": sum((max(v.balance, ZERO) for v in ls), ZERO),
                        "overdue": sum(1 for v in ls if v.status == "overdue"),
                        "final": row.get("final"), "entries": len(ts), "found": found, "open": open_,
                        "bankNames": self._bank_names_for(m.name), "note": m.note})
        unassigned = sorted({t["member"] for t in txns if t["member"] and not t["member_id"]}, key=str.lower)
        return self._out({"members": out, "unassigned": unassigned, "year": year, "statementsReady": r is not None})

    @_safe
    def coop_member(self, member_id: int) -> dict:
        self._ready_quiet()
        db = self._ws.db()
        try:
            st = member_statement(db, int(member_id))
            credits = [str(r[0]) for r in db.con.execute("SELECT id FROM savings_credits WHERE member_id = ? AND source != 'import'",
                                                          (int(member_id),))]
            hist = self._history(db, [("members", str(int(member_id)))] + [("savings_credits", c) for c in credits])
        finally:
            db.close()
        m = st["member"]
        entries = []
        for t in st["transactions"]:
            if self._r is not None and t["id"] in self._lmap:
                entries.append(self._sheet_dict(self._lmap[t["id"]]))
            else:
                amt_in, amt_out = Decimal(t["amount_in"]), Decimal(t["amount_out"])
                entries.append({"id": t["id"], "side": "sheet", "row": t["source_row"], "date": t["date"],
                                "dateRaw": t["date_raw"], "dir": "in" if amt_in else "out",
                                "amount": money(amt_in or amt_out), "name": t["member"], "what": t["type"],
                                "admin": t["admin"], "sheetNote": t["note"], "status": "", "statusText": ""})
        entries.sort(key=lambda x: (x["date"] or "", x["id"]))
        return self._out({
            "id": m.id, "name": m.name, "kind": m.kind, "shares": m.shares, "officer": m.officer, "note": m.note,
            "year": st["year"], "months": {str(k): v for k, v in sorted(st["months"].items())},
            "saved": st["saved"], "logged": st["logged_savings"], "summary": st["summary"],
            "loans": [self._loan_row(v) for v in st["loans"]], "entries": entries,
            "bankNames": self._bank_names_for(m.name), "statementsReady": self._r is not None, "history": hist,
        })

    # ------------------------------------------------------------------ who is using the app
    def _people(self, db) -> list[dict]:
        return [{"id": u["id"], "name": u["name"], "role": u["role"], "roleLabel": ROLES.get(u["role"], u["role"]),
                 "pin": bool(u["pin"])} for u in db.users()]

    def _admin_gate(self, what: str) -> dict | None:
        """None if the person using the app may do this; else the error to show (System Administrator only)."""
        if not self._ws.has_db():
            return None
        db = self._ws.db()
        try:
            if may_admin(db.con, self._user):
                return None
            if not self._user:
                return {"error": "Choose who you are first.", "needUser": True}
            return {"error": ADMIN_ONLY.format(what), "needAdmin": True}
        finally:
            db.close()

    @_safe
    def who(self) -> dict:
        if not self._ws.has_db():
            return {"db": False, "user": ""}
        db = self._ws.db()
        try:
            return {"db": True, "user": self._user, "users": self._people(db), "last": db.meta("last_user", ""),
                    "hasAdmin": has_sysadmin(db.con), "admin": may_admin(db.con, self._user), "roles": ROLES}
        finally:
            db.close()

    @_safe
    def sign_in(self, user_id: int, pin: str = "") -> dict:
        db = self._ws.db()
        try:
            u = next((x for x in db.users() if x["id"] == int(user_id)), None)
            if u is None:
                return {"error": "That person isn't on the list."}
            if not pin_ok(u["pin"], pin):
                return {"error": "That password is wrong." if u["role"] == "sysadmin" else "That PIN is wrong."}
            self._user = u["name"]
            db.set_meta("last_user", u["name"])
            db.con.commit()
            return {"ok": True, "user": self._user}
        finally:
            db.close()

    @_safe
    def sign_out(self) -> dict:
        self._user = ""
        return {"ok": True}

    @_safe
    def add_user(self, name: str, role: str = "officer", pin: str = "") -> dict:
        """Add someone to the list. Someone not signed in adds themselves (logged under their own name) and is
        signed in as them; a signed-in person adds someone else."""
        db = self._ws.db()
        try:
            me = not self._user
            nid = Records(db, self._user or name).add_user(name, role, pin)
            if me:
                self._user = " ".join(name.split())
                db.set_meta("last_user", self._user)
                db.con.commit()
            return {"ok": True, "id": nid}
        except RecordError as e:
            return {"error": str(e)}
        finally:
            db.close()

    @_safe
    def change_pin(self, old: str, new: str) -> dict:
        return self._change(lambda rec, db: rec.set_pin(
            next(u["id"] for u in db.users() if u["name"] == self._user), old, new))

    @_safe
    def clear_pin(self, user_id: int, reason: str) -> dict:
        return self._change(lambda rec, db: rec.clear_pin(int(user_id), reason))

    @_safe
    def user_role(self, user_id: int, role: str, reason: str, password: str = "") -> dict:
        return self._change(lambda rec, db: rec.set_role(int(user_id), role, reason, password))

    # ------------------------------------------------------------------ changes (all logged)
    def _change(self, fn) -> dict:
        if not self._ws.has_db():
            return {"error": "Import the workbook first (Files page)."}
        if not self._user:
            return {"error": "Choose who you are first.", "needUser": True}
        db = self._ws.db()
        try:
            out = fn(Records(db, self._user), db)
        except RecordError as e:
            return {"error": str(e)}
        finally:
            db.close()
        self._r = None          # the ledger changed: match again on the next page
        return self._out({"ok": True, "result": out})

    @_safe
    def form_data(self) -> dict:
        """What the entry forms need: people, open loans, entry types."""
        if not self._ws.has_db():
            return {"noDb": True}
        db = self._ws.db()
        try:
            views = loan_views(db)
            members = db.members()
            admins = sorted({t["admin"] for t in db.transactions() if t["admin"]}, key=str.lower)
            year = db.meta("coop_year", str(date.today().year))
        finally:
            db.close()
        return self._out({
            "user": self._user, "year": year, "types": ENTRY_TYPES, "admins": admins,
            "members": [{"id": m.id, "name": m.name, "kind": m.kind, "shares": m.shares, "officer": m.officer}
                        for m in members],
            "loans": [{"id": v.loan.id, "borrower": v.loan.borrower, "memberId": v.loan.member_id,
                       "released": v.loan.released, "balance": v.balance, "instalment": v.instalment,
                       "status": v.status} for v in views if v.status != "paid"],
        })

    @_safe
    def add_entry(self, d: dict) -> dict:
        return self._change(lambda rec, db: rec.add_entry(
            d.get("type", ""), d.get("date"), d.get("amount"), d.get("memberId") or None, d.get("admin", ""),
            d.get("note", ""), d.get("loanId") or None, d.get("month"), d.get("year")))

    @_safe
    def edit_entry(self, tid: str, changes: dict, reason: str) -> dict:
        return self._change(lambda rec, db: rec.edit_entry(tid, changes, reason))

    @_safe
    def void_entry(self, tid: str, reason: str) -> dict:
        return self._change(lambda rec, db: rec.void_entry(tid, reason))

    @_safe
    def add_loan(self, d: dict) -> dict:
        return self._change(lambda rec, db: rec.add_loan(
            d.get("released"), d.get("principal"), d.get("term"), d.get("memberId") or None,
            d.get("newBorrower", ""), d.get("kind", "non-member"), d.get("charge") or "0",
            d.get("rate") or db.meta("interest_rate", "0.05"), bool(d.get("releaseEntry", True)),
            d.get("admin", ""), d.get("note", "")))

    @_safe
    def edit_loan(self, loan_id: int, changes: dict, reason: str) -> dict:
        return self._change(lambda rec, db: rec.edit_loan(loan_id, changes, reason))

    @_safe
    def void_loan(self, loan_id: int, reason: str) -> dict:
        return self._change(lambda rec, db: rec.void_loan(loan_id, reason))

    @_safe
    def add_member(self, d: dict) -> dict:
        return self._change(lambda rec, db: rec.add_member(
            d.get("name", ""), d.get("kind", "member"), d.get("shares") or "0", bool(d.get("officer")), d.get("note", "")))

    @_safe
    def edit_member(self, member_id: int, changes: dict, reason: str) -> dict:
        return self._change(lambda rec, db: rec.edit_member(member_id, changes, reason))

    @_safe
    def adjust_savings(self, member_id: int, year: int, month: int, amount: str, reason: str) -> dict:
        return self._change(lambda rec, db: rec.adjust_savings(member_id, year, month, amount, reason))

    # ------------------------------------------------------------------ release queues
    def _holds(self, db) -> dict:
        r = self._ready_quiet()
        return rel.holds_by_member(db, bank_word=self._bank_word if r is not None else None)

    def _qitem(self, x) -> dict:
        d = {"id": x.id, "memberId": x.member_id, "name": x.name, "kind": x.kind, "status": x.status,
             "place": x.place, "nextUp": x.next_up,
             "holds": [{"kind": h.kind, "label": rel.HOLD_KINDS[h.kind], "text": h.text, "holdId": h.hold_id} for h in x.holds]}
        return d | {k: x.row.get(k) for k in ("amount", "term", "requested", "note", "loan_id", "closed_reason",
                                               "released", "transaction_id", "final", "breakdown", "year") if k in x.row}

    @_safe
    def release_page(self) -> dict:
        if not self._ws.has_db():
            return {"noDb": True}
        db = self._ws.db()
        try:
            holds = self._holds(db)
            st = rel.settings(db)
            year = int(db.meta("coop_year", date.today().year))
            loans_q = rel.loan_queue(db, holds)
            pay_q = rel.payout_queue(db, year, holds)
            cs = coop_summary(db)
            names = {m.id: m for m in db.members()}
            rot = [r[0] for r in db.con.execute("SELECT member_id FROM rotation ORDER BY position")]
            manual = [dict(r) for r in db.con.execute("SELECT * FROM holds WHERE lifted = '' ORDER BY since")]
        finally:
            db.close()
        held = [{"memberId": mid, "name": names[mid].name if mid in names else "?", "kind": names[mid].kind if mid in names else "",
                 "holds": [{"kind": h.kind, "label": rel.HOLD_KINDS[h.kind], "text": h.text, "holdId": h.hold_id} for h in hs]}
                for mid, hs in sorted(holds.items(), key=lambda kv: names[kv[0]].name.lower() if kv[0] in names else "")]
        waiting = [x for x in loans_q if x.status == "waiting"]
        return self._out({
            "user": self._user, "year": year, "settings": st, "modes": rel.ORDER_MODES, "holdKinds": rel.HOLD_KINDS,
            "cash": cs["actual_coh"], "waitingTotal": sum((Decimal(x.row["amount"]) for x in waiting), ZERO),
            "loans": [self._qitem(x) for x in loans_q], "payouts": [self._qitem(x) for x in pay_q],
            "payoutStarted": bool(pay_q), "held": held, "manualHolds": len(manual),
            "rotation": [{"id": i, "name": names[i].name, "kind": names[i].kind} for i in rot if i in names],
            "members": [{"id": m.id, "name": m.name, "kind": m.kind} for m in names.values()],
            "statementsReady": self._r is not None,
        })

    def _held_texts(self, db, member_id) -> list[str]:
        return [h.text for h in self._holds(db).get(int(member_id), [])]

    @_safe
    def request_add(self, d: dict) -> dict:
        return self._change(lambda rec, db: rec.add_request(
            d.get("amount"), d.get("term"), d.get("requested"), d.get("memberId") or None, d.get("newBorrower", ""),
            d.get("kind", "non-member"), d.get("note", "")))

    @_safe
    def request_edit(self, req_id: int, changes: dict, reason: str) -> dict:
        return self._change(lambda rec, db: rec.edit_request(req_id, changes, reason))

    @_safe
    def request_cancel(self, req_id: int, reason: str) -> dict:
        return self._change(lambda rec, db: rec.cancel_request(req_id, reason))

    @_safe
    def request_release(self, req_id: int, d: dict) -> dict:
        def go(rec, db):
            r = db.con.execute("SELECT member_id FROM loan_requests WHERE id = ?", (int(req_id),)).fetchone()
            if r is None:
                raise RecordError("That request doesn't exist.")
            return rec.release_request(req_id, d.get("released"), d.get("charge") or "0",
                                       d.get("rate") or db.meta("interest_rate", "0.05"), d.get("admin", ""),
                                       d.get("note", ""), self._held_texts(db, r[0]), d.get("override", ""))
        return self._change(go)

    @_safe
    def queue_move(self, kind: str, item_id: int, direction: int) -> dict:
        return self._change(lambda rec, db: rec.move(kind, item_id, int(direction)))

    @_safe
    def payouts_start(self, year: int) -> dict:
        return self._change(lambda rec, db: rec.start_payouts(int(year)))

    @_safe
    def payout_release(self, payout_id: int, d: dict) -> dict:
        def go(rec, db):
            r = db.con.execute("SELECT member_id FROM payouts WHERE id = ?", (int(payout_id),)).fetchone()
            if r is None:
                raise RecordError("That payout doesn't exist.")
            return rec.release_payout(payout_id, d.get("date"), d.get("amount"), d.get("admin", ""), d.get("note", ""),
                                      self._held_texts(db, r[0]), d.get("override", ""))
        return self._change(go)

    @_safe
    def hold_add(self, member_id: int, reason: str) -> dict:
        return self._change(lambda rec, db: rec.add_hold(member_id, reason))

    @_safe
    def hold_lift(self, hold_id: int, reason: str) -> dict:
        return self._change(lambda rec, db: rec.lift_hold(hold_id, reason))

    @_safe
    def release_setting(self, key: str, value: str, reason: str = "") -> dict:
        return self._change(lambda rec, db: rec.set_setting(key, value, reason))

    @_safe
    def rotation_set(self, member_ids: list, reason: str = "") -> dict:
        return self._change(lambda rec, db: rec.set_rotation(member_ids, reason))

    # ------------------------------------------------------------------ entries & audit log
    def _entry_row(self, t, loans: dict) -> dict:
        amt_in, amt_out = Decimal(t["amount_in"]), Decimal(t["amount_out"])
        return {"id": t["id"], "date": t["date"], "dateRaw": t["date_raw"], "type": t["type"], "member": t["member"],
                "memberId": t["member_id"], "admin": t["admin"], "dir": "in" if amt_in else "out",
                "amount": amt_in or amt_out, "note": t["note"], "loanId": t["loan_id"] or loans.get(t["id"]),
                "row": t["source_row"], "source": t["source"], "voided": t["voided"],
                "bank": "" if t["voided"] else self._bank_word(t["id"])}

    @_safe
    def entries(self, filters: dict | None = None) -> dict:
        """Every entry (voided ones too, marked), newest first, with simple filters."""
        if not self._ws.has_db():
            return {"noDb": True}
        f = filters or {}
        self._ready_quiet()
        db = self._ws.db()
        try:
            rows = db.con.execute("SELECT * FROM transactions ORDER BY COALESCE(date, '') DESC, id DESC").fetchall()
            pay = {r[0]: r[1] for r in db.con.execute("SELECT transaction_id, loan_id FROM loan_payments WHERE transaction_id IS NOT NULL")}
            edited = {r[0] for r in db.con.execute("SELECT DISTINCT entity_id FROM audit WHERE entity = 'transactions' AND action != 'add'")}
        finally:
            db.close()
        q = (f.get("q") or "").strip().lower()
        out, types = [], set()
        for t in rows:
            types.add(t["type"])
            x = self._entry_row(t, pay)
            if f.get("type") and x["type"] != f["type"]:
                continue
            if f.get("from") and (x["date"] or "") < f["from"]:
                continue
            if f.get("to") and (x["date"] or "9") > f["to"]:
                continue
            show = f.get("show", "active")
            if show == "active" and x["voided"] or show == "voided" and not x["voided"] or \
                    show == "app" and x["source"] != "app" or show == "edited" and x["id"] not in edited:
                continue
            if q and q not in " ".join(str(v) for v in (x["id"], x["member"], x["type"], x["admin"], x["note"],
                                                         x["amount"], x["date"], x["row"] or "")).lower():
                continue
            x["edited"] = x["id"] in edited
            out.append(x)
        total = len(out)
        return self._out({"entries": out[:500], "total": total, "types": sorted(types, key=str.lower),
                          "user": self._user, "statementsReady": self._r is not None})

    @_safe
    def entry(self, tid: str) -> dict:
        self._ready_quiet()
        db = self._ws.db()
        try:
            t = db.con.execute("SELECT * FROM transactions WHERE id = ?", (tid,)).fetchone()
            if t is None:
                return {"error": "That entry doesn't exist."}
            pay = {r[0]: r[1] for r in db.con.execute("SELECT transaction_id, loan_id FROM loan_payments WHERE transaction_id = ?", (tid,))}
            credit = db.con.execute("SELECT year, month FROM savings_credits WHERE transaction_id = ? AND voided = ''", (tid,)).fetchone()
            hist = self._history(db, [("transactions", tid)] + [
                ("savings_credits", str(r[0])) for r in db.con.execute("SELECT id FROM savings_credits WHERE transaction_id = ?", (tid,))] + [
                ("loan_payments", str(r[0])) for r in db.con.execute("SELECT id FROM loan_payments WHERE transaction_id = ?", (tid,))])
        finally:
            db.close()
        x = self._entry_row(t, pay)
        x["month"], x["year"] = (credit[1], credit[0]) if credit else (None, None)
        x["history"] = hist
        if self._r is not None and tid in self._lmap:
            x["match"] = self._sheet_dict(self._lmap[tid])
        return self._out(x)

    _LABELS = {"amount_in": "amount in", "amount_out": "amount out", "member_id": "member", "date_raw": "",
              "release_txn": "release entry", "transaction_id": "entry", "loan_id": "loan", "pin": "PIN",
              "source": "", "source_row": "", "seq": "payment no."}
    _WHAT = {"transactions": "entry", "loans": "loan", "loan_payments": "loan payment", "savings_credits": "savings credit",
            "members": "member", "users": "person", "records": "all records", "loan_requests": "loan request",
            "payouts": "payout", "holds": "hold", "rotation": "rotation", "settings": "setting"}

    def _diff(self, e) -> list[dict]:
        before = json.loads(e["before"]) if e["before"] else None
        after = json.loads(e["after"]) if e["after"] else None
        if e["entity"] == "records":
            a = after or {}
            if "from" in a:          # a backup was merged in (sync.py)
                out = [{"field": "backup", "from": "", "to": a["from"]}]
                if a.get("by") or a.get("made"):
                    out.append({"field": "made by", "from": "", "to": " ".join(x for x in (a.get("by", ""),
                                                                                     a.get("made", "")[:16].replace("T", " ")) if x)})
                if a.get("install"):
                    out.append({"field": "result", "from": "", "to": "this computer set up from it"})
                else:
                    out.append({"field": "result", "from": "", "to": f"{a.get('added', 0)} new, {a.get('updated', 0)} changed, "
                                f"{a.get('conflicts', 0)} chosen, {a.get('log', 0)} log entries added"})
                return out
            return [{"field": "rows fingerprinted", "to": str(a.get("count", ""))}]
        out = []
        keys = (after or before or {}).keys()
        for k in keys:
            if k in ("id",) or self._LABELS.get(k, k) == "" or (k == "member_id" and "member" in keys):
                continue
            a = (before or {}).get(k)
            b = (after or {}).get(k)
            if before is not None and a == b:
                continue
            if after is not None and before is None and b in (None, "", 0, "0.00"):
                continue
            if k == "pin":
                a, b = ("set" if a else "none"), ("set" if b else "none")
            elif k == "member_id":
                a, b = self._names.get(a, a), self._names.get(b, b)
            out.append({"field": self._LABELS.get(k, k).replace("_", " "), "from": "" if a is None else str(a),
                        "to": "" if b is None else str(b)})
        return out

    def _history(self, db, keys: list[tuple[str, str]], limit: int = 200) -> list[dict]:
        if not keys:
            return []
        self._names = {r[0]: r[1] for r in db.con.execute("SELECT id, name FROM members")}
        cond = " OR ".join("(entity = ? AND entity_id = ?)" for _ in keys)
        rows = db.con.execute(f"SELECT * FROM audit WHERE {cond} ORDER BY id DESC LIMIT ?",  # noqa: S608
                              [v for k in keys for v in k] + [limit]).fetchall()
        return [self._audit_row(e) for e in rows]

    def _audit_row(self, e) -> dict:
        return {"id": e["id"], "at": e["at"], "user": e["user"], "action": e["action"], "entity": e["entity"],
                "what": self._WHAT.get(e["entity"], e["entity"]), "entityId": e["entity_id"], "reason": e["reason"],
                "changes": self._diff(e), "hash": e["hash"][:12]}

    @_safe
    def audit_log(self, filters: dict | None = None) -> dict:
        if not self._ws.has_db():
            return {"noDb": True}
        f = filters or {}
        db = self._ws.db()
        try:
            check = audit.verify(db.con)
            where, args = [], []
            for k, col in (("user", "user"), ("action", "action"), ("entity", "entity")):
                if f.get(k):
                    where.append(f"{col} = ?")
                    args.append(f[k])
            if f.get("q"):
                where.append("(entity_id LIKE ? OR reason LIKE ? OR before LIKE ? OR after LIKE ?)")
                args += [f"%{f['q']}%"] * 4
            if f.get("from"):
                where.append("at >= ?")
                args.append(f["from"])
            if f.get("to"):
                where.append("at < ?")
                args.append(f["to"] + "T99")
            sql = "SELECT * FROM audit" + (" WHERE " + " AND ".join(where) if where else "")
            self._names = {r[0]: r[1] for r in db.con.execute("SELECT id, name FROM members")}
            total = db.con.execute(sql.replace("SELECT *", "SELECT COUNT(*)"), args).fetchone()[0]
            off = max(int(f.get("offset") or 0), 0)
            rows = db.con.execute(sql + " ORDER BY id DESC LIMIT 200 OFFSET ?", [*args, off]).fetchall()
            users = [r[0] for r in db.con.execute("SELECT DISTINCT user FROM audit ORDER BY user")]
            actions = [r[0] for r in db.con.execute("SELECT DISTINCT action FROM audit ORDER BY action")]
        finally:
            db.close()
        return {"entries": [self._audit_row(e) for e in rows], "total": total, "offset": off,
                "users": users, "actions": actions, "check": check | {"changed": check["changed"][:50],
                                                                       "unknown": check["unknown"][:50],
                                                                       "missing": check["missing"][:50]}}

    # ------------------------------------------------------------------ search
    @_safe
    def search(self, q: str, filters: dict | None = None) -> dict:
        res = self._search_all(q, filters)
        if "items" in res:
            res["items"] = res["items"][:500]
        return res

    @_safe
    def _search_all(self, q: str, filters: dict | None = None) -> dict:
        r = self._ensure()
        f = self._norm(filters)
        q = q or ""
        if r is None or (not q.strip() and not f):
            return {"items": [], "total": 0, "in": "0.00", "out": "0.00"}
        words, nums, ranges, gts, lts, dates = [], [], [], [], [], []
        side = direction = None
        statuses: set[str] = set()
        status_words = {"matched": {"matched", "linked"}, "unmatched": {"unmatched-bank", "unmatched-sheet"},
                        "missing": {"unmatched-bank", "unmatched-sheet"}, "suggested": {"suggested"},
                        "linked": {"linked"}, "ignored": {"ignored"}, "dismissed": {"ignored"},
                        "charge": {"bank charge"}, "charges": {"bank charge"}, "pass-through": {"pass-through"},
                        "personal": {"personal"}, "holder": {"personal"}}
        for tk in q.lower().split():
            tkc = tk.replace(",", "").replace("₱", "")
            try:
                if ".." in tkc:
                    a, b = tkc.split("..")
                    ranges.append((Decimal(a), Decimal(b)))
                    continue
                if tkc[:1] in "><" and len(tkc) > 1:
                    (gts if tkc[0] == ">" else lts).append(Decimal(tkc[1:]))
                    continue
                if re.fullmatch(r"\d+(\.\d+)?", tkc) and not re.fullmatch(r"20\d\d", tkc):
                    nums.append(Decimal(tkc))
                    continue
            except InvalidOperation:
                pass
            if re.fullmatch(r"20\d\d(-\d\d){0,2}", tk):
                dates.append(tk)
            elif tk in ("bank", "sheet"):
                side = tk
            elif tk in ("in", "out"):
                direction = tk
            elif tk in status_words:
                statuses |= status_words[tk]
            else:
                words.append(tk)
        notes = self._ws.state.notes

        def ok(x, status, hay):
            if side and side != ("bank" if isinstance(x, BankTxn) else "sheet"):
                return False
            if direction and x.direction != direction:
                return False
            if statuses and status not in statuses:
                return False
            if nums and x.amount not in nums:
                return False
            if any(not (a <= x.amount <= b) for a, b in ranges):
                return False
            if any(x.amount <= g for g in gts) or any(x.amount >= l_ for l_ in lts):
                return False
            if dates and not any(iso(x.date).startswith(d) for d in dates):
                return False
            return all(w in hay for w in words)

        out = []
        for b in r.bank_all:
            st = self._status_bank(b)
            hay = f"{b.id} {b.description} {b.details} {b.counterparty} {notes.get(b.id, '')}".lower()
            if b.id in self._mb:
                hay += " " + " ".join(l.member for l in self._mb[b.id].ledger).lower()
            if ok(b, st, hay):
                d = self._bank_dict(b)
                if self._ok(d, f):
                    out.append((b.date, 0, d))
        for l in r.ledger_all:
            st = self._status_sheet(l)
            hay = f"{l.id} row {l.row} {l.type} {l.member} {l.note} {l.admin} {notes.get(l.id, '')}".lower()
            if ok(l, st, hay):
                d = self._sheet_dict(l)
                if self._ok(d, f):
                    out.append((l.date or date.min, 1, d))
        out.sort(key=lambda z: (z[0], z[1]))
        items = [z[2] for z in out]
        tin = sum((Decimal(i["amount"]) for i in items if i["dir"] == "in"), ZERO)
        tout = sum((Decimal(i["amount"]) for i in items if i["dir"] == "out"), ZERO)
        sort = (filters or {}).get("sort", "date")
        if sort == "date-desc":
            items.reverse()
        elif sort in ("amount", "amount-desc"):
            items.sort(key=lambda i: Decimal(i["amount"]), reverse=sort == "amount-desc")
        return {"items": items, "total": len(items), "in": money(tin), "out": money(tout)}

    # ------------------------------------------------------------------ export
    @_safe
    def export(self) -> dict:
        r = self._ensure()
        name = f"Reconciliation {datetime.now():%Y-%m-%d %H%M}.xlsx"
        path = export(r, self._ws.folder / name, self._ws.state.notes, self._ws.checks(r))
        open_path(path)
        return {"ok": True, "path": str(path), "name": path.name}

    CSV_COLUMNS = ["Date", "Source", "In/Out", "Amount", "Signed amount", "Status", "Name / member", "Type",
                   "Linked members", "Matched with", "BPI text", "Statement file", "Statement page",
                   "Balance after", "Sheet row", "Ticked in column H", "Logged by", "Sheet note (col I/J)",
                   "Your note", "Set-aside reason", "Reference", "ID"]

    def _csv_row(self, x: dict) -> list:
        bank = x["side"] == "bank"
        ref = x.get("ref", {})
        amt = Decimal(x["amount"])
        partners = "; ".join(
            (f"bank {p['date']} {p['amount']}{' ' + p['name'] if p.get('name') else ''} ({p['statement']} p.{p['ref']['page']})"
             if p["side"] == "bank" else f"sheet row {p['row']} {p.get('name') or ''} {p['what']} {p['amount']}")
            for p in x.get("partners", []))
        return [
            x["date"] or x.get("dateRaw", ""), "Bank" if bank else "Sheet", "In" if x["dir"] == "in" else "Out",
            money(amt), money(amt if x["dir"] == "in" else -amt), x["statusText"], x.get("name") or "", x["what"],
            ", ".join(x.get("members", [])), partners,
            (x["bankText"] + (" " + x["details"] if x.get("details") else "")) if bank else "",
            ref.get("file", "") if bank else "", ref.get("page", "") if bank else "",
            ref.get("balance", "") if bank else "",
            "" if bank else x["row"], "" if bank else ("Yes" if ref.get("checked") else "No"),
            "" if bank else (x.get("admin") or ""), "" if bank else (x.get("sheetNote") or ""),
            x.get("note", ""), x.get("reason", ""), ref.get("text", ""), x["id"],
        ]

    def export_search(self, q: str = "", filters: dict | None = None, fmt: str = "xlsx",
                      label: str = "") -> dict:
        """Save everything the current search & filters find (not just the 500 shown).

        fmt "xlsx": a workbook with formulas (visible-row totals, summary by status/month/member/type,
        admin check columns). fmt "csv": plain rows.
        """
        import csv
        from ..search_export import write_search_xlsx
        fmt = "csv" if fmt == "csv" else "xlsx"
        if not (q or "").strip() and not self._norm(filters):
            return {"error": "Search for something or pick a filter first."}
        name = f"Paluwagan search {datetime.now():%Y-%m-%d %H%M}.{fmt}"
        if self._window:
            import webview
            res = self._window.create_file_dialog(
                webview.FileDialog.SAVE, directory=str(Path.home() / "Downloads"), save_filename=name,
                file_types=(("Excel workbook (*.xlsx)",) if fmt == "xlsx" else ("CSV file (*.csv)",)))
            if not res:
                return {"cancelled": True}
            path = Path(res if isinstance(res, str) else res[0])
        else:
            path = self._ws.folder / name
        if path.suffix.lower() != "." + fmt:
            path = path.with_suffix("." + fmt)
        with self._lock:
            found = self._search_all(q, filters)
            if "error" in found:
                return found
            if fmt == "csv":
                # utf-8 with BOM so Excel shows names correctly
                with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                    w = csv.writer(fh)
                    w.writerow(self.CSV_COLUMNS)
                    for x in found["items"]:
                        w.writerow(self._csv_row(x))
            else:
                r = self._r
                write_search_xlsx(path, found["items"], {
                    "query": (q or "").strip(), "filters": label, "at": datetime.now(),
                    "title": "Search results" + (f" – “{q.strip()}”" if (q or "").strip() else ""),
                    "workbook": self._ws.ledger_label(),
                    "statements": ", ".join(f"{st.label} ({st.file})" for st in r.statements),
                })
        if fmt == "xlsx" and self._window:
            open_path(path)
        return {"ok": True, "path": str(path), "name": path.name, "rows": found["total"]}

    def export_csv(self, q: str = "", filters: dict | None = None) -> dict:
        return self.export_search(q, filters, "csv")

    @_safe
    def reveal_folder(self) -> dict:
        return {"ok": open_path(self._ws.folder)}
