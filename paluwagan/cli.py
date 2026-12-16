"""Command line entry point.

    paluwagan [FOLDER]                 open the app in its own window (default)
    paluwagan tui [FOLDER]             the older terminal version (starts on the Files screen)
    paluwagan check [FOLDER]           print a summary to the terminal
    paluwagan export [FOLDER] [-o X]   write the Excel reconciliation report
"""
from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal
from pathlib import Path

from .crosscheck import run_checks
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
    print(f"Workbook: {ws.workbook_path().name}   Sheet: {ws.sheet}")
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

    cc = run_checks(r, ws.workbook_path())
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
    export(r, out, ws.state.notes, ws.workbook_path())
    print(f"Wrote {out}")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.stdout is None or sys.stderr is None:      # windowed (.exe / pythonw): no console
        _log_to((app_home() if is_packaged() else Path.cwd()) / "paluwagan.log")
    cmd = "window"
    if argv and argv[0] in ("check", "export", "tui", "window"):
        cmd = argv.pop(0)
    ap = argparse.ArgumentParser(prog="paluwagan", description="Reconcile the Paluwagan sheet with BPI statements.")
    ap.add_argument("folder", nargs="?", default=None,
                    help="workspace folder (default: current folder; packaged app: 'workspace' next to the app)")
    ap.add_argument("--workbook", help="path to the .xlsx (default: newest .xlsx in the folder)")
    ap.add_argument("--statements", nargs="+", help="statement PDFs (default: FOLDER/statements/*.pdf)")
    ap.add_argument("--sheet", default="Trans", help="ledger sheet name (default: Trans)")
    ap.add_argument("-o", "--output", help="export: output .xlsx path")
    ap.add_argument("--skip-files", action="store_true",
                    help="tui: go straight to the dashboard instead of the Files screen")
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
    if cmd == "window":
        from .gui.window import run_window
        run_window(_ws(a), debug=a.debug)
        return 0
    from .tui import run_tui
    run_tui(_ws(a), ask_files=not (a.skip_files or a.workbook or a.statements))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
