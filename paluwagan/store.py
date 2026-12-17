"""Workspace: where the files live and what the user has decided.

A workspace is one folder:
    <folder>/
        statements/   BPI statement PDFs (any file name)
        *.xlsx        the Paluwagan workbook (the one chosen in the app, else the newest)
        old/          files the user replaced or removed in the app (never deleted)
        backups/      one folder per "start over" (files + decisions), restorable
        recon_state.json   created by the app: your links, ignores, aliases, notes
        tugma.db      the coop's records (members, savings, loans, transactions), imported
                      once from the workbook; from then on the ledger comes from here

The app only ever copies the user's files in; the originals are not touched.
"""
from __future__ import annotations

import json
import shutil
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .bank import Statement, file_fingerprint, load_statements, parse_statement
from .db import DB_FILE, CoopDB, day, dec
from .ledger import LedgerEntry, load_ledger
from .recon import Result, Settings, reconcile

STATE_FILE = "recon_state.json"


@dataclass
class State:
    aliases: dict[str, str] = field(default_factory=dict)      # BANK NAME -> member
    links: list[dict] = field(default_factory=list)            # {bank:[ids], ledger:[ids], note}
    ignored_bank: dict[str, str] = field(default_factory=dict)   # id -> reason
    ignored_ledger: dict[str, str] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)          # any id -> note
    settings: dict = field(default_factory=dict)
    workbook: str = ""        # file name (inside the workspace) chosen in the app
    # pairings the user said are NOT a match: {"bank":[ids], "ledger":[ids], "at"}
    rejected: list[dict] = field(default_factory=list)
    # date ranges BPI can't provide a statement for: {"start","end" (ISO), "reason"}
    unavailable: list[dict] = field(default_factory=list)
    # bank lines that are the account holder's own money, not paluwagan: id -> reason
    personal_bank: dict[str, str] = field(default_factory=dict)
    # bank names (FROM:/TO:) that are the account holder themself
    holder_names: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "State":
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            return cls(**{k: d.get(k, v) for k, v in cls().__dict__.items()})
        return cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.__dict__, indent=2, ensure_ascii=False), encoding="utf-8")


def ledger_from_db(db: CoopDB) -> list[LedgerEntry]:
    """The coop's transactions in the shape the matching engine reads (ids stay R<row> / T<n>)."""
    out = []
    for t in db.transactions():
        dep, wd = dec(t["amount_in"]), dec(t["amount_out"])
        if not dep and not wd:
            continue
        out.append(LedgerEntry(id=t["id"], row=t["source_row"] or 0, date=day(t["date"]), date_raw=t["date_raw"],
                               type=t["type"], member=t["member"], admin=t["admin"], deposit=dep, withdrawal=wd,
                               sheet_balance=None, checked=bool(t["checked"]), note=t["note"]))
    return out


