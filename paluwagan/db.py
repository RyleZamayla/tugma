"""The coop's own records: one SQLite file in the workspace (tugma.db).

The app is the record now; the Paluwagan workbook is only imported from. Money is
stored as exact decimal text, never as floats. Nothing is ever deleted: a change keeps
the old version in `history`, and an entry that was wrong is voided, not removed.

Ids:
    transactions  'R<row>' for rows imported from the Trans sheet (so earlier matching
                  decisions keep working), 'T<n>' for entries made in the app
    members, loans, loan_payments   integers
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

DB_FILE = "tugma.db"
SCHEMA_VERSION = 1
ZERO = Decimal("0")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS members (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE,
    kind      TEXT NOT NULL DEFAULT 'member' CHECK (kind IN ('member', 'non-member')),
    shares    TEXT NOT NULL DEFAULT '0',
    officer   INTEGER NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT '',
    source    TEXT NOT NULL DEFAULT 'app'
);

CREATE TABLE IF NOT EXISTS transactions (
    id          TEXT PRIMARY KEY,
    date        TEXT,
    date_raw    TEXT NOT NULL DEFAULT '',
    type        TEXT NOT NULL,
    member      TEXT NOT NULL DEFAULT '',
    member_id   INTEGER REFERENCES members(id),
    admin       TEXT NOT NULL DEFAULT '',
    amount_in   TEXT NOT NULL DEFAULT '0',
    amount_out  TEXT NOT NULL DEFAULT '0',
    checked     INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT '',
    loan_id     INTEGER REFERENCES loans(id),
    source      TEXT NOT NULL DEFAULT 'app',
    source_row  INTEGER,
    voided      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS savings (
    member_id  INTEGER NOT NULL REFERENCES members(id),
    year       INTEGER NOT NULL,
    month      INTEGER NOT NULL CHECK (month BETWEEN 0 AND 12),   -- 0 = initial
    amount     TEXT NOT NULL,
    PRIMARY KEY (member_id, year, month)
);

CREATE TABLE IF NOT EXISTS loans (
    id           INTEGER PRIMARY KEY,
    borrower     TEXT NOT NULL,
    member_id    INTEGER REFERENCES members(id),
    membership   TEXT NOT NULL DEFAULT '',
    released     TEXT NOT NULL,
    principal    TEXT NOT NULL,
    term         INTEGER NOT NULL,           -- months, paid monthly
    rate         TEXT NOT NULL,              -- interest per month, e.g. '0.05'
    charge       TEXT NOT NULL DEFAULT '0',  -- transfer charge added to the total
    total        TEXT NOT NULL,              -- as recorded (the sheet's figure when imported)
    release_txn  TEXT REFERENCES transactions(id),
    note         TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT 'app',
    source_row   INTEGER,
    voided       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS loan_payments (
    id              INTEGER PRIMARY KEY,
    loan_id         INTEGER NOT NULL REFERENCES loans(id),
    seq             INTEGER NOT NULL,
    amount          TEXT NOT NULL,
    date            TEXT,                    -- unknown for some imported payments
    transaction_id  TEXT REFERENCES transactions(id),
    source          TEXT NOT NULL DEFAULT 'app',
    voided          TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS history (
    id      INTEGER PRIMARY KEY,
    at      TEXT NOT NULL,
    action  TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT ''
);
"""


def dec(v) -> Decimal:
    if v in (None, ""):
        return ZERO
    return Decimal(str(v)).quantize(Decimal("0.01"))


def money(v) -> str:
    return f"{dec(v):.2f}"


def iso(d) -> str | None:
    return d.isoformat() if isinstance(d, (date, datetime)) else None


def day(s) -> date | None:
    return date.fromisoformat(s) if s else None


@dataclass
class Member:
    id: int
    name: str
    kind: str
    shares: Decimal
    officer: bool
    note: str


@dataclass
class LoanRec:
    id: int
    borrower: str
    member_id: int | None
    membership: str
    released: date
    principal: Decimal
    term: int
    rate: Decimal
    charge: Decimal
    total: Decimal
    release_txn: str | None
    note: str
    source_row: int | None


@dataclass
class PaymentRec:
    id: int
    loan_id: int
    seq: int
    amount: Decimal
    date: date | None
    transaction_id: str | None


class CoopDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.executescript(SCHEMA)
        if self.meta("schema_version") is None:
            self.set_meta("schema_version", str(SCHEMA_VERSION))
            self.con.commit()

    @classmethod
    def open_in(cls, folder: str | Path) -> "CoopDB":
        return cls(Path(folder) / DB_FILE)

    def close(self) -> None:
        self.con.close()

    # ---- meta & history
    def meta(self, key: str, default=None):
        r = self.con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return r[0] if r else default

    def set_meta(self, key: str, value) -> None:
        self.con.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         (key, value if isinstance(value, str) else json.dumps(value)))

    def meta_json(self, key: str, default=None):
        v = self.meta(key)
        return json.loads(v) if v is not None else default

    def log(self, action: str, detail: str = "") -> None:
        self.con.execute("INSERT INTO history(at, action, detail) VALUES(?, ?, ?)",
                         (datetime.now().isoformat(timespec="seconds"), action, detail))

    # ---- reading
    def is_empty(self) -> bool:
        return self.con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0 and \
            self.con.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 0

    def members(self, kind: str | None = None) -> list[Member]:
        sql, args = "SELECT * FROM members", ()
        if kind:
            sql, args = sql + " WHERE kind = ?", (kind,)
        return [Member(r["id"], r["name"], r["kind"], dec(r["shares"]), bool(r["officer"]), r["note"])
                for r in self.con.execute(sql + " ORDER BY name COLLATE NOCASE", args)]

    def loans(self) -> list[LoanRec]:
        return [LoanRec(r["id"], r["borrower"], r["member_id"], r["membership"], day(r["released"]),
                        dec(r["principal"]), r["term"], Decimal(r["rate"]), dec(r["charge"]), dec(r["total"]),
                        r["release_txn"], r["note"], r["source_row"])
                for r in self.con.execute("SELECT * FROM loans WHERE voided = '' ORDER BY released, id")]

    def payments(self) -> list[PaymentRec]:
        return [PaymentRec(r["id"], r["loan_id"], r["seq"], dec(r["amount"]), day(r["date"]), r["transaction_id"])
                for r in self.con.execute("SELECT * FROM loan_payments WHERE voided = '' ORDER BY loan_id, seq")]

    def savings(self) -> dict[int, dict[tuple[int, int], Decimal]]:
        """member id -> {(year, month): amount}"""
        out: dict[int, dict[tuple[int, int], Decimal]] = {}
        for r in self.con.execute("SELECT * FROM savings"):
            out.setdefault(r["member_id"], {})[(r["year"], r["month"])] = dec(r["amount"])
        return out

    def transactions(self) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM transactions WHERE voided = '' ORDER BY COALESCE(source_row, 1e9), id").fetchall()
