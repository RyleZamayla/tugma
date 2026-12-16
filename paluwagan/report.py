"""Export the reconciliation to an Excel workbook."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .recon import (Result, fund_position, gap_breakdown, holder_summary, member_summary, monthly_summary,
                    statement_summary)

HEAD = PatternFill("solid", fgColor="1F3A5F")
PESO = '#,##0.00;[Red]-#,##0.00'


def _sheet(wb, title, headers, rows, money_cols=()):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        c.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append([float(v) if isinstance(v, Decimal) else v for v in r])
    for i, h in enumerate(headers, 1):
        col = get_column_letter(i)
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)]) + 2
        ws.column_dimensions[col].width = min(max(width, 9), 48)
        if h in money_cols:
            for c in ws[col][1:]:
                c.number_format = PESO
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def _b(b):
    return [b.id, b.date, b.description, b.counterparty or b.details, b.direction, b.amount, b.balance]


def _l(l):
    return [l.id, l.date or l.date_raw, l.type, l.member, l.direction, l.amount, l.note]


def export(r: Result, path: str | Path, notes: dict[str, str] | None = None, workbook=None) -> Path:
    notes = notes or {}
    wb = Workbook()
    wb.remove(wb.active)

    gb = gap_breakdown(r)
    ws = _sheet(wb, "Gap explained", ["Item", "Amount"], [[k, v] for k, v in gb], money_cols={"Amount"})
    ws.column_dimensions["A"].width = 58
    for row in (2, 3, len(gb) + 1):
        ws.cell(row=row, column=1).font = Font(bold=True)
        ws.cell(row=row, column=2).font = Font(bold=True)

    st = statement_summary(r)
    _sheet(wb, "By statement",
           ["Statement", "File", "Opening", "Bank in", "Bank out", "Bank net", "Closing",
            "Sheet in", "Sheet out", "Sheet net", "Net gap (bank−sheet)", "Statement check"],
           [[x["statement"], x["file"], x["opening"], x["bank_in"], x["bank_out"], x["bank_net"],
             x["closing"], x["sheet_in"], x["sheet_out"], x["sheet_net"],
             x["bank_net"] - x["sheet_net"], "; ".join(x["problems"]) or "OK – totals verified"]
            for x in st],
           money_cols={"Opening", "Bank in", "Bank out", "Bank net", "Closing", "Sheet in",
                       "Sheet out", "Sheet net", "Net gap (bank−sheet)"})

    ms = monthly_summary(r)
    _sheet(wb, "By month",
           ["Month", "Bank in", "Sheet in", "In gap", "Bank out", "Sheet out", "Out gap",
            "Bank charges & other (net)", "Unmatched bank in", "Unmatched sheet in",
            "Unmatched bank out", "Unmatched sheet out"],
           [[x["month"], x["bank_in"], x["sheet_in"], x["bank_in"] - x["sheet_in"],
             x["bank_out"], x["sheet_out"], x["bank_out"] - x["sheet_out"], x["bank_other"],
             x["unm_bank_in"], x["unm_sheet_in"], x["unm_bank_out"], x["unm_sheet_out"]] for x in ms],
           money_cols={h for h in ["Bank in", "Sheet in", "In gap", "Bank out", "Sheet out", "Out gap",
                                   "Bank charges & other (net)", "Unmatched bank in", "Unmatched sheet in",
                                   "Unmatched bank out", "Unmatched sheet out"]})

    bh = ["Bank ID", "Date", "Description", "Sender / receiver", "In/Out", "Amount", "Balance after"]
    lh = ["Sheet row", "Date", "Type", "Member", "In/Out", "Amount", "Sheet note"]
    _sheet(wb, "Bank – not in sheet", bh + ["Your note"],
           [_b(b) + [notes.get(b.id, "")] for b in sorted(r.unmatched_bank, key=lambda b: b.date)],
           money_cols={"Amount", "Balance after"})
    _sheet(wb, "Sheet – not in bank", lh + ["Checked (col H)", "Your note"],
           [_l(l) + ["Yes" if l.checked else "No", notes.get(l.id, "")]
            for l in sorted(r.unmatched_ledger, key=lambda l: l.date)],
           money_cols={"Amount"})

    def mrows(ms_):
        out = []
        for i, m in enumerate(ms_, 1):
            for b in m.bank:
                out.append([i, m.method, m.reason, "bank"] + _b(b)[:6])
            for l in m.ledger:
                out.append([i, m.method, m.reason, "sheet"] + _l(l)[:6])
        return out
    mh = ["Group", "Method", "Why", "Side", "ID", "Date", "Description/Type", "Name", "In/Out", "Amount"]
    _sheet(wb, "Suggestions to review", mh, mrows(r.suggestions), money_cols={"Amount"})
    _sheet(wb, "Pass-through", mh, mrows(r.passthrough), money_cols={"Amount"})
    _sheet(wb, "Bank charges & other", bh,
           [_b(b) for b in r.bank_only], money_cols={"Amount", "Balance after"})
    _sheet(wb, "Matched", mh, mrows(r.matches), money_cols={"Amount"})

    mm = member_summary(r)
    _sheet(wb, "Members", ["Member", "Rows", "Sheet in", "Sheet out", "Matched rows",
                           "Unmatched rows", "Unmatched amount", "Bank names seen"],
           [[x["member"], x["rows"], x["in"], x["out"], x["matched"], x["unmatched"],
             x["unmatched_amt"], x["bank_names"]] for x in mm],
           money_cols={"Sheet in", "Sheet out", "Unmatched amount"})
    # the account holder's own money and whether the bank holds what the sheet says
    h, fp = holder_summary(r), fund_position(r)
    rows = [["Put in by the holder", h["in"]], ["Taken out by the holder", -h["out"]]]
    if r.settings.merchant_is_personal:
        rows.append(["Card/shop payments ('Payment to Merchant')", -h["merchant"]])
    rows.append(["Holder's net (own money left in the account; negative = took out more than put in)", h["net"]])
    if fp:
        rows += [["", None],
                 [f"Bank opening balance {fp['start']:%b %d, %Y}", fp["opening"]],
                 ["Sheet balance the day before", fp["sheet_start"]],
                 ["Apart at the start (bank − sheet)", fp["start_diff"]],
                 [f"Bank closing balance {fp['end']:%b %d, %Y}", fp["closing"]],
                 ["Take away the holder's own money (net)", -fp["holder_net"]],
                 ["Bank, without the holder's money", fp["in_bank"]],
                 [f"Sheet balance on {fp['end']:%b %d, %Y} (every Trans row up to that day)", fp["sheet_end"]],
                 ["Still apart (bank − sheet)", fp["diff"]]]
    ws = _sheet(wb, "Holder & fund position", ["Item", "Amount"], rows, money_cols={"Amount"})
    ws.column_dimensions["A"].width = 78
    pers = sorted(r.personal + ([b for b in r.bank_only if b.kind == "merchant"]
                                if r.settings.merchant_is_personal else []), key=lambda b: (b.date, b.id))
    _sheet(wb, "Account holder's own", bh + ["Why", "Your note"],
           [_b(b) + [r.personal_reasons.get(b.id, "card/shop payment"), notes.get(b.id, "")] for b in pers],
           money_cols={"Amount", "Balance after"})

    if workbook:
        from .crosscheck import run_checks
        cc = run_checks(r, workbook)
        sv, lo = cc["savings"], cc["loans"]
        if sv:
            _sheet(wb, "Savings check",
                   ["Member (Savings sheet)", "Savings row", "Names in Trans", "Months credited", "Credited (Savings)",
                    "Logged (Trans)", "Credited − logged", "In bank", "Not in bank", "No statement", "Set aside"],
                   [[x["member"], x["row"], ", ".join(x["trans_names"]), x["months_credited"], x["credited"],
                     x["logged"], x["diff"], x["in_bank"], x["not_in_bank"], x["no_statement"], x["set_aside"]]
                    for x in sv["members"]] +
                   [[x["member"] + " (no clear Savings-sheet member)", None, x["member"], None, None, x["logged"],
                     None, x["in_bank"], x["not_in_bank"], x["no_statement"], x["set_aside"]]
                    for x in sv["not_on_savings_sheet"]],
                   money_cols={"Credited (Savings)", "Logged (Trans)", "Credited − logged", "In bank",
                               "Not in bank", "No statement", "Set aside"})
        if lo:
            _sheet(wb, "Loans check",
                   ["Loans row", "Released", "Borrower", "Membership", "Principal", "Status (Loans)",
                    "Trans row(s)", "Logged amount", "Bank", "Note"],
                   [[x["row"], x["released"], x["name"], x["membership"], x["principal"], x["status"],
                     " + ".join(str(n) for n in x.get("trans_rows", [])) or "not in Trans",
                     x.get("trans_amount"), x["bank"], x["note"]] for x in lo["loans"]] +
                   [[None, x["date"], x["member"], None, x["amount"], None, str(x["row"]), x["amount"], x["bank"],
                     "release in Trans with no loan on the Loans sheet"] for x in lo["releases_not_on_loans_sheet"]],
                   money_cols={"Principal", "Logged amount"})
            _sheet(wb, "Loan payments check",
                   ["Borrower (Loans sheet)", "Loans", "Released", "Names in Trans", "Paid (Loans)",
                    "Logged (Trans)", "Loans − Trans", "In bank", "Not in bank", "No statement", "Balance (Loans)"],
                   [[x["borrower"], x["loans"], x["released"], ", ".join(x["trans_names"]), x["paid_per_loans"],
                     x["logged"], x["diff"], x["in_bank"], x["not_in_bank"], x["no_statement"], x["balance"]]
                    for x in lo["payments"]] +
                   [[x["member"] + " (no clear borrower)", None, None, x["member"], None, x["logged"], None,
                     x["in_bank"], x["not_in_bank"], x["no_statement"], None]
                    for x in lo["payments_not_on_loans_sheet"]],
                   money_cols={"Released", "Paid (Loans)", "Logged (Trans)", "Loans − Trans", "In bank",
                               "Not in bank", "No statement", "Balance (Loans)"})

    ig = [[k, "bank", v] for k, v in r.ignored_bank.items()] + \
         [[k, "sheet", v] for k, v in r.ignored_ledger.items()]
    if ig:
        _sheet(wb, "Ignored by you", ["ID", "Side", "Reason"], ig)

    path = Path(path)
    wb.save(path)
    return path
