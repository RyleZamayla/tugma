"""Excel export of Search & filter results, built for admins to work in.

Everything that is a total is a formula, so it stays right when an admin
filters, sorts, adds a row or changes an amount:

* Results  – one row per bank line / sheet entry (an Excel table with filters).
             The band above the table totals only the rows that are visible
             (SUBTOTAL), so filtering the table updates it straight away.
             Yellow columns are for the admin to fill in (check + comment).
* Summary  – totals by direction, source, status, month, member and type, all
             SUMIFS/COUNTIFS over the Results columns, plus the admin-check tally.
* How to use – what each sheet does and which cells to edit.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

FONT = "Arial"
NAVY = "1F3A5F"
PESO = '"₱"#,##0.00'
COUNT = '#,##0'
DATE = "d mmm yyyy"
MONTH = "mmm yyyy"
INPUT_FILL = PatternFill("solid", fgColor="FFF4C2")
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
BAND_FILL = PatternFill("solid", fgColor="EEF3F8")
THIN = Side(style="thin", color="C9D3DF")
CHECK_OPTIONS = ["OK", "Query", "Fixed in sheet", "Not paluwagan"]

FIRST = 6          # first data row on Results (header is row 5)
LAST = 20000       # formulas reach this far, so rows an admin adds are counted too

# (header, width, key)  – key is filled from the item dict, None = formula / input
COLUMNS = [
    ("Date", 12, "date"),
    ("Month", 10, None),
    ("Source", 8, "source"),
    ("In/Out", 7, "dir"),
    ("Amount", 14, "amount"),
    ("Money in", 13, None),
    ("Money out", 13, None),
    ("Signed amount", 14, None),
    ("Running total", 15, None),
    ("Status", 20, "status"),
    ("Member", 20, "member"),
    ("Name on bank / sheet", 26, "name"),
    ("Type", 24, "type"),
    ("Matched with", 40, "partners"),
    ("BPI text", 44, "bpi"),
    ("Statement file", 16, "file"),
    ("Page", 6, "page"),
    ("Balance after", 14, "balance"),
    ("Sheet row", 9, "row"),
    ("Ticked in col H", 9, "ticked"),
    ("Logged by", 11, "admin"),
    ("Sheet note", 22, "sheetNote"),
    ("Note in app", 22, "note"),
    ("Set-aside reason", 22, "reason"),
    ("Admin check", 14, None),
    ("Admin comment", 30, None),
    ("ID", 13, "id"),
]
COL = {h: get_column_letter(i) for i, (h, _, _) in enumerate(COLUMNS, 1)}


def _rng(header: str) -> str:
    c = COL[header]
    return f"Results!${c}${FIRST}:${c}${LAST}"


def _flat(x: dict) -> dict:
    bank = x["side"] == "bank"
    ref = x.get("ref", {})
    partners = "; ".join(
        (f"bank {p['date']} {p['amount']}{' ' + p['name'] if p.get('name') else ''}"
         if p["side"] == "bank" else f"sheet row {p['row']} {p.get('name') or ''} {p['what']} {p['amount']}").strip()
        for p in x.get("partners", []))
    return {
        "date": date.fromisoformat(x["date"]) if x.get("date") else (x.get("dateRaw") or None),
        "source": "Bank" if bank else "Sheet",
        "dir": "In" if x["dir"] == "in" else "Out",
        "amount": Decimal(x["amount"]),
        "status": x["statusText"],
        "member": ", ".join(x.get("members", [])),
        "name": x.get("name") or "",
        "type": x["what"],
        "partners": partners,
        "bpi": (x["bankText"] + (" " + x["details"] if x.get("details") else "")) if bank else "",
        "file": ref.get("file", "") if bank else "",
        "page": ref.get("page") if bank else None,
        "balance": Decimal(ref["balance"]) if bank and ref.get("balance") else None,
        "row": None if bank else x.get("row"),
        "ticked": "" if bank else ("Yes" if ref.get("checked") else "No"),
        "admin": "" if bank else (x.get("admin") or ""),
        "sheetNote": "" if bank else (x.get("sheetNote") or ""),
        "note": x.get("note", ""),
        "reason": x.get("reason", ""),
        "id": x["id"],
    }


def _style_head(cells):
    for c in cells:
        c.font = Font(name=FONT, bold=True, color="FFFFFF")
        c.fill = HEAD_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)


def _results_sheet(wb: Workbook, rows: list[dict], title: str):
    ws = wb.create_sheet("Results")
    last = FIRST + len(rows) - 1
    ws["A1"] = title
    ws["A1"].font = Font(name=FONT, bold=True, size=14, color=NAVY)
    ws["A2"] = "Totals of the rows you can see – they change when you filter the table below."
    ws["A2"].font = Font(name=FONT, italic=True, color="5B6573")

    # visible-row totals (SUBTOTAL ignores rows hidden by the table filter)
    io = COL["In/Out"]
    def sub(h, fn=109):
        return f"=SUBTOTAL({fn},{COL[h]}{FIRST}:{COL[h]}{LAST})"
    band = [
        ("Rows shown", sub("ID", 103), COUNT),
        ("Money in", sub("Money in"), PESO),
        ("Money out", sub("Money out"), PESO),
        ("Net (in − out)", sub("Signed amount"), PESO),
    ]
    for i, (label, formula, fmt) in enumerate(band):
        col = 1 + i * 3
        lc = ws.cell(row=3, column=col, value=label)
        vc = ws.cell(row=3, column=col + 1, value=formula)
        lc.font = Font(name=FONT, bold=True, color="5B6573")
        vc.font = Font(name=FONT, bold=True, size=12)
        vc.number_format = fmt
        for c in (lc, vc):
            c.fill = BAND_FILL
            c.border = Border(top=THIN, bottom=THIN)
    ws.cell(row=3, column=2).comment = Comment(
        "Counts and totals only include rows the filter shows. Clear the filter to see everything.", "Paluwagan")

    # header + data
    for i, (h, w, _) in enumerate(COLUMNS, 1):
        ws.cell(row=FIRST - 1, column=i, value=h)
        ws.column_dimensions[get_column_letter(i)].width = w
    _style_head(ws[FIRST - 1])
    ws.row_dimensions[FIRST - 1].height = 30

    for r, x in enumerate(rows, FIRST):
        for i, (h, _, key) in enumerate(COLUMNS, 1):
            c = ws.cell(row=r, column=i)
            if key:
                v = x[key]
                c.value = float(v) if isinstance(v, Decimal) else v
            c.font = Font(name=FONT)
        d, a, s = COL["Date"], COL["Amount"], COL["Signed amount"]
        ws[f"{COL['Month']}{r}"] = f'=IF(ISNUMBER({d}{r}),DATE(YEAR({d}{r}),MONTH({d}{r}),1),"")'
        ws[f"{COL['Money in']}{r}"] = f'=IF({io}{r}="In",{a}{r},0)'
        ws[f"{COL['Money out']}{r}"] = f'=IF({io}{r}="Out",{a}{r},0)'
        ws[f"{s}{r}"] = f"={COL['Money in']}{r}-{COL['Money out']}{r}"
        ws[f"{COL['Running total']}{r}"] = f"=SUM(${s}${FIRST}:{s}{r})"
        for h in ("Admin check", "Admin comment"):
            ws[f"{COL[h]}{r}"].fill = INPUT_FILL
        ws[f"{d}{r}"].number_format = DATE
        ws[f"{COL['Month']}{r}"].number_format = MONTH
        for h in ("Amount", "Money in", "Money out", "Signed amount", "Running total", "Balance after"):
            ws[f"{COL[h]}{r}"].number_format = PESO

    if rows:
        ref = f"A{FIRST - 1}:{get_column_letter(len(COLUMNS))}{last}"
        t = Table(displayName="ResultsTable", ref=ref)
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
        ws.add_table(t)
        dv = DataValidation(type="list", formula1='"' + ",".join(CHECK_OPTIONS) + '"', allow_blank=True,
                            showErrorMessage=True, errorTitle="Admin check",
                            error="Pick one of: " + ", ".join(CHECK_OPTIONS))
        ws.add_data_validation(dv)
        dv.add(f"{COL['Admin check']}{FIRST}:{COL['Admin check']}{LAST}")
        # colour the admin check so progress is visible at a glance
        chk = f"{COL['Admin check']}{FIRST}:{COL['Admin check']}{LAST}"
        for word, colour in (("OK", "D8F0E0"), ("Fixed in sheet", "D8F0E0"), ("Query", "F9D7D3"),
                             ("Not paluwagan", "E4E7EC")):
            ws.conditional_formatting.add(chk, FormulaRule(
                formula=[f'${COL["Admin check"]}{FIRST}="{word}"'], fill=PatternFill("solid", fgColor=colour)))
        ws[f"{COL['Admin check']}{FIRST - 1}"].comment = Comment(
            "Yellow columns are for you. Pick OK, Query, Fixed in sheet or Not paluwagan; "
            "the Summary sheet counts them.", "Paluwagan")
    ws.freeze_panes = f"B{FIRST}"
    ws.sheet_view.zoomScale = 110
    return ws


def _summary_sheet(wb: Workbook, rows: list[dict], meta: dict):
    ws = wb.active
    ws.title = "Summary"
    ws.column_dimensions["A"].width = 34
    for c in "BCDEF":
        ws.column_dimensions[c].width = 16
    ws["A1"] = "Paluwagan – search & filter export"
    ws["A1"].font = Font(name=FONT, bold=True, size=16, color=NAVY)
    info = [
        ("Search", meta.get("query") or "(none)"),
        ("Filters", meta.get("filters") or "(none)"),
        ("Exported", meta.get("at", datetime.now()).strftime("%d %b %Y %H:%M")),
        ("Workbook", meta.get("workbook", "")),
    ]
    sts = [x.strip() for x in (meta.get("statements") or "").split("), ") if x.strip()]
    for i, st in enumerate(sts):
        info.append(("Statements" if i == 0 else "", st if st.endswith(")") else st + ")"))
    r = 3
    for k, v in info:
        ws.cell(row=r, column=1, value=k).font = Font(name=FONT, bold=True, color="5B6573")
        ws.cell(row=r, column=2, value=v).font = Font(name=FONT)
        r += 1
    ws.cell(row=r, column=1, value="Every number below is a formula over the Results sheet, so it updates if "
                                   "you change, add or delete rows there.").font = Font(name=FONT, italic=True,
                                                                                        color="5B6573")
    r += 2

    AMT, IO, SRC = _rng("Amount"), _rng("In/Out"), _rng("Source")

    def table(title: str, crit_rng: str | None, labels: list, fmt_label=None, total=True):
        nonlocal r
        ws.cell(row=r, column=1, value=title).font = Font(name=FONT, bold=True, size=12, color=NAVY)
        r += 1
        for i, h in enumerate(["", "Rows", "Money in", "Money out", "Net (in − out)"], 1):
            ws.cell(row=r, column=i, value=h)
        _style_head(ws[r][:5])
        r += 1
        start = r
        for lab in labels:
            a = ws.cell(row=r, column=1, value=lab)
            a.font = Font(name=FONT)
            if fmt_label:
                a.number_format = fmt_label
                a.alignment = Alignment(horizontal="left")
            crit = f",{crit_rng},$A{r}" if crit_rng else ""
            ws.cell(row=r, column=2, value=f"=COUNTIFS({IO},\"?*\"{crit})").number_format = COUNT
            ws.cell(row=r, column=3, value=f"=SUMIFS({AMT},{IO},\"In\"{crit})").number_format = PESO
            ws.cell(row=r, column=4, value=f"=SUMIFS({AMT},{IO},\"Out\"{crit})").number_format = PESO
            ws.cell(row=r, column=5, value=f"=C{r}-D{r}").number_format = PESO
            for c in ws[r][1:5]:
                c.font = Font(name=FONT)
            r += 1
        if total and len(labels) > 1:
            ws.cell(row=r, column=1, value="Total").font = Font(name=FONT, bold=True)
            for col, fmt in ((2, COUNT), (3, PESO), (4, PESO), (5, PESO)):
                L = get_column_letter(col)
                c = ws.cell(row=r, column=col, value=f"=SUM({L}{start}:{L}{r - 1})")
                c.number_format = fmt
                c.font = Font(name=FONT, bold=True)
                c.border = Border(top=Side(style="thin", color="1F3A5F"))
            r += 1
        r += 1

    table("Overall", None, ["All results"], total=False)
    table("Bank vs sheet", SRC, [s for s in ("Bank", "Sheet") if any(x["source"] == s for x in rows)] or ["Bank"])
    statuses = [k for k, _ in Counter(x["status"] for x in rows).most_common()]
    table("By status", _rng("Status"), statuses or ["–"])
    months = sorted({date(x["date"].year, x["date"].month, 1) for x in rows if isinstance(x["date"], date)})
    if months:
        undated = sum(1 for x in rows if not isinstance(x["date"], date))
        table("By month" + (f"  (leaves out {undated} row(s) with no date)" if undated else ""),
              _rng("Month"), months, fmt_label=MONTH)
    types = [k for k, _ in Counter(x["type"] for x in rows).most_common()]
    table("By type", _rng("Type"), types or ["–"])
    members = [k for k, _ in Counter(x["member"] for x in rows if x["member"]).most_common()]
    if members:
        table("By member (bank lines show the member(s) they are linked to)", _rng("Member"), members)

    # admin progress
    ws.cell(row=r, column=1, value="Admin check progress").font = Font(name=FONT, bold=True, size=12, color=NAVY)
    r += 1
    for i, h in enumerate(["", "Rows", "Share"], 1):
        ws.cell(row=r, column=i, value=h)
    _style_head(ws[r][:3])
    r += 1
    start = r
    chk, ids = _rng("Admin check"), _rng("ID")
    for lab in CHECK_OPTIONS + ["Not checked yet"]:
        ws.cell(row=r, column=1, value=lab).font = Font(name=FONT)
        f = (f'=COUNTIFS({ids},"?*",{chk},"")' if lab == "Not checked yet" else f'=COUNTIFS({chk},$A{r})')
        ws.cell(row=r, column=2, value=f).number_format = COUNT
        ws.cell(row=r, column=3, value=f'=IF(SUM($B${start}:$B${start + len(CHECK_OPTIONS)})=0,0,'
                                       f'B{r}/SUM($B${start}:$B${start + len(CHECK_OPTIONS)}))').number_format = "0%"
        r += 1
    ws.freeze_panes = "A3"
    ws.sheet_view.showGridLines = False
    return ws


def _help_sheet(wb: Workbook):
    ws = wb.create_sheet("How to use")
    ws.column_dimensions["A"].width = 110
    lines = [
        ("How to use this workbook", "title"),
        ("Summary – totals by direction, bank vs sheet, status, month, type and member, and the admin check "
         "tally. Every number is a formula over the Results sheet.", ""),
        ("Results – one row per bank transaction or sheet entry that matched the search. Use the arrows in the "
         "header row to filter or sort. The totals at the top count only the rows you can see.", ""),
        ("Yellow cells are for you: 'Admin check' (pick OK, Query, Fixed in sheet or Not paluwagan) and "
         "'Admin comment'. Summary → Admin check progress counts them.", "input"),
        ("Month, Money in, Money out, Signed amount and Running total are formulas – don't type over them. Signed amount is the "
         "amount with money out as a minus; Running total adds those up row by row.", ""),
        ("Adding a row: type it straight under the table and Excel extends the table and its formulas; the "
         "Summary includes it automatically. Fill Date, Source (Bank/Sheet), In/Out (In/Out) and Amount.", ""),
        ("Editing an amount or status here changes the totals in this file only – it does not change the "
         "Paluwagan workbook or the app. Make the real fix in the Trans sheet, then export again.", ""),
        ("References: Statement file + Page point to the BPI PDF; Sheet row points to the Trans sheet row "
         "(column H = ticked).", ""),
        ("Contains member names and amounts – keep it private.", "warn"),
    ]
    for i, (text, kind) in enumerate(lines, 1):
        c = ws.cell(row=i, column=1, value=text)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        c.font = Font(name=FONT, bold=kind == "title", size=14 if kind == "title" else 11,
                      color=NAVY if kind == "title" else ("9B1C1C" if kind == "warn" else "1C2430"))
        if kind == "input":
            c.fill = INPUT_FILL
        ws.row_dimensions[i].height = 22 if kind == "title" else 32
    ws.sheet_view.showGridLines = False


def write_search_xlsx(path: str | Path, items: list[dict], meta: dict) -> Path:
    path = Path(path)
    rows = [_flat(x) for x in items]
    wb = Workbook()
    _summary_sheet(wb, rows, meta)
    _results_sheet(wb, rows, meta.get("title", "Search results"))
    _help_sheet(wb)
    wb.calculation.fullCalcOnLoad = True   # Excel/Numbers compute every formula on open
    wb.save(path)
    return path
