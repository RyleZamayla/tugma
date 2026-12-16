"""Tugma (Paluwagan reconciler) – terminal app (Textual)."""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, OptionList,
                             Static, TabbedContent, TabPane)
from textual.widgets.option_list import Option

from .bank import BankTxn
from .ledger import LedgerEntry, load_ledger
from .desktop import open_path
from .recon import BANK_ONLY_KINDS, Match, gap_breakdown, member_summary, monthly_summary, statement_summary
from .report import export
from .store import Workspace

ZERO = Decimal("0")


def peso(x, sign=False) -> str:
    if x is None:
        return ""
    s = f"{x:+,.2f}" if sign else f"{x:,.2f}"
    return "₱" + s if not s.startswith(("-", "+")) else s[0] + "₱" + s[1:]


def gap_text(x: Decimal) -> Text:
    if abs(x) < Decimal("0.005"):
        return Text("0.00", style="green")
    return Text(peso(x, sign=True), style="bold red" if abs(x) >= 1000 else "yellow")


def ddate(d) -> str:
    return d.strftime("%Y-%m-%d") if isinstance(d, date) else str(d or "")


STATUS_STYLE = {
    "matched": "green", "linked": "bold green", "suggested": "yellow", "unmatched": "bold red",
    "ignored": "dim", "pass-through": "cyan", "bank charge": "magenta", "no statement": "dim italic",
    "holder's own": "blue",
}


