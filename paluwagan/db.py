"""The coop's own records: one SQLite file in the workspace (tugma.db).

The app is the record now; the Paluwagan workbook is only imported from. Money is
stored as exact decimal text, never as floats. Nothing is ever deleted: every change is
written to the hash-chained `audit` log (see audit.py) with the row before and after,
and an entry that was wrong is voided, not removed. All writes go through records.py.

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
SCHEMA_VERSION = 3

# Every copy of the records (each computer that imports a shared backup) has its own short code.
# Records made in that copy get ids from the code's own block, so two copies never hand out the
# same id and their changes can be merged later (see sync.py).
REPLICA_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # 32 symbols, no 0/O or 1/I
ID_BLOCK = 10 ** 7


def new_replica_code() -> str:
    import secrets
    return "".join(secrets.choice(REPLICA_ALPHABET) for _ in range(3))


def replica_base(code: str) -> int:
    n = 0
    for ch in code:
        n = n * len(REPLICA_ALPHABET) + REPLICA_ALPHABET.index(ch)
    return (n + 1) * ID_BLOCK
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

-- one row per credit; a member's month is the sum of its credits (0 = initial)
CREATE TABLE IF NOT EXISTS savings_credits (
    id              INTEGER PRIMARY KEY,
    member_id       INTEGER NOT NULL REFERENCES members(id),
    year            INTEGER NOT NULL,
    month           INTEGER NOT NULL CHECK (month BETWEEN 0 AND 12),
    amount          TEXT NOT NULL,
    transaction_id  TEXT REFERENCES transactions(id),   -- the deposit it came from (app entries)
    source          TEXT NOT NULL DEFAULT 'app',         -- import / app / adjust
    note            TEXT NOT NULL DEFAULT '',
    voided          TEXT NOT NULL DEFAULT ''
);

-- the people who use the app (for the audit log); pin is a salted hash or ''
CREATE TABLE IF NOT EXISTS users (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,
    role    TEXT NOT NULL DEFAULT 'officer',
    pin     TEXT NOT NULL DEFAULT '',
    active  INTEGER NOT NULL DEFAULT 1
);

-- release queues (v3): loan requests waiting for money, and the year-end payout
CREATE TABLE IF NOT EXISTS loan_requests (
    id             INTEGER PRIMARY KEY,
    member_id      INTEGER NOT NULL REFERENCES members(id),
    amount         TEXT NOT NULL,
    term           INTEGER NOT NULL,
    requested      TEXT NOT NULL,                       -- date asked (first come, first served)
    position       INTEGER NOT NULL DEFAULT 0,          -- officers' order
    status         TEXT NOT NULL DEFAULT 'waiting',     -- waiting / released / cancelled
    loan_id        INTEGER REFERENCES loans(id),
    note           TEXT NOT NULL DEFAULT '',
    closed_reason  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS payouts (
    id              INTEGER PRIMARY KEY,
    member_id       INTEGER NOT NULL REFERENCES members(id),
    year            INTEGER NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'waiting',    -- waiting / released
    amount          TEXT NOT NULL DEFAULT '',           -- what was paid out
    released        TEXT NOT NULL DEFAULT '',
    transaction_id  TEXT REFERENCES transactions(id),
    UNIQUE (member_id, year)
);
-- someone held back from any release by an officer; lifted = the reason it was lifted
CREATE TABLE IF NOT EXISTS holds (
    id         INTEGER PRIMARY KEY,
    member_id  INTEGER NOT NULL REFERENCES members(id),
    reason     TEXT NOT NULL,
    since      TEXT NOT NULL,
    lifted     TEXT NOT NULL DEFAULT ''
);
-- fixed rotation (turn list) and release settings
CREATE TABLE IF NOT EXISTS rotation (
    member_id  INTEGER PRIMARY KEY REFERENCES members(id),
    position   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    id         INTEGER PRIMARY KEY,
    at         TEXT NOT NULL,
    user       TEXT NOT NULL,
    action     TEXT NOT NULL,
    entity     TEXT NOT NULL,
    entity_id  TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',
    before     TEXT NOT NULL DEFAULT '',
    after      TEXT NOT NULL DEFAULT '',
    prev       TEXT NOT NULL,
    hash       TEXT NOT NULL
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


def seed_users(con: sqlite3.Connection, by: str = "Tugma") -> None:
    """Offer the officers and the admins named on entries as the people who can use the app."""
    from . import audit
    names = [r[0] for r in con.execute("SELECT name FROM members WHERE officer = 1")]
    names += [r[0] for r in con.execute("SELECT DISTINCT admin FROM transactions WHERE admin != ''")]
    have = {r[0].lower() for r in con.execute("SELECT name FROM users")}
    for n in names:
        n = n.strip()
        if n and n.lower() not in have:
            role = "admin" if con.execute("SELECT 1 FROM transactions WHERE admin = ? LIMIT 1", (n,)).fetchone() else "officer"
            cur = con.execute("INSERT INTO users(name, role) VALUES(?, ?)", (n, role))
            audit.append(con, by, "add", "users", cur.lastrowid, "suggested from the imported records", None,
                         audit.row_dict(con, "users", cur.lastrowid))
            have.add(n.lower())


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
        fresh = not self.con.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone()
        self.con.executescript(SCHEMA)
        if fresh:
            self.set_meta("schema_version", str(SCHEMA_VERSION))
            self.con.commit()

    def version(self) -> int:
        return int(self.meta("schema_version", "1"))

    def needs_upgrade(self) -> bool:
        return self.version() < SCHEMA_VERSION

    def upgrade(self) -> None:
        """v1 (v1.1 import) -> v2: savings grid -> savings_credits, users, and a baseline in the audit log.
        v2 -> v3: the release tables (created empty by SCHEMA). The caller backs the file up first."""
        if not self.needs_upgrade():
            return
        if self.version() < 2:
            self._upgrade_v2()
        with self.con:
            self.set_meta("schema_version", str(SCHEMA_VERSION))

    def _upgrade_v2(self) -> None:
        from . import audit
        with self.con:
            old = self.con.execute("SELECT name FROM sqlite_master WHERE name = 'savings'").fetchone()
            if old:
                self.con.execute("INSERT INTO savings_credits(member_id, year, month, amount, source)"
                                 " SELECT member_id, year, month, amount, 'import' FROM savings")
                self.con.execute("DROP TABLE savings")
            hist = [dict(r) for r in self.con.execute("SELECT * FROM history ORDER BY id")] \
                if self.con.execute("SELECT name FROM sqlite_master WHERE name = 'history'").fetchone() else []
            if hist:
                self.con.execute("DROP TABLE history")
            seed_users(self.con)
            audit.baseline(self.con, "Tugma", "upgrade",
                           "Upgraded to keep an audit log. Earlier history: "
                           + "; ".join(f"{h['at']} {h['action']} {h['detail']}" for h in hist))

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

    def replica(self) -> str:
        """This copy's code, made the first time it's needed."""
        code = self.meta("replica")
        if not code:
            code = new_replica_code()
            if self.con.in_transaction:
                self.set_meta("replica", code)
            else:
                with self.con:
                    self.set_meta("replica", code)
        return code

    def new_id(self, table: str, key: str = "id") -> int:
        """The next id in this copy's block (fixed table names only)."""
        base = replica_base(self.replica())
        n = self.con.execute(f"SELECT MAX({key}) FROM {table} WHERE {key} > ? AND {key} < ?",  # noqa: S608
                             (base, base + ID_BLOCK)).fetchone()[0]
        return (n or base) + 1

    def new_txn_id(self) -> str:
        """Entries made in the app: T<n>-<copy code>, e.g. T5-K7Q."""
        code = self.replica()
        n = self.con.execute("SELECT MAX(CAST(SUBSTR(id, 2, INSTR(id, '-') - 2) AS INTEGER)) FROM transactions"
                             " WHERE id LIKE ?", (f"T%-{code}",)).fetchone()[0]
        return f"T{(n or 0) + 1}-{code}"

    def meta_json(self, key: str, default=None):
        v = self.meta(key)
        return json.loads(v) if v is not None else default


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
        """member id -> {(year, month): total credited}"""
        out: dict[int, dict[tuple[int, int], Decimal]] = {}
        for r in self.con.execute("SELECT member_id, year, month, amount FROM savings_credits WHERE voided = ''"):
            m = out.setdefault(r["member_id"], {})
            m[(r["year"], r["month"])] = m.get((r["year"], r["month"]), ZERO) + dec(r["amount"])
        return out

    def setting(self, key: str, default: str = "") -> str:
        r = self.con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return r[0] if r else default

    def users(self) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM users WHERE active = 1 ORDER BY name COLLATE NOCASE").fetchall()

    def app_changes(self) -> int:
        """How many changes were made in the app (not import/upgrade/people) – re-import is locked while > 0."""
        return self.con.execute("SELECT COUNT(*) FROM audit WHERE entity NOT IN ('records', 'users')").fetchone()[0]

    def transactions(self) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM transactions WHERE voided = '' ORDER BY COALESCE(source_row, 1e9), id").fetchall()