class Workspace:
    def __init__(self, folder: str | Path, workbook: str | Path | None = None,
                 statements: list[str | Path] | None = None, sheet: str = "Trans"):
        self.folder = Path(folder).expanduser().resolve()
        self.sheet = sheet
        self._workbook = Path(workbook) if workbook else None
        self._statements = [Path(p) for p in statements] if statements else None
        self.state_path = self.folder / STATE_FILE
        self.db_path = self.folder / DB_FILE
        self.state = State.load(self.state_path)
        self.result: Result | None = None
        self.loaded_at: datetime | None = None

    # ---- the coop database
    def has_db(self) -> bool:
        if not self.db_path.is_file():
            return False
        db = CoopDB(self.db_path)
        try:
            return not db.is_empty()
        finally:
            db.close()

    def db(self) -> CoopDB:
        """Open the coop database (the caller closes it). An older one is backed up, then upgraded."""
        self.folder.mkdir(parents=True, exist_ok=True)
        db = CoopDB(self.db_path)
        if db.needs_upgrade() and not db.is_empty():
            db.close()
            d = self._backup_dir("before upgrading the coop records")
            shutil.copy2(self.db_path, d / DB_FILE)
            db = CoopDB(self.db_path)
            db.upgrade()
        return db

    def uses_db(self) -> bool:
        """True once the workbook has been imported (and no workbook was forced on the command line)."""
        return not self._workbook and self.has_db()

    def ledger_label(self) -> str:
        if self.uses_db():
            db = self.db()
            try:
                src = db.meta("imported_from", "")
            finally:
                db.close()
            return "Coop records" + (f" (imported from {src})" if src else "")
        return self.workbook_path().name

    def load_ledger(self) -> list[LedgerEntry]:
        if self.uses_db():
            db = self.db()
            try:
                return ledger_from_db(db)
            finally:
                db.close()
        return load_ledger(self.workbook_path(), self.sheet)

    def checks(self, r: Result) -> dict:
        """Savings and loans compared with the ledger and the bank (from the database once imported)."""
        if self.uses_db():
            from .crosscheck import run_checks_db
            db = self.db()
            try:
                return run_checks_db(r, db)
            finally:
                db.close()
        from .crosscheck import run_checks
        try:
            return run_checks(r, self.workbook_path())
        except FileNotFoundError:
            return {"savings": None, "loans": None}

    def import_preview(self, workbook: str | Path | None = None):
        from .importer import read_workbook
        return read_workbook(Path(workbook) if workbook else self.workbook_path(), self.sheet)

    def app_changes(self) -> int:
        if not self.has_db():
            return 0
        db = self.db()
        try:
            return db.app_changes()
        finally:
            db.close()

    def import_workbook(self, workbook: str | Path | None = None, user: str = "Tugma",
                        discard_changes: bool = False) -> tuple[Path, Path | None]:
        """Import the workbook into tugma.db. An existing database is moved into backups/ first.
        Refused once changes were made in the app, unless discard_changes (they stay in the backup)."""
        from .importer import apply
        n = self.app_changes()
        if n and not discard_changes:
            raise PermissionError(f"{n} change(s) were made in the app since the import. Importing again would "
                                  "replace them, so it's locked.")
        plan = self.import_preview(workbook)
        moved: list[Path] = []

        def backup(p: Path) -> None:
            d = self._backup_dir("before importing again")
            shutil.move(str(p), d / p.name)
            moved.append(d)
        dbp = apply(plan, self.folder, backup, user)
        self.result = None
        return dbp, moved[0] if moved else None

    # ---- files
    def workbook_path(self) -> Path:
        if self._workbook:
            return self._workbook
        if self.state.workbook and (self.folder / self.state.workbook).is_file():
            return self.folder / self.state.workbook
        xs = [p for p in self.folder.glob("*.xlsx") if not p.name.startswith(("~$", "Reconciliation", "Paluwagan search"))]
        if not xs:
            raise FileNotFoundError(f"No .xlsx workbook found in {self.folder}")
        return max(xs, key=lambda p: p.stat().st_mtime)

    def statement_paths(self) -> list[Path]:
        if self._statements:
            return self._statements
        d = self.folder / "statements"
        src = d if d.is_dir() else self.folder
        xs = sorted(p for p in src.iterdir() if p.is_file() and p.suffix.lower() == ".pdf") if src.is_dir() else []
        if not xs:
            raise FileNotFoundError(f"No statement PDFs found in {src}")
        return xs

    def has_files(self) -> tuple[bool, bool]:
        """(statements present, a ledger present: the coop database, else the workbook)"""
        out = []
        for f in (self.statement_paths, self.workbook_path):
            try:
                f()
                out.append(True)
            except FileNotFoundError:
                out.append(False)
        if not out[1] and not self._workbook:
            out[1] = self.has_db()
        return out[0], out[1]

    # ---- adding / removing files (copies only; replaced files go to old/)
    def _set_aside(self, p: Path) -> None:
        old = self.folder / "old"
        old.mkdir(exist_ok=True)
        dest = old / p.name
        if dest.exists():
            dest = old / f"{p.stem} ({datetime.now():%Y-%m-%d %H%M%S}){p.suffix}"
        shutil.move(str(p), dest)

    def add_statement(self, src: str | Path) -> tuple[bool, str]:
        """Check that src is a BPI statement and copy it into statements/."""
        src = Path(src).expanduser()
        if src.suffix.lower() != ".pdf" or not src.is_file():
            return False, f"{src.name}: not a PDF file"
        try:
            st = parse_statement(src)
        except ValueError as e:
            return False, f"{src.name}: this isn't a BPI savings statement ({e})".replace(f"({src.name}: ", "(")
        except Exception:  # noqa: BLE001
            return False, f"{src.name}: can't open this PDF – it may be damaged or password-protected"
        d = self.folder / "statements"
        d.mkdir(parents=True, exist_ok=True)
        for p in self.statement_paths() if self.has_files()[0] else []:
            if p.resolve() == src.resolve():
                return True, f"{src.name}: already added"
            try:
                o = parse_statement(p)
            except Exception:  # noqa: BLE001
                continue
            if (o.account, o.period_start, o.period_end) == (st.account, st.period_start, st.period_end):
                return True, f"{src.name}: already added ({st.label}, as {p.name})"
        dest = d / src.name
        if dest.exists():   # same name, different statement
            dest = d / f"{src.stem} {st.period_start:%Y%m%d}{src.suffix}"
        shutil.copy2(src, dest)
        msg = f"Added {st.label} ({len(st.txns)} lines)"
        if st.problems:
            msg += " – but it doesn't re-add to BPI's totals, check it on the dashboard"
        return True, msg

    def remove_statement(self, name: str) -> None:
        p = self.folder / "statements" / name
        if p.is_file():
            self._set_aside(p)

    def check_workbook(self, src: str | Path) -> tuple[bool, str]:
        src = Path(src).expanduser()
        if src.suffix.lower() not in (".xlsx", ".xlsm") or not src.is_file():
            return False, f"{src.name}: not an Excel .xlsx file"
        try:
            import openpyxl
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                wb = openpyxl.load_workbook(src, read_only=True)
            names = wb.sheetnames
            wb.close()
        except Exception as e:  # noqa: BLE001
            return False, f"{src.name}: can't open it ({e})"
        if self.sheet not in names:
            return False, (f"{src.name} has no '{self.sheet}' sheet "
                           f"(it has: {', '.join(names)}). Choose the Paluwagan workbook.")
        rows = load_ledger(src, self.sheet)
        if not rows:
            return False, f"{src.name}: the '{self.sheet}' sheet has no deposit/withdrawal rows"
        return True, f"{len(rows)} rows on '{self.sheet}'"

    def set_workbook(self, src: str | Path) -> tuple[bool, str]:
        src = Path(src).expanduser()
        ok, msg = self.check_workbook(src)
        if not ok:
            return ok, msg
        self.folder.mkdir(parents=True, exist_ok=True)
        dest = self.folder / src.name
        if dest.resolve() != src.resolve():
            if dest.exists():
                if file_fingerprint(dest) != file_fingerprint(src):
                    self._set_aside(dest)
                    shutil.copy2(src, dest)
            else:
                shutil.copy2(src, dest)
        self._workbook = None
        self.state.workbook = dest.name
        self.save()
        return True, f"Using {dest.name} – {msg}"

    def statement_infos(self) -> list[tuple[Path, Statement | None, str]]:
        """Each statement file with its parsed statement (or the error)."""
        if not self.has_files()[0]:
            return []
        out = []
        for p in self.statement_paths():
            try:
                out.append((p, parse_statement(p), ""))
            except Exception as e:  # noqa: BLE001
                out.append((p, None, str(e)))
        return out

    # ---- start over / backups (nothing is ever deleted)
    BACKUPS = "backups"

    def _backup_dir(self, label: str) -> Path:
        root = self.folder / self.BACKUPS
        root.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now():%Y-%m-%d %H%M%S}" + (f" – {label}" if label else "")
        d = root / name
        n = 2
        while d.exists():
            d = root / f"{name} ({n})"
            n += 1
        d.mkdir()
        return d

    def _workbooks(self) -> list[Path]:
        return [p for p in self.folder.glob("*.xlsx") if not p.name.startswith("~$")] + \
               list(self.folder.glob("*.xlsm"))

    def _has_anything(self, files: bool) -> bool:
        st = self.folder / "statements"
        pdfs = st.is_dir() and any(p.suffix.lower() == ".pdf" for p in st.iterdir())
        return self.state_path.exists() or (files and (pdfs or bool(self._workbooks()) or self.db_path.exists()))

    def start_over(self, clear_files: bool) -> Path | None:
        """Move the current decisions (and, if asked, the files) into backups/<time>/.

        clear_files=False keeps the statements and workbook and only clears matches,
        set-asides, notes, bank names and BPI-unavailable dates.
        """
        if not self._has_anything(clear_files):
            self.state = State(workbook=self.state.workbook if not clear_files else "")
            return None
        d = self._backup_dir("files and decisions" if clear_files else "decisions only")
        self.save()                          # make sure what's on screen is what's backed up
        if self.state_path.exists():
            shutil.move(str(self.state_path), d / STATE_FILE)
        if clear_files:
            st = self.folder / "statements"
            if st.is_dir():
                (d / "statements").mkdir()
                for p in st.iterdir():
                    if p.is_file() and p.suffix.lower() == ".pdf":
                        shutil.move(str(p), d / "statements" / p.name)
            for p in self._workbooks():
                shutil.move(str(p), d / p.name)
            if (self.folder / "old").is_dir():
                shutil.move(str(self.folder / "old"), d / "old")
            if self.db_path.exists():
                shutil.move(str(self.db_path), d / DB_FILE)
            self.state = State()
        else:
            keep = self.state.workbook
            self.state = State(workbook=keep)
            if keep:
                self.save()
        self._workbook, self._statements = None, None
        self.result = None
        return d

    def list_backups(self) -> list[dict]:
        root = self.folder / self.BACKUPS
        out = []
        for d in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
            if not d.is_dir():
                continue
            st = State.load(d / STATE_FILE) if (d / STATE_FILE).exists() else None
            out.append({
                "name": d.name,
                "statements": len([p for p in (d / "statements").glob("*") if p.suffix.lower() == ".pdf"])
                if (d / "statements").is_dir() else 0,
                "workbooks": [p.name for p in d.glob("*.xls[xm]")],
                "database": (d / DB_FILE).exists(),
                "decisions": (len(st.links) + len(st.ignored_bank) + len(st.ignored_ledger)
                              + len(st.notes) + len(st.aliases) + len(st.unavailable)
                              + len(st.personal_bank) + len(st.holder_names)) if st else 0,
            })
        return out

    def restore_backup(self, name: str) -> Path:
        """Put a backup back. What's there now is backed up first; the backup is copied, so it stays."""
        src = (self.folder / self.BACKUPS / name).resolve()
        if src.parent != (self.folder / self.BACKUPS).resolve() or not src.is_dir():
            raise ValueError("That backup doesn't exist.")
        has_files = (src / "statements").is_dir() or any(src.glob("*.xls[xm]")) or (src / DB_FILE).exists()
        before = self.start_over(clear_files=has_files)
        if before:
            before.rename(before.with_name(before.name.split(" – ")[0] + " – before restoring"))
        if has_files:
            (self.folder / "statements").mkdir(exist_ok=True)
            for p in (src / "statements").glob("*") if (src / "statements").is_dir() else []:
                if p.is_file():
                    shutil.copy2(p, self.folder / "statements" / p.name)
            for p in src.glob("*.xls[xm]"):
                shutil.copy2(p, self.folder / p.name)
            if (src / DB_FILE).exists():
                shutil.copy2(src / DB_FILE, self.db_path)
        if (src / STATE_FILE).exists():
            shutil.copy2(src / STATE_FILE, self.state_path)
        self.state = State.load(self.state_path)
        self._workbook, self._statements = None, None
        return src

    # ---- run
    def settings(self) -> Settings:
        s = Settings()
        for k, v in self.state.settings.items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s

    def run(self) -> Result:
        sts = load_statements(self.statement_paths())
        led = self.load_ledger()
        links = [(x["bank"], x["ledger"], x.get("note", "")) for x in self.state.links]
        self.result = reconcile(sts, led, aliases=self.state.aliases, manual_links=links,
                                ignored_bank=self.state.ignored_bank,
                                ignored_ledger=self.state.ignored_ledger,
                                settings=self.settings(),
                                rejected=[x["bank"] + x["ledger"] for x in self.state.rejected],
                                personal_bank=self.state.personal_bank,
                                holder_names=self.state.holder_names)
        self.loaded_at = datetime.now()
        return self.result

    def save(self) -> None:
        self.state.save(self.state_path)

    # ---- user decisions
    def link(self, bank_ids: list[str], ledger_ids: list[str], note: str = "") -> None:
        bank_ids, ledger_ids = set(bank_ids), set(ledger_ids)
        for i in bank_ids:          # matching it to the sheet means it's paluwagan money after all
            self.state.personal_bank.pop(i, None)
        # a row can only be in one manual link
        self.state.links = [x for x in self.state.links
                            if not (set(x["bank"]) & bank_ids or set(x["ledger"]) & ledger_ids)]
        self.state.links.append({"bank": sorted(bank_ids), "ledger": sorted(ledger_ids),
                                 "note": note, "at": datetime.now().isoformat(timespec="seconds")})
        self.save()

    def reject(self, bank_ids: list[str], ledger_ids: list[str]) -> None:
        """Remember that these don't go together; a manual link of exactly these is dropped too."""
        ids = set(bank_ids) | set(ledger_ids)
        self.state.links = [x for x in self.state.links if set(x["bank"]) | set(x["ledger"]) != ids]
        self.state.rejected.append({"bank": sorted(bank_ids), "ledger": sorted(ledger_ids),
                                    "at": datetime.now().isoformat(timespec="seconds")})
        self.save()

    def unreject(self, index: int) -> None:
        if 0 <= index < len(self.state.rejected):
            self.state.rejected.pop(index)
            self.save()

    def unlink(self, any_id: str) -> bool:
        n = len(self.state.links)
        self.state.links = [x for x in self.state.links
                            if any_id not in x["bank"] and any_id not in x["ledger"]]
        self.save()
        return len(self.state.links) != n

    def ignore(self, any_id: str, reason: str) -> None:
        (self.state.ignored_bank if any_id.startswith("B") else self.state.ignored_ledger)[any_id] = reason
        self.save()

    def unignore(self, any_id: str) -> None:
        self.state.ignored_bank.pop(any_id, None)
        self.state.ignored_ledger.pop(any_id, None)
        self.save()

    def mark_personal(self, bank_id: str, reason: str = "") -> None:
        """The account holder's own money. Takes it out of any manual link or set-aside."""
        self.state.links = [x for x in self.state.links if bank_id not in x["bank"]]
        self.state.ignored_bank.pop(bank_id, None)
        self.state.personal_bank[bank_id] = reason.strip()
        self.save()

    def unmark_personal(self, bank_id: str) -> bool:
        had = self.state.personal_bank.pop(bank_id, None) is not None
        self.save()
        return had

    def set_holder_name(self, bank_name: str, is_holder: bool) -> None:
        n = bank_name.upper().strip()
        names = {x.upper().strip() for x in self.state.holder_names} - {n}
        if is_holder and n:
            names.add(n)
            self.state.aliases.pop(n, None)   # the holder isn't a member's payer
        self.state.holder_names = sorted(names)
        self.save()

    def set_alias(self, bank_name: str, member: str) -> None:
        if member.strip():
            self.state.aliases[bank_name.upper().strip()] = member.strip()
        else:
            self.state.aliases.pop(bank_name.upper().strip(), None)
        self.save()

    def mark_unavailable(self, start: str, end: str, reason: str) -> None:
        a, b = sorted([date.fromisoformat(start), date.fromisoformat(end)])
        self.state.unavailable = [x for x in self.state.unavailable
                                  if not (x["start"] == a.isoformat() and x["end"] == b.isoformat())]
        self.state.unavailable.append({"start": a.isoformat(), "end": b.isoformat(),
                                       "reason": reason.strip() or "BPI couldn't provide a statement",
                                       "at": datetime.now().isoformat(timespec="seconds")})
        self.state.unavailable.sort(key=lambda x: x["start"])
        self.save()

    def unmark_unavailable(self, start: str, end: str) -> None:
        self.state.unavailable = [x for x in self.state.unavailable
                                  if not (x["start"] == start and x["end"] == end)]
        self.save()

    def set_note(self, any_id: str, note: str) -> None:
        if note.strip():
            self.state.notes[any_id] = note.strip()
        else:
            self.state.notes.pop(any_id, None)
        self.save()