# ======================================================================= modals
class FormModal(ModalScreen):
    """Small form: a title, some help text and a few text inputs."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, fields: list[tuple[str, str]], help_text: str = ""):
        super().__init__()
        self._title, self._fields, self._help = title, fields, help_text

    def compose(self) -> ComposeResult:
        with Vertical(id="form"):
            yield Label(self._title, id="form-title")
            if self._help:
                yield Static(self._help, id="form-help")
            for i, (label, default) in enumerate(self._fields):
                yield Label(label)
                yield Input(value=default, id=f"f{i}")
            with Horizontal(id="form-buttons"):
                yield Button("Save", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#f0", Input).focus()

    @on(Input.Submitted)
    def _submitted(self) -> None:
        self._ok()

    @on(Button.Pressed, "#ok")
    def _ok(self) -> None:
        self.dismiss([self.query_one(f"#f{i}", Input).value for i in range(len(self._fields))])

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)



# ======================================================================= files
def pick_files(prompt: str, kinds: list[str], multiple: bool) -> list[str]:
    """macOS file picker. Returns [] if cancelled or not on a Mac."""
    if sys.platform != "darwin":
        return []
    types = ", ".join(f'"{k}"' for k in kinds)
    many = " with multiple selections allowed" if multiple else ""
    script = f"""
    set fs to choose file with prompt "{prompt}" of type {{{types}}}{many}
    if class of fs is not list then set fs to {{fs}}
    set out to ""
    repeat with f in fs
        set out to out & POSIX path of f & linefeed
    end repeat
    return out
    """
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else []


def dropped_paths(text: str) -> list[str]:
    """Paths from text pasted by dragging files from Finder into the terminal."""
    text = text.strip()
    if not text:
        return []
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    return [str(Path(x).expanduser()) for x in parts]


class FilesScreen(Screen):
    """Ask for all the BPI statement PDFs and the workbook with the Trans sheet."""

    BINDINGS = [
        Binding("s", "add_statements", "Add statements"),
        Binding("w", "choose_workbook", "Choose workbook"),
        Binding("delete,backspace", "remove", "Remove statement"),
        Binding("ctrl+s", "start", "Start"),
        Binding("q", "quit_app", "Quit"),
        # the main app's keys don't apply until the files are loaded
        Binding("f,r,e,slash,l,a,u,i,n,1,2,3,4,5", "noop", show=False),
    ]
    CSS = """
    FilesScreen { padding: 0 2; }
    #f-title { text-style: bold; color: $accent; margin: 1 0 0 0; }
    .f-help { color: $text-muted; }
    .f-step { text-style: bold; margin-top: 1; }
    #f-stmts { height: auto; max-height: 12; }
    #f-wb { padding: 0 1; height: auto; }
    #f-checks { padding: 0 1; height: auto; }
    .f-buttons { height: auto; margin-top: 1; }
    .f-buttons Button { margin-right: 2; }
    #f-drop { margin-top: 1; }
    """

    def __init__(self, ws: Workspace, first_run: bool):
        super().__init__()
        self.ws = ws
        self.first_run = first_run
        self.infos: list = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with VerticalScroll():
            yield Static("Your files", id="f-title")
            yield Static("Add every BPI statement for the period you want to check, and the Paluwagan "
                         "workbook that has the 'Trans' sheet. The app keeps its own copy in the workspace "
                         "folder and never changes your files.", classes="f-help")
            yield Static("Step 1 – BPI statement PDFs (all of them)", classes="f-step")
            yield DataTable(id="f-stmts", cursor_type="row", zebra_stripes=True)
            with Horizontal(classes="f-buttons"):
                yield Button("Add statement PDFs…  (s)", id="f-add", variant="primary")
                yield Button("Remove selected  (Del)", id="f-remove")
            yield Static(f"Step 2 – the workbook with the '{self.ws.sheet}' sheet", classes="f-step")
            yield Static(id="f-wb")
            with Horizontal(classes="f-buttons"):
                yield Button("Choose workbook…  (w)", id="f-wbbtn", variant="primary")
            yield Input(placeholder="…or drag PDFs / the .xlsx from Finder into this box and press Enter",
                        id="f-drop")
            yield Static("Checks", classes="f-step")
            yield Static(id="f-checks")
            with Horizontal(classes="f-buttons"):
                yield Button("Start reconciling  (Ctrl+S)", id="f-start", variant="success")
                yield Button("Quit  (q)", id="f-quit")
        yield Footer()

    def on_mount(self) -> None:
        self.refresh_files()
        if sys.platform != "darwin":
            self.query_one("#f-drop", Input).placeholder = (
                "Type or paste file paths here (PDFs and the .xlsx) and press Enter")

    def action_noop(self) -> None:
        pass

    # ---- display
    def refresh_files(self) -> None:
        self.infos = self.ws.statement_infos()
        t = self.query_one("#f-stmts", DataTable)
        t.clear(columns=True)
        t.add_columns("File", "Period", "Account", "Lines", "Check")
        good = [st for _, st, _ in self.infos if st]
        for p, st, err in self.infos:
            if st is None:
                t.add_row(p.name, "", "", "", Text("⚠ " + err, style="red"))
            else:
                t.add_row(p.name, st.label, st.account, str(len(st.txns)),
                          Text("✓ totals verified", style="green") if not st.problems
                          else Text("⚠ " + st.problems[0], style="red"))
        if not self.infos:
            t.add_row(Text("No statements yet – press s to add them", style="yellow"), "", "", "", "")

        has_st, has_wb = self.ws.has_files()
        wb = self.query_one("#f-wb", Static)
        rows = []
        if has_wb:
            path = self.ws.workbook_path()
            try:
                rows = load_ledger(path, self.ws.sheet)
                dated = [r.date for r in rows if r.date]
                span = f", {min(dated):%b %d, %Y} – {max(dated):%b %d, %Y}" if dated else ""
                wb.update(Text.assemble(("✓ ", "green"), (path.name, "bold"),
                                        f"  –  {len(rows)} rows on '{self.ws.sheet}'{span}"))
            except Exception as e:  # noqa: BLE001
                has_wb = False
                wb.update(Text(f"⚠ {path.name}: {e}", style="red"))
        else:
            wb.update(Text("No workbook yet – press w to choose it", style="yellow"))

        self.query_one("#f-checks", Static).update(self.checks(good, rows))
        start = self.query_one("#f-start", Button)
        start.disabled = not (good and has_wb)
        start.label = ("Start reconciling  (Ctrl+S)" if self.first_run else "Done – reload  (Ctrl+S)")

    def checks(self, good, rows) -> Text:
        out = Text()

        def line(ok: bool | None, msg: str):
            mark, style = {True: ("✓ ", "green"), False: ("⚠ ", "yellow"), None: ("ℹ ", "cyan")}[ok]
            out.append(mark + msg + "\n", style=style)

        if not good:
            line(False, "Add at least one BPI statement.")
            return out
        sts = sorted(good, key=lambda s: s.period_start)
        accts = {s.account for s in sts}
        if len(accts) > 1:
            line(False, "These statements are for different accounts: " + ", ".join(sorted(accts)))
        holes = []
        for a, b in zip(sts, sts[1:]):
            if (b.period_start - a.period_end).days > 1 or a.ending != b.beginning:
                holes.append(f"between {a.label} and {b.label}")
        if holes:
            line(False, "Looks like a statement is missing " + "; ".join(holes) + ".")
        else:
            line(True, f"{len(sts)} statement(s), {sts[0].period_start:%b %d, %Y} – "
                       f"{sts[-1].period_end:%b %d, %Y}, no gaps between them.")
        dated = [r.date for r in rows if r.date]
        if dated:
            first, last = min(dated), max(dated)
            before = sum(1 for d in dated if d < sts[0].period_start)
            after = sum(1 for d in dated if d > sts[-1].period_end)
            if before:
                line(False, f"The sheet starts {first:%b %d, %Y} but the first statement starts "
                            f"{sts[0].period_start:%b %d, %Y}: {before} sheet rows can't be checked. "
                            "Add the earlier statements.")
            if after:
                line(None, f"{after} sheet rows are after {sts[-1].period_end:%b %d, %Y} (up to "
                           f"{last:%b %d, %Y}). Add the next statement when BPI sends it.")
            if not before and not after:
                line(True, "Every sheet row falls inside the statements.")
        return out

    # ---- adding files
    def add_paths(self, paths: list[str]) -> None:
        msgs = []
        for x in paths:
            suf = Path(x).suffix.lower()
            if suf in (".xlsx", ".xlsm"):
                ok, m = self.ws.set_workbook(x)
            elif suf == ".pdf":
                ok, m = self.ws.add_statement(x)
            else:
                ok, m = False, f"{Path(x).name}: not a PDF or .xlsx – skipped"
            msgs.append((ok, m))
        for ok, m in msgs:
            self.notify(m, severity="information" if ok else "error", timeout=10 if ok else 15)
        self.refresh_files()

    @work(thread=True, exclusive=True)
    def _pick(self, kind: str) -> None:
        if sys.platform != "darwin":
            self.app.call_from_thread(self.notify, "Drag the files into the box below, or type their paths.")
            return
        if kind == "pdf":
            paths = pick_files("Choose ALL the BPI statement PDFs (Cmd-click to pick several)",
                               ["com.adobe.pdf"], True)
        else:
            paths = pick_files(f"Choose the Paluwagan workbook (the one with the '{self.ws.sheet}' sheet)",
                               ["org.openxmlformats.spreadsheetml.sheet", "xlsx", "xlsm"], False)
        if paths:
            self.app.call_from_thread(self.add_paths, paths)

    @on(Button.Pressed, "#f-add")
    def action_add_statements(self) -> None:
        self._pick("pdf")

    @on(Button.Pressed, "#f-wbbtn")
    def action_choose_workbook(self) -> None:
        self._pick("xlsx")

    @on(Input.Submitted, "#f-drop")
    def _dropped(self, ev: Input.Submitted) -> None:
        paths = dropped_paths(ev.value)
        ev.input.value = ""
        if paths:
            self.add_paths(paths)

    @on(Button.Pressed, "#f-remove")
    def action_remove(self) -> None:
        if self.focused is self.query_one("#f-drop", Input) and self.query_one("#f-drop", Input).value:
            return
        t = self.query_one("#f-stmts", DataTable)
        if not self.infos or not (0 <= t.cursor_row < len(self.infos)):
            return
        p = self.infos[t.cursor_row][0]
        self.ws.remove_statement(p.name)
        self.notify(f"Removed {p.name} (moved to the workspace's old/ folder)")
        self.refresh_files()

    @on(Button.Pressed, "#f-start")
    def action_start(self) -> None:
        if self.query_one("#f-start", Button).disabled:
            self.notify("Add the statements and the workbook first.", severity="warning")
            return
        self.dismiss(True)

    @on(Button.Pressed, "#f-quit")
    def action_quit_app(self) -> None:
        if self.first_run:
            self.app.exit()
        else:
            self.dismiss(True)


# ======================================================================= app
class PaluwaganApp(App):
    TITLE = "Tugma – Paluwagan reconciler"
    CSS = """
    Screen { background: $surface; }
    #kpis { height: auto; grid-size: 4; grid-gutter: 1 1; padding: 1 1 0 1; }
    .kpi { border: round $primary-darken-1; padding: 0 1; height: auto; min-height: 5; }
    .kpi.bad { border: round $error; }
    .kpi.good { border: round $success; }
    .section { padding: 1 1 0 1; text-style: bold; color: $accent; }
    #dash DataTable { height: auto; max-height: 16; margin: 0 1; }
    #warnings { padding: 0 2; color: $warning; }
    #views { width: 34; border-right: solid $primary-darken-2; }
    #rtable, #stable, #mtable, #atable { height: 1fr; }
    #detail, #mdetail-title { height: auto; max-height: 14; padding: 0 1; border-top: solid $primary-darken-2; }
    #mdetail { height: 1fr; }
    #search-input { margin: 0 1; }
    #search-help { padding: 0 2; color: $text-muted; }
    #form { width: 76; height: auto; border: thick $primary; background: $panel; padding: 1 2; }
    FormModal { align: center middle; }
    #form-title { text-style: bold; margin-bottom: 1; }
    #form-help { color: $text-muted; margin-bottom: 1; }
    #form-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #form-buttons Button { margin-left: 2; }
    """
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("f", "files", "Files"),
        Binding("r", "reload", "Reload files"),
        Binding("e", "export", "Export Excel"),
        Binding("slash", "goto_search", "Search"),
        Binding("l", "link", "Link", show=False),
        Binding("a", "accept", "Accept", show=False),
        Binding("u", "undo", "Unlink/Unignore", show=False),
        Binding("i", "ignore", "Ignore", show=False),
        Binding("n", "note", "Note", show=False),
        Binding("1", "tab('dash')", "Dashboard", show=False),
        Binding("2", "tab('recon')", "Reconcile", show=False),
        Binding("3", "tab('search')", "Search", show=False),
        Binding("4", "tab('members')", "Members", show=False),
        Binding("5", "tab('aliases')", "Names", show=False),
    ]

    VIEWS = [
        ("unm_bank", "Bank – not in sheet"),
        ("unm_sheet", "Sheet – not in bank"),
        ("sugg", "Suggestions to review"),
        ("pass", "Pass-through (in→out)"),
        ("charges", "Bank charges & other"),
        ("matched", "Matched"),
        ("ignored", "Ignored by you"),
    ]

    def __init__(self, ws: Workspace, ask_files: bool = True):
        super().__init__()
        self.ws = ws
        self.ask_files = ask_files
        self.view = "unm_bank"
        self.row_items: list = []      # what each row of #rtable represents
        self.search_items: list = []
        self.alias_items: list = []

    # ------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent(id="tabs", initial="dash"):
            with TabPane("1 Dashboard", id="dash"):
                with VerticalScroll():
                    yield Grid(id="kpis")
                    yield Static("Where the net gap comes from (bank vs. sheet, statement dates only)", classes="section")
                    yield DataTable(id="t-gap", zebra_stripes=True)
                    yield Static("Per statement (bank vs. sheet, same dates)", classes="section")
                    yield DataTable(id="t-stmt", zebra_stripes=True)
                    yield Static("Per month", classes="section")
                    yield DataTable(id="t-month", zebra_stripes=True)
                    yield Static("Checks", classes="section")
                    yield Static(id="warnings")
            with TabPane("2 Reconcile", id="recon"):
                with Horizontal():
                    yield OptionList(id="views")
                    with Vertical():
                        yield DataTable(id="rtable", cursor_type="row", zebra_stripes=True)
                        yield Static(id="detail")
            with TabPane("3 Search", id="search"):
                with Vertical():
                    yield Input(placeholder="e.g.  juan   5000   4000..6000   >20000   2026-03   in   unmatched",
                                id="search-input")
                    yield Static("Words match names, types, notes and IDs. Numbers match amounts. "
                                 "YYYY-MM or YYYY-MM-DD match dates. in/out filter direction. "
                                 "Status words: matched, unmatched, suggested, ignored, linked, pass-through. "
                                 "bank / sheet limit the side.", id="search-help")
                    yield DataTable(id="stable", cursor_type="row", zebra_stripes=True)
            with TabPane("4 Members", id="members"):
                with Vertical():
                    yield DataTable(id="mtable", cursor_type="row", zebra_stripes=True)
                    yield Static(id="mdetail-title")
                    yield DataTable(id="mdetail", cursor_type="row", zebra_stripes=True)
            with TabPane("5 Bank names", id="aliases"):
                with Vertical():
                    yield Static("Names that appear on bank transfers. Press Enter (or l) on a row "
                                 "to tell the app which member it is – matching improves on reload. "
                                 "'learned' = guessed by the app from repeat matches.", classes="section")
                    yield DataTable(id="atable", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        if self.ask_files:
            self.push_screen(FilesScreen(self.ws, first_run=True), lambda _: self.reload())
        else:
            self.reload()

    def action_files(self) -> None:
        self.push_screen(FilesScreen(self.ws, first_run=False), lambda _: self.reload(notify=True))

    # ------------------------------------------------------------- data
    def reload(self, notify: bool = False) -> None:
        try:
            self.r = self.ws.run()
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not load files: {e}", severity="error", timeout=15)
            return
        self.sub_title = f"{self.ws.workbook_path().name}  ·  {len(self.r.statements)} statements"
        self.mb = self.r.match_for_bank()
        self.ml = self.r.match_for_ledger()
        self.sugg_b = {b.id: m for m in self.r.suggestions for b in m.bank}
        self.sugg_l = {l.id: m for m in self.r.suggestions for l in m.ledger}
        self.pass_b = {b.id: m for m in self.r.passthrough for b in m.bank}
        self.build_dashboard()
        self.build_views_list()
        self.build_recon_table()
        self.build_members()
        self.build_aliases()
        self.run_search()
        if notify:
            self.notify("Reloaded and re-matched.")

    def status_bank(self, b: BankTxn) -> str:
        if b.id in self.r.ignored_bank:
            return "ignored"
        if b.id in self.mb:
            return "linked" if self.mb[b.id].method == "manual" else "matched"
        if b.kind in BANK_ONLY_KINDS:
            return "bank charge"
        if b.id in self.r.personal_reasons:
            return "holder's own"
        if b.id in self.pass_b:
            return "pass-through"
        if b.id in self.sugg_b:
            return "suggested"
        return "unmatched"

    def status_ledger(self, l: LedgerEntry) -> str:
        if l.id in self.r.ignored_ledger:
            return "ignored"
        if l.id in self.ml:
            return "linked" if self.ml[l.id].method == "manual" else "matched"
        cov = self.r.coverage
        if l.date is None or not cov or not (cov[0] <= l.date <= cov[1]):
            return "no statement"
        if l.type.lower() == "transfer charges":
            return "bank charge"
        if l.id in self.sugg_l:
            return "suggested"
        return "unmatched"

    # ------------------------------------------------------------- dashboard
    def build_dashboard(self) -> None:
        r = self.r
        grid = self.query_one("#kpis", Grid)
        grid.remove_children()
        st = r.statements
        bank_in = sum((s.total_credit for s in st), ZERO)
        bank_out = sum((s.total_debit for s in st), ZERO)
        s_in = sum((l.deposit for l in r.ledger_scope), ZERO)
        s_out = sum((l.withdrawal for l in r.ledger_scope), ZERO)
        n_bank = len([b for b in r.bank_all if b.kind not in BANK_ONLY_KINDS])
        n_bank_ok = len([b for b in r.bank_all if b.id in self.mb])
        n_led_ok = len([l for l in r.ledger_scope if l.id in self.ml])
        ub = sum((b.amount for b in r.unmatched_bank), ZERO)
        ul = sum((l.amount for l in r.unmatched_ledger), ZERO)
        charges = sum((b.debit - b.credit for b in r.bank_only), ZERO)
        logged_charges = sum((l.withdrawal for l in r.ledger_all if l.type.lower() == "transfer charges"), ZERO)
        probs = sum(len(s.problems) for s in st)
        cov = f"{r.coverage[0]:%b %d} – {r.coverage[1]:%b %d, %Y}" if r.coverage else "–"

        def tile(title, value, sub="", cls=""):
            return Static(Text.assemble((title + "\n", "dim"), (value + "\n", "bold"), (sub, "dim")),
                          classes=f"kpi {cls}")
        grid.mount(
            tile("Statements", f"{len(st)} loaded", f"{cov}\n" + ("totals verified ✓" if not probs else f"{probs} problem(s)"),
                 "good" if not probs else "bad"),
            tile("Bank balance", peso(st[-1].ending) if st else "–", f"opening {peso(st[0].beginning)}" if st else ""),
            tile("Net change: bank vs sheet", peso((bank_in - bank_out) - (s_in - s_out), sign=True),
                 f"bank {peso(bank_in - bank_out, True)}\nsheet {peso(s_in - s_out, True)}",
                 "bad" if abs((bank_in - bank_out) - (s_in - s_out)) >= 1 else "good"),
            tile("Matched", f"{n_led_ok}/{len(r.ledger_scope)} sheet rows",
                 f"{n_bank_ok}/{n_bank} bank lines"),
            tile("Bank – not in sheet", peso(ub), f"{len(r.unmatched_bank)} lines", "bad" if ub else "good"),
            tile("Sheet – not in bank", peso(ul), f"{len(r.unmatched_ledger)} rows", "bad" if ul else "good"),
            tile("Pass-through", f"{len(r.passthrough)} pairs",
                 peso(sum((m.bank[0].amount for m in r.passthrough), ZERO)) + " in & straight out"),
            tile("Bank charges & other", peso(charges),
                 f"fees, merchant, interest/tax\nsheet logs {peso(logged_charges)} in fees", "bad" if charges - logged_charges >= 1 else ""),
        )

        t = self.query_one("#t-gap", DataTable)
        t.clear(columns=True)
        t.add_columns("Item", "Amount")
        gb = gap_breakdown(r)
        for i, (k, v) in enumerate(gb):
            bold = i < 2 or i == len(gb) - 1
            t.add_row(Text(k, style="bold" if bold else ""),
                      Text(peso(v, sign=not bold or i == len(gb) - 1).rjust(16),
                           style="bold" if bold else ("red" if v < 0 else "green")))

        t = self.query_one("#t-stmt", DataTable)
        t.clear(columns=True)
        t.add_columns("Statement", "Opening", "Bank in", "Sheet in", "In gap", "Bank out",
                      "Sheet out", "Out gap", "Closing", "Check")
        for x in statement_summary(r):
            t.add_row(x["statement"], peso(x["opening"]), peso(x["bank_in"]), peso(x["sheet_in"]),
                      gap_text(x["bank_in"] - x["sheet_in"]), peso(x["bank_out"]), peso(x["sheet_out"]),
                      gap_text(x["bank_out"] - x["sheet_out"]), peso(x["closing"]),
                      Text("✓ verified", style="green") if not x["problems"] else Text("⚠ " + x["problems"][0], style="red"))

        t = self.query_one("#t-month", DataTable)
        t.clear(columns=True)
        t.add_columns("Month", "Bank in", "Sheet in", "In gap", "Bank out", "Sheet out", "Out gap",
                      "Unmatched bank", "Unmatched sheet", "")
        rows = [x for x in monthly_summary(r)]
        mx = max([abs(x["unm_bank_in"] + x["unm_bank_out"]) + abs(x["unm_sheet_in"] + x["unm_sheet_out"])
                  for x in rows] + [Decimal(1)])
        for x in rows:
            ub_ = x["unm_bank_in"] + x["unm_bank_out"]
            us_ = x["unm_sheet_in"] + x["unm_sheet_out"]
            bar = Text("█" * int(16 * ub_ / mx), style="red") + Text("█" * int(16 * us_ / mx), style="yellow")
            t.add_row(x["month"], peso(x["bank_in"]), peso(x["sheet_in"]), gap_text(x["bank_in"] - x["sheet_in"]),
                      peso(x["bank_out"]), peso(x["sheet_out"]), gap_text(x["bank_out"] - x["sheet_out"]),
                      peso(ub_), peso(us_), bar)

        w = []
        for s in st:
            for p in s.problems:
                w.append(f"⚠ {s.file}: {p}")
        if not w:
            w.append("✓ Every statement re-adds to BPI's printed totals and balances chain from one statement to the next.")
        if r.coverage:
            before = [l for l in r.ledger_all if l.date and l.date < r.coverage[0]]
            after = [l for l in r.ledger_all if l.date and l.date > r.coverage[1]]
            if before or after:
                w.append(f"ℹ {len(before)} sheet rows before {r.coverage[0]:%b %d} and {len(after)} after "
                         f"{r.coverage[1]:%b %d} have no statement yet – add those PDFs to check them.")
        undated = [l for l in r.ledger_all if l.date is None]
        if undated:
            w.append("ℹ Rows without a usable date: " + ", ".join(f"{l.id} ({l.type})" for l in undated))
        w.append("Legend: red bar = bank money not in the sheet, yellow bar = sheet rows not in the bank.")
        self.query_one("#warnings", Static).update("\n".join(w))

    # ------------------------------------------------------------- reconcile
    def view_items(self, key: str) -> list:
        r = self.r
        if key == "unm_bank":
            return sorted(r.unmatched_bank, key=lambda b: (b.date, b.id))
        if key == "unm_sheet":
            return sorted(r.unmatched_ledger, key=lambda l: (l.date, l.row))
        if key == "sugg":
            return r.suggestions
        if key == "pass":
            return r.passthrough
        if key == "charges":
            return r.bank_only
        if key == "matched":
            return r.matches
        if key == "ignored":
            bmap = {b.id: b for b in r.bank_all}
            lmap = {l.id: l for l in r.ledger_all}
            return [bmap[i] for i in r.ignored_bank if i in bmap] + [lmap[i] for i in r.ignored_ledger if i in lmap]
        return []

    def build_views_list(self) -> None:
        ol = self.query_one("#views", OptionList)
        hi = ol.highlighted
        ol.clear_options()
        for key, label in self.VIEWS:
            items = self.view_items(key)
            n = len(items)
            if key == "charges":
                amt = sum((x.debit - x.credit for x in items), ZERO)
            elif key == "unm_bank":
                amt = sum((x.amount for x in items), ZERO)
            elif key == "unm_sheet":
                amt = sum((x.amount for x in items), ZERO)
            else:
                amt = None
            txt = Text(f"{label}\n", style="bold") + Text(f"  {n} item(s)" + (f" · {peso(amt)}" if amt is not None else ""),
                                                          style="dim")
            ol.add_option(Option(txt, id=key))
        ol.highlighted = hi if hi is not None else 0

    @on(OptionList.OptionHighlighted, "#views")
    def _view_changed(self, ev: OptionList.OptionHighlighted) -> None:
        self.view = ev.option.id
        self.build_recon_table()

    def _bank_cells(self, b: BankTxn):
        return (b.id, ddate(b.date), "bank", b.description, b.counterparty,
                peso(b.credit) if b.credit else "", peso(b.debit) if b.debit else "")

    def _led_cells(self, l: LedgerEntry):
        return (l.id, ddate(l.date) or l.date_raw, "sheet", l.type, l.member,
                peso(l.deposit) if l.deposit else "", peso(l.withdrawal) if l.withdrawal else "")

    def build_recon_table(self) -> None:
        t = self.query_one("#rtable", DataTable)
        cur = t.cursor_row
        t.clear(columns=True)
        t.add_columns("ID", "Date", "Side", "Description / Type", "Name", "In", "Out", "Note")
        self.row_items = []
        notes = self.ws.state.notes
        items = self.view_items(self.view)
        for it in items:
            if isinstance(it, Match):
                gid = len(self.row_items)
                first = True
                for b in it.bank:
                    t.add_row(*self._bank_cells(b), Text(it.reason if first else "", style="dim"))
                    self.row_items.append(it)
                    first = False
                for l in it.ledger:
                    t.add_row(*self._led_cells(l), Text(it.reason if first else "", style="dim"))
                    self.row_items.append(it)
                    first = False
                if self.view != "matched" or len(items) < 400:
                    t.add_row("", "", "", "", "", "", "", "")
                    self.row_items.append(None)
            elif isinstance(it, BankTxn):
                t.add_row(*self._bank_cells(it), notes.get(it.id, self.r.ignored_bank.get(it.id, "")))
                self.row_items.append(it)
            else:
                t.add_row(*self._led_cells(it), notes.get(it.id, self.r.ignored_ledger.get(it.id, it.note)))
                self.row_items.append(it)
        if self.row_items:
            t.move_cursor(row=min(cur, len(self.row_items) - 1))
        self.update_detail()

    def current_item(self):
        t = self.query_one("#rtable", DataTable)
        if not self.row_items or t.cursor_row < 0 or t.cursor_row >= len(self.row_items):
            return None
        return self.row_items[t.cursor_row]

    def current_row_obj(self):
        """The bank/ledger object on the highlighted row (even inside a match group)."""
        t = self.query_one("#rtable", DataTable)
        it = self.current_item()
        if isinstance(it, Match):
            rid = str(t.get_row_at(t.cursor_row)[0])
            for x in it.bank + it.ledger:
                if x.id == rid:
                    return x
        return it

    @on(DataTable.RowHighlighted, "#rtable")
    def _row_hl(self) -> None:
        self.update_detail()

    def candidates(self, x, n=8):
        """Nearby opposite-side rows with similar amounts."""
        if isinstance(x, BankTxn):
            pool = [l for l in self.r.ledger_all if l.date and l.direction == x.direction]
            when = x.date
        else:
            pool = [b for b in self.r.bank_all if b.direction == x.direction and b.kind not in BANK_ONLY_KINDS]
            when = x.date
        if when is None:
            return []
        out = []
        for y in pool:
            gap = abs((y.date - when).days)
            if gap > 31:
                continue
            diff = abs(y.amount - x.amount)
            if diff > max(x.amount * Decimal("0.25"), Decimal(10)):
                continue
            st = self.status_bank(y) if isinstance(y, BankTxn) else self.status_ledger(y)
            free = st in ("unmatched", "suggested", "pass-through")
            out.append(((0 if free else 100) + float(diff / max(x.amount, Decimal(1))) * 40 + gap, y))
        out.sort(key=lambda z: z[0])
        return [y for _, y in out[:n]]

    def describe(self, y) -> Text:
        if isinstance(y, BankTxn):
            st = self.status_bank(y)
            return Text.assemble(f"  {y.id:<13} {ddate(y.date)}  {peso(y.amount):>13}  ",
                                 (f"{st:<12}", STATUS_STYLE.get(st, "")), f" {y.description} {y.counterparty}")
        st = self.status_ledger(y)
        return Text.assemble(f"  {y.id:<13} {ddate(y.date) or y.date_raw}  {peso(y.amount):>13}  ",
                             (f"{st:<12}", STATUS_STYLE.get(st, "")), f" {y.type} · {y.member}")

    def update_detail(self) -> None:
        det = self.query_one("#detail", Static)
        x = self.current_row_obj()
        it = self.current_item()
        hints = {
            "unm_bank": "l link to sheet row(s) · i ignore · n note",
            "unm_sheet": "l link to bank line(s) · i ignore · n note",
            "sugg": "a accept this suggestion · l link differently",
            "pass": "these came in and went out again – l to link to sheet rows if they belong there",
            "charges": "fees, interest, tax, merchant payments – not expected in the sheet (n note)",
            "matched": "u unlink (only for links you made) · n note",
            "ignored": "u un-ignore",
        }
        if x is None:
            det.update(Text(hints.get(self.view, ""), style="dim"))
            return
        lines = [Text.assemble(("Keys: ", "bold"), hints.get(self.view, ""))]
        if isinstance(x, BankTxn):
            lines.append(Text(f"{x.id}  {ddate(x.date)}  {x.description}  {x.details}  "
                              f"{'IN' if x.credit else 'OUT'} {peso(x.amount)}  · balance after {peso(x.balance)} · {x.statement}"))
        else:
            lines.append(Text(f"Sheet row {x.row}  {ddate(x.date) or x.date_raw}  {x.type}  {x.member}  "
                              f"{'IN' if x.deposit else 'OUT'} {peso(x.amount)}  · checked={'yes' if x.checked else 'no'}"
                              + (f"  · sheet note: {x.note}" if x.note else "")))
        if self.ws.state.notes.get(x.id):
            lines.append(Text(f"Your note: {self.ws.state.notes[x.id]}", style="italic cyan"))
        if isinstance(it, Match) and it.method != "pass-through":
            lines.append(Text(f"{it.method}: {it.reason}  (difference {peso(it.diff, True)})", style="green"))
        elif self.view in ("unm_bank", "unm_sheet", "pass", "sugg"):
            c = self.candidates(x)
            lines.append(Text("Closest candidates (±31 days, similar amount):" if c else
                              "No similar amounts within a month on the other side.", style="bold"))
            lines += [self.describe(y) for y in c]
        out = Text()
        for i, ln in enumerate(lines):
            out += ln + (Text("\n") if i < len(lines) - 1 else Text())
        det.update(out)

    # ------------------------------------------------------------- actions
    def action_tab(self, tab: str) -> None:
        self.query_one("#tabs", TabbedContent).active = tab

    def action_goto_search(self) -> None:
        self.action_tab("search")
        self.query_one("#search-input", Input).focus()

    def action_reload(self) -> None:
        self.reload(notify=True)

    def _active(self) -> str:
        return self.query_one("#tabs", TabbedContent).active

    def _selected_any(self):
        tab = self._active()
        if tab == "recon":
            return self.current_row_obj()
        if tab == "search":
            t = self.query_one("#stable", DataTable)
            if self.search_items and 0 <= t.cursor_row < len(self.search_items):
                return self.search_items[t.cursor_row]
        if tab == "members":
            t = self.query_one("#mdetail", DataTable)
            if getattr(self, "mdetail_items", None) and 0 <= t.cursor_row < len(self.mdetail_items):
                return self.mdetail_items[t.cursor_row]
        return None

    def action_link(self) -> None:
        if self._active() == "aliases":
            return self.action_alias()
        x = self._selected_any()
        if x is None:
            return
        it = self.current_item() if self._active() == "recon" else None
        if isinstance(x, BankTxn):
            pre = [l.id for l in it.ledger] if isinstance(it, Match) and it.ledger else \
                [c.id for c in self.candidates(x, 1)]
            help_ = (f"{x.id} · {ddate(x.date)} · {peso(x.amount)} {x.counterparty}\n"
                     "Enter the sheet row(s) this bank line covers, e.g. R120 or R120, R121. "
                     "You can add more bank lines too (B… ids).")
        else:
            pre = [b.id for b in it.bank] if isinstance(it, Match) else [c.id for c in self.candidates(x, 1)]
            help_ = (f"Sheet row {x.row} · {x.member} · {peso(x.amount)}\n"
                     "Enter the bank line ID(s) for this row, e.g. B260208-045. You can add more sheet rows (R…).")
        ids = [x.id] + [p for p in pre if p != x.id]

        def done(vals):
            if not vals:
                return
            raw = [v.strip().upper() for v in re.split(r"[,\s]+", vals[0]) if v.strip()]
            bmap = {b.id: b for b in self.r.bank_all}
            lmap = {l.id: l for l in self.r.ledger_all}
            bids = [i for i in raw if i in bmap]
            lids = [i for i in raw if i in lmap]
            bad = [i for i in raw if i not in bmap and i not in lmap]
            if bad:
                self.notify(f"Unknown ID(s): {', '.join(bad)}", severity="error")
                return
            if not bids or not lids:
                self.notify("A link needs at least one bank line (B…) and one sheet row (R…).", severity="error")
                return
            tb = sum((bmap[i].amount for i in bids), ZERO)
            tl = sum((lmap[i].amount for i in lids), ZERO)
            self.ws.link(bids, lids, vals[1])
            self.reload()
            msg = f"Linked {len(bids)} bank ↔ {len(lids)} sheet."
            if tb != tl:
                msg += f" Note: amounts differ by {peso(tb - tl, True)}."
            self.notify(msg, severity="warning" if tb != tl else "information")
        self.push_screen(FormModal("Link bank ↔ sheet", [("IDs to link together", ", ".join(ids)),
                                                         ("Note (optional)", "")], help_), done)

    def action_accept(self) -> None:
        it = self.current_item() if self._active() == "recon" else None
        if not isinstance(it, Match) or self.view not in ("sugg", "pass"):
            return
        if not it.ledger:
            self.notify("Pass-through pairs have no sheet rows – use l to link them to sheet rows.")
            return
        self.ws.link([b.id for b in it.bank], [l.id for l in it.ledger], f"accepted suggestion: {it.reason}")
        self.reload()
        self.notify("Suggestion accepted.")

    def action_undo(self) -> None:
        x = self._selected_any()
        if x is None:
            return
        if x.id in self.r.ignored_bank or x.id in self.r.ignored_ledger:
            self.ws.unignore(x.id)
            self.reload()
            self.notify(f"{x.id} is back in the lists.")
        elif self.ws.unlink(x.id):
            self.reload()
            self.notify("Link removed.")
        else:
            self.notify("Only links you made yourself can be removed (automatic matches re-run on reload).")

    def action_ignore(self) -> None:
        x = self._selected_any()
        if x is None:
            return

        def done(vals):
            if vals is None:
                return
            if not vals[0].strip():
                self.notify("Please give a reason so others can see why.", severity="error")
                return
            self.ws.ignore(x.id, vals[0])
            self.reload()
        self.push_screen(FormModal(f"Ignore {x.id}", [("Reason", "")],
                                   "Removes it from the 'not in sheet/bank' lists. Kept in 'Ignored by you' and in the export."),
                         done)

    def action_note(self) -> None:
        x = self._selected_any()
        if x is None:
            return

        def done(vals):
            if vals is None:
                return
            self.ws.set_note(x.id, vals[0])
            self.reload()
        self.push_screen(FormModal(f"Note for {x.id}", [("Note", self.ws.state.notes.get(x.id, ""))]), done)

    def action_export(self) -> None:
        name = f"Reconciliation {datetime.now():%Y-%m-%d %H%M}.xlsx"
        path = export(self.r, self.ws.folder / name, self.ws.state.notes)
        self.notify(f"Saved {path.name} in {self.ws.folder}", timeout=8)
        open_path(path)

    # ------------------------------------------------------------- search
    @on(Input.Changed, "#search-input")
    def _search_changed(self) -> None:
        self.run_search()

    def run_search(self) -> None:
        q = self.query_one("#search-input", Input).value.strip().lower()
        t = self.query_one("#stable", DataTable)
        t.clear(columns=True)
        t.add_columns("ID", "Date", "Side", "Description / Type", "Name", "In", "Out", "Status", "Note")
        self.search_items = []
        if not q:
            return
        toks = q.split()
        words, nums, ranges, gts, lts, dates = [], [], [], [], [], []
        side = direction = None
        statuses = set()
        for tk in toks:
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
            elif tk in STATUS_STYLE or tk in ("unmatched", "pass-through", "charge"):
                statuses.add("bank charge" if tk == "charge" else tk)
            else:
                words.append(tk)

        notes = self.ws.state.notes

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
            ds = ddate(x.date)
            if dates and not any(ds.startswith(d) for d in dates):
                return False
            return all(w in hay for w in words)

        for b in self.r.bank_all:
            st = self.status_bank(b)
            hay = f"{b.id} {b.description} {b.details} {b.counterparty} {notes.get(b.id, '')}".lower()
            if b.id in self.mb:
                hay += " " + " ".join(l.member for l in self.mb[b.id].ledger).lower()
            if ok(b, st, hay):
                self.search_items.append(b)
                t.add_row(*self._bank_cells(b), Text(st, style=STATUS_STYLE.get(st, "")), notes.get(b.id, ""))
        for l in self.r.ledger_all:
            st = self.status_ledger(l)
            hay = f"{l.id} {l.type} {l.member} {l.note} {l.admin} {notes.get(l.id, '')}".lower()
            if ok(l, st, hay):
                self.search_items.append(l)
                t.add_row(*self._led_cells(l), Text(st, style=STATUS_STYLE.get(st, "")), notes.get(l.id, l.note))
        tot_in = sum((x.amount for x in self.search_items if x.direction == "in"), ZERO)
        tot_out = sum((x.amount for x in self.search_items if x.direction == "out"), ZERO)
        if self.search_items:
            t.add_row("", "", "", Text(f"{len(self.search_items)} result(s)", style="bold"), "",
                      Text(peso(tot_in), style="bold"), Text(peso(tot_out), style="bold"), "", "")

    # ------------------------------------------------------------- members
    def build_members(self) -> None:
        t = self.query_one("#mtable", DataTable)
        cur = t.cursor_row
        t.clear(columns=True)
        t.add_columns("Member (as in sheet)", "Rows", "Sheet in", "Sheet out", "Matched", "Unmatched",
                      "Unmatched ₱", "Bank names")
        self.member_rows = member_summary(self.r)
        for x in self.member_rows:
            t.add_row(x["member"], x["rows"], peso(x["in"]), peso(x["out"]), x["matched"],
                      Text(str(x["unmatched"]), style="red" if x["unmatched"] else "green"),
                      Text(peso(x["unmatched_amt"]), style="red" if x["unmatched_amt"] else "green"),
                      x["bank_names"])
        if self.member_rows:
            t.move_cursor(row=min(max(cur, 0), len(self.member_rows) - 1))
        self.build_member_detail()

    @on(DataTable.RowHighlighted, "#mtable")
    def _mem_hl(self) -> None:
        self.build_member_detail()

    def build_member_detail(self) -> None:
        t = self.query_one("#mtable", DataTable)
        d = self.query_one("#mdetail", DataTable)
        d.clear(columns=True)
        d.add_columns("Sheet row", "Date", "Type", "In", "Out", "Status", "Bank line(s)")
        self.mdetail_items = []
        if not self.member_rows or t.cursor_row < 0:
            return
        mem = self.member_rows[min(t.cursor_row, len(self.member_rows) - 1)]["member"]
        rows = [l for l in self.r.ledger_all if (l.member or "(blank)") == mem]
        self.query_one("#mdetail-title", Static).update(
            Text(f"{mem}: all {len(rows)} sheet rows (incl. dates with no statement yet) – l link · i ignore · n note",
                 style="bold"))
        for l in sorted(rows, key=lambda l: (l.date or date.min, l.row)):
            st = self.status_ledger(l)
            bl = ", ".join(f"{b.id} {ddate(b.date)} {peso(b.amount)}" for b in self.ml[l.id].bank) if l.id in self.ml else ""
            d.add_row(l.id, ddate(l.date) or l.date_raw, l.type, peso(l.deposit) if l.deposit else "",
                      peso(l.withdrawal) if l.withdrawal else "", Text(st, style=STATUS_STYLE.get(st, "")), bl)
            self.mdetail_items.append(l)

    # ------------------------------------------------------------- aliases
    def build_aliases(self) -> None:
        t = self.query_one("#atable", DataTable)
        cur = t.cursor_row
        t.clear(columns=True)
        t.add_columns("Name on bank transfer", "In/Out", "Lines", "Total", "Member", "Source")
        agg: dict[str, list] = defaultdict(lambda: [Counter(), 0, ZERO])
        for b in self.r.bank_all:
            if b.counterparty:
                a = agg[b.counterparty.upper()]
                a[0][b.direction] += 1
                a[1] += 1
                a[2] += b.amount
        self.alias_items = sorted(agg)
        user, learned = self.ws.state.aliases, self.r.learned_aliases
        for name in self.alias_items:
            c, n, tot = agg[name]
            if name in user:
                mem, src = user[name], Text("you", style="green")
            elif name in learned:
                mem, src = learned[name], Text("learned", style="yellow")
            else:
                mem, src = "", Text("–", style="dim")
            t.add_row(name, "/".join(k for k in ("in", "out") if c[k]), n, peso(tot), mem, src)
        if self.alias_items:
            t.move_cursor(row=min(max(cur, 0), len(self.alias_items) - 1))

    @on(DataTable.RowSelected, "#atable")
    def _alias_selected(self) -> None:
        self.action_alias()

    def action_alias(self) -> None:
        t = self.query_one("#atable", DataTable)
        if not self.alias_items or t.cursor_row < 0:
            return
        name = self.alias_items[t.cursor_row]
        cur = self.ws.state.aliases.get(name) or self.r.learned_aliases.get(name, "")
        members = sorted({l.member for l in self.r.ledger_all if l.member})

        def done(vals):
            if vals is None:
                return
            self.ws.set_alias(name, vals[0])
            self.reload()
            self.notify(f"{name} → {vals[0] or '(cleared)'}")
        self.push_screen(FormModal(f"Who is {name}?", [("Member name exactly as in the sheet (blank to clear)", cur)],
                                   "Members: " + ", ".join(members[:60]) + (" …" if len(members) > 60 else "")), done)


def run_tui(ws: Workspace, ask_files: bool = True) -> None:
    PaluwaganApp(ws, ask_files).run()
