"""Command line entry point.

    paluwagan [FOLDER]                 open the app in its own window (default)
    paluwagan check [FOLDER]           print the bank reconciliation summary
    paluwagan coop [FOLDER]            print the Coop Summary, overdue loans and the import report
    paluwagan import [FOLDER] [--yes]  import the workbook into the coop records (tugma.db)
    paluwagan export [FOLDER] [-o X]   write the Excel reconciliation report
"""
from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal
from pathlib import Path

from .desktop import app_home, is_packaged
from .recon import fund_position, gap_breakdown, holder_summary, monthly_summary, statement_summary
from .store import Workspace


def _log_to(path: Path) -> None:
    """A windowed app has no console (stdout/stderr are None), so errors go to a log file in the workspace."""
    if sys.stdout is None or sys.stderr is None:
        try:
            fh = open(path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 – lives as long as the app
        except OSError:
            fh = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        sys.stdout = sys.stdout or fh
        sys.stderr = sys.stderr or fh


def _ws(a) -> Workspace:
    return Workspace(a.folder, workbook=a.workbook, statements=a.statements, sheet=a.sheet)


def cmd_check(a) -> int:
    ws = _ws(a)
    r = ws.run()
    p = lambda x: f"{x:>14,.2f}"  # noqa: E731
    print(f"Ledger: {ws.ledger_label()}")
    print("\nSTATEMENTS")
    for x in statement_summary(r):
        print(f"  {x['statement']:<24} bank in {p(x['bank_in'])}  sheet in {p(x['sheet_in'])}  "
              f"bank out {p(x['bank_out'])}  sheet out {p(x['sheet_out'])}  "
              f"{'OK' if not x['problems'] else '; '.join(x['problems'])}")
    print("\nMONTHS              bank in      sheet in       in gap      bank out     sheet out      out gap")
    for x in monthly_summary(r):
        print(f"  {x['month']}  {p(x['bank_in'])}{p(x['sheet_in'])}{p(x['bank_in']-x['sheet_in'])}"
              f"{p(x['bank_out'])}{p(x['sheet_out'])}{p(x['bank_out']-x['sheet_out'])}")
    print("\nWHERE THE NET GAP COMES FROM")
    for k, v in gap_breakdown(r):
        print(f"  {k:<56}{p(v)}")
    ub = sum((b.amount for b in r.unmatched_bank), Decimal(0))
    ul = sum((l.amount for l in r.unmatched_ledger), Decimal(0))
    print(f"\nMatched groups: {len(r.matches)}   Suggestions: {len(r.suggestions)}   "
          f"Pass-through pairs: {len(r.passthrough)}")
    print(f"Bank lines not in sheet: {len(r.unmatched_bank)} ({ub:,.2f})")
    print(f"Sheet rows not in bank:  {len(r.unmatched_ledger)} ({ul:,.2f})")

    h = holder_summary(r)
    print("\nACCOUNT HOLDER'S OWN MONEY (not paluwagan)")
    print(f"  Put in      {p(h['in'])}   ({h['marked']} marked by you, {h['by_name']} under the holder's own name)")
    print(f"  Taken out   {p(-h['out'])}")
    if h["merchant_lines"]:
        print(f"  Card/shop   {p(-h['merchant'])}   ({h['merchant_lines']} 'Payment to Merchant' debits)")
    print(f"  Net         {p(h['net'])}   "
          + ("(holder's own money still in the account)" if h["net"] > 0 else
             "(holder took out more of their own than they put in)" if h["net"] < 0 else ""))
    if not r.holder_names and not h["marked"]:
        print("  Nothing marked yet: mark bank lines as the account holder's, or name the holder on the Bank names page.")

    fp = fund_position(r)
    if fp:
        print(f"\nFUND POSITION")
        print(f"  {fp['start']:%b %d}: bank opening {p(fp['opening'])}   sheet balance the day before {p(fp['sheet_start'])}"
              f"   difference {p(fp['start_diff'])}")
        print(f"  {fp['end']:%b %d}: bank closing {p(fp['closing'])}")
        print(f"          take away the holder's own money    {p(-fp['holder_net'])}")
        print(f"          = bank without the holder's money   {p(fp['in_bank'])}")
        print(f"          sheet balance on {fp['end']:%b %d}           {p(fp['sheet_end'])}")
        print(f"          still apart (bank − sheet)          {p(fp['diff'])}"
              + ("   (bank holds less than the sheet says)" if fp["diff"] < 0 else ""))
        if fp["holder_net"] < 0:
            print(f"  The holder took out {-fp['holder_net']:,.2f} more of 'their own' money than they put in."
                  " Unless it's explained, that came out of paluwagan money.")

    cc = ws.checks(r)
    sv = cc["savings"]
    if sv:
        t = sv["totals"]
        print("\nSAVINGS SHEET vs TRANS")
        print(f"  Credited on Savings sheet {p(t['credited'])}   logged in Trans {p(t['logged'])}"
              f"   difference {p(t['credited'] - t['logged'])}")
        print(f"  Logged savings: in bank {p(t['in_bank'])}  not in bank {p(t['not_in_bank'])}"
              f"  no statement {p(t['no_statement'])}")
        for x in sv["members"]:
            if x["diff"] or x["not_in_bank"]:
                print(f"    {x['member']:<20} credited {p(x['credited'])} logged {p(x['logged'])}"
                      f" diff {p(x['diff'])}  not in bank {p(x['not_in_bank'])}")
        for x in sv["not_on_savings_sheet"]:
            print(f"    {x['member']:<20} logged {p(x['logged'])} ({x['rows']} rows) – no clear Savings-sheet member")
    lo = cc["loans"]
    if lo:
        t = lo["totals"]
        print("\nLOANS SHEET vs TRANS")
        print(f"  {t['loans']} loans, principal {p(t['principal'])}: {t['found']} found in Trans "
              f"({t['found_in_bank']} of those in the bank), {t['not_logged']} not found ({p(t['not_logged_amount'])})")
        print(f"  Releases logged in Trans {p(t['trans_releases'])}; with no Loans-sheet loan {p(t['unlinked_amount'])}")
        print(f"  Payments per Loans sheet {p(t['paid_per_loans'])}   logged in Trans {p(t['payments_logged'])}"
              f"   (in bank {p(t['payments_in_bank'])})")
        for x in lo["loans"]:
            if not x["trans"] or x["note"]:
                print(f"    row {x['row']:>3} {x['released'] or '?'} {x['name']:<18} {p(x['principal'])}  {x['note']}")
        for x in lo["releases_not_on_loans_sheet"]:
            print(f"    Trans row {x['row']:>3} {x['date']} {x['member']:<18} {p(x['amount'])}  no Loans-sheet loan ({x['bank']})")
        for x in lo["payments"]:
            if x["diff"]:
                print(f"    {x['borrower']:<20} paid per Loans {p(x['paid_per_loans'])} logged {p(x['logged'])} diff {p(x['diff'])}")
        for x in lo["payments_not_on_loans_sheet"]:
            print(f"    {x['member']:<20} payments logged {p(x['logged'])} ({x['rows']} rows) – no clear Loans-sheet borrower")
    return 0


def cmd_export(a) -> int:
    from .report import export
    ws = _ws(a)
    r = ws.run()
    out = Path(a.output) if a.output else ws.folder / "Reconciliation.xlsx"
    export(r, out, ws.state.notes, ws.checks(r))
    print(f"Wrote {out}")
    return 0


def cmd_import(a) -> int:
    ws = _ws(a)
    n = ws.app_changes()
    if n:
        print(f"Importing again is locked: {n} change(s) were made in Tugma since the import, and importing\n"
              "would replace them. Do it from the Files page in the window if you really mean to.")
        return 1
    plan = ws.import_preview(a.workbook)
    print(f"Importing {plan.workbook} (coop year {plan.year})\n")
    for c in plan.report:
        print(f"  [{ {'good': 'ok', 'warn': '!!', 'info': '--'}[c.level] }] {c.title}")
        if c.detail:
            print(f"       {c.detail}")
    if ws.db_path.exists():
        print(f"\n{ws.db_path.name} already exists; it will be moved into backups/ first.")
    if not a.yes:
        if input("\nImport now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing imported.")
            return 1
    dbp, moved = ws.import_workbook(a.workbook)
    print(f"Imported into {dbp}" + (f" (previous database in backups/{moved.name})" if moved else ""))
    return 0


def cmd_audit(a) -> int:
    """Check the audit log is intact and every record matches its last logged version."""
    from . import audit
    ws = _ws(a)
    if not ws.has_db():
        print("No coop records yet. Run 'paluwagan import' first.")
        return 1
    db = ws.db()
    try:
        v = audit.verify(db.con)
        last = db.con.execute("SELECT at, user, action, entity, entity_id FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        db.close()
    print(f"Audit log: {v['entries']} changes, fingerprint {v['fingerprint']}")
    if last:
        print(f"Last change: {last[0]} by {last[1]} ({last[2]} {last[3]} {last[4]})".rstrip())
    if v["ok"]:
        print("OK: the log is intact and every record matches its last logged version.")
        return 0
    if v["broken"]:
        print(f"BROKEN: the log was changed from entry {v['broken'].get('id')} onwards.")
    for k, label in (("changed", "differ from the log"), ("unknown", "have no log entry"), ("missing", "disappeared")):
        if v[k]:
            print(f"BROKEN: {len(v[k])} record(s) {label}: {', '.join(v[k][:10])}{' …' if len(v[k]) > 10 else ''}")
    return 2


def cmd_admin(a) -> int:
    """Set up the System Administrator, or give them a new password if it's forgotten. The password is typed
    at a prompt (or piped in), never as an argument, so it isn't saved in the shell history; only its hash is stored."""
    import getpass
    from .records import ROLES, RecordError, Records
    ws = _ws(a)
    if not ws.has_db():
        print("No coop records yet. Run 'paluwagan import' first.")
        return 1
    name = (a.name or "").strip() or input("Name of the System Administrator: ").strip()
    if sys.stdin.isatty():
        pw = getpass.getpass("Password (8+ characters): ")
        if getpass.getpass("Type it again: ") != pw:
            print("The two passwords don't match. Nothing was changed.")
            return 1
    else:
        pw = sys.stdin.readline().rstrip("\r\n")
    db = ws.db()
    try:
        uid = Records(db, "command line").setup_sysadmin(name, pw)
        u = db.con.execute("SELECT name FROM users WHERE id = ?", (uid,)).fetchone()
    except RecordError as e:
        print(e)
        return 1
    finally:
        db.close()
    print(f"{u[0]} is now the {ROLES['sysadmin']}. It's in the audit log. Sign in to Tugma with that name and password.")
    return 0


def cmd_coop(a) -> int:
    from .coop import coop_summary, loan_views
    ws = _ws(a)
    if not ws.has_db():
        print("No coop records yet. Run 'paluwagan import' first.")
        return 1
    db = ws.db()
    try:
        s = coop_summary(db)
        p = lambda x: f"{x:>14,.2f}"  # noqa: E731
        print(f"COOP SUMMARY {s['year']}   ({s['members']} members, {s['non_members']} non-member borrowers)")
        for label, k in (("Coop savings", "savings"), ("Loan profit", "loan_profit"),
                         ("Officer incentive", "officer_incentive"), ("Unpaid loans", "unpaid"),
                         ("Total coop funds", "total_funds"), ("Expected cash on hand", "expected_coh"),
                         ("Logged cash (in − out, every admin)", "actual_coh")):
            print(f"  {label:<38}{p(s[k])}")
        print(f"  {'Shares':<38}{s['shares']:>14}   share per head {s['share_per_head']:,.2f}"
              f"   officers {s['officers']} × {s['per_officer']:,.2f}")
        sh = s["sheet"]
        if sh.get("divisor") and sh["totals"].get("share_per_head"):
            print(f"  (the Summary sheet divided by {sh['divisor']} shares: {Decimal(sh['totals']['share_per_head']):,.2f} per head)")
        lo = s["loans"]
        print(f"\nLOANS  {lo['count']} loans: {lo['active']} active, {lo['overdue']} overdue, {lo['paid']} paid;"
              f" behind {lo['behind']:,.2f}")
        for v in sorted((v for v in loan_views(db) if v.status == "overdue"), key=lambda v: -v.behind):
            print(f"  {v.loan.released}  {v.loan.borrower:<24} balance {p(v.balance)}  behind {p(v.behind)}"
                  f"  {v.months_behind} month(s)  last due {v.due_date}")
        print("\nIMPORT REPORT")
        for c in db.meta_json("import_report", []):
            print(f"  [{ {'good': 'ok', 'warn': '!!', 'info': '--'}[c['level']] }] {c['title']}")
    finally:
        db.close()
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.stdout is None or sys.stderr is None:      # windowed (.exe / pythonw): no console
        _log_to((app_home() if is_packaged() else Path.cwd()) / "paluwagan.log")
    cmd = "window"
    if argv and argv[0] in ("check", "coop", "import", "export", "audit", "admin", "window"):
        cmd = argv.pop(0)
    ap = argparse.ArgumentParser(prog="paluwagan", description="Tugma: the coop's records, checked against BPI statements.")
    ap.add_argument("folder", nargs="?", default=None,
                    help="workspace folder (default: current folder; packaged app: 'workspace' next to the app)")
    ap.add_argument("--workbook", help="path to the .xlsx (default: newest .xlsx in the folder)")
    ap.add_argument("--statements", nargs="+", help="statement PDFs (default: FOLDER/statements/*.pdf)")
    ap.add_argument("--sheet", default="Trans", help="ledger sheet name (default: Trans)")
    ap.add_argument("-o", "--output", help="export: output .xlsx path")
    ap.add_argument("--yes", action="store_true", help="import: don't ask before importing")
    ap.add_argument("--name", help="admin: the System Administrator's name (asked if left out)")
    ap.add_argument("--debug", action="store_true", help="window: allow the web inspector")
    a = ap.parse_args(argv)
    if a.folder is None:
        if is_packaged():
            a.folder = str(app_home())
        else:
            a.folder = "."
    if cmd == "check":
        return cmd_check(a)
    if cmd == "export":
        return cmd_export(a)
    if cmd == "coop":
        return cmd_coop(a)
    if cmd == "import":
        return cmd_import(a)
    if cmd == "audit":
        return cmd_audit(a)
    if cmd == "admin":
        return cmd_admin(a)
    from .gui.window import run_window
    run_window(_ws(a), debug=a.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
