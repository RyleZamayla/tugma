"""The audit log: every change to the coop records, hash-chained so tampering shows.

Each entry records who, when, what (entity + id), why, and the full row before and
after. Its `hash` covers all of that plus the previous entry's hash, so changing or
removing any entry breaks the chain from that point on.

The log alone can't see someone editing a data table directly (with a database tool).
So verify() also compares every row in the tracked tables with the last version the log
recorded for it (or, for imported rows, the fingerprint taken at import). A row that
differs, is missing, or appeared without a log entry is reported.

What this does NOT prevent: someone with the file and the know-how could rebuild the
whole chain. The fingerprint shown in the app (the latest hash) is the defence: write it
down or share it now and then, and a rebuilt chain won't match it.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime

GENESIS = "0" * 64
# tables whose rows must always be explained by the log
TRACKED = {"members": "id", "transactions": "id", "loans": "id", "loan_payments": "id",
           "savings_credits": "id", "users": "id", "loan_requests": "id", "payouts": "id", "holds": "id",
           "rotation": "member_id", "settings": "key"}


def canon(v) -> str:
    return json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def row_hash(row: dict) -> str:
    return hashlib.sha256(canon(row).encode("utf-8")).hexdigest()


def entry_hash(prev: str, e: dict) -> str:
    body = {k: e[k] for k in ("id", "at", "user", "action", "entity", "entity_id", "reason", "before", "after")}
    return hashlib.sha256((prev + canon(body)).encode("utf-8")).hexdigest()


def row_dict(con: sqlite3.Connection, table: str, rid) -> dict | None:
    r = con.execute(f"SELECT * FROM {table} WHERE {TRACKED[table]} = ?", (rid,)).fetchone()  # noqa: S608 – fixed names
    return dict(r) if r else None


def append(con: sqlite3.Connection, user: str, action: str, entity: str, entity_id, reason: str = "",
           before=None, after=None, at: str | None = None, raw: dict | None = None) -> dict:
    """Add one entry (call inside the same transaction as the change it records).
    raw: an entry from another copy, added as it is (its own time, before and after) to this chain."""
    last = con.execute("SELECT id, hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = last[1] if last else GENESIS
    if raw is not None:
        e = {k: raw[k] for k in ("at", "user", "action", "entity", "entity_id", "reason", "before", "after")}
        e["id"] = (last[0] + 1) if last else 1
    else:
        e = {"id": (last[0] + 1) if last else 1, "at": at or datetime.now().isoformat(timespec="seconds"),
             "user": user, "action": action, "entity": entity,
             "entity_id": str(entity_id) if entity_id is not None else "",
             "reason": reason or "", "before": canon(before) if before is not None else "",
             "after": canon(after) if after is not None else ""}
    e["prev"], e["hash"] = prev, entry_hash(prev, e)
    con.execute("INSERT INTO audit(id, at, user, action, entity, entity_id, reason, before, after, prev, hash)"
                " VALUES(:id, :at, :user, :action, :entity, :entity_id, :reason, :before, :after, :prev, :hash)", e)
    return e


def baseline(con: sqlite3.Connection, user: str, action: str, reason: str) -> dict:
    """Fingerprint every tracked row as it is now (after an import or an upgrade)."""
    rows = {}
    for t in TRACKED:
        for r in con.execute(f"SELECT * FROM {t}"):  # noqa: S608
            rows[f"{t}:{r[TRACKED[t]]}"] = row_hash(dict(r))
    return append(con, user, action, "records", "", reason, None, {"rows": rows, "count": len(rows)})


def fingerprint(h: str) -> str:
    return f"{h[:4]}-{h[4:8]}-{h[8:12]}".upper() if h else ""


def content_id(e: dict) -> str:
    """Identifies an entry by what it says, not where it sits in a chain (used to merge two copies)."""
    return hashlib.sha256(canon({k: e[k] for k in ("at", "user", "action", "entity", "entity_id", "reason",
                                                   "before", "after")}).encode("utf-8")).hexdigest()


def _expect(expected: dict, history: dict | None, e: dict) -> None:
    after = json.loads(e["after"]) if e["after"] else None
    if e["entity"] == "records" and after and "rows" in after:
        expected.update(after["rows"])
        if history is not None:
            for k, h in after["rows"].items():
                history.setdefault(k, set()).add(h)
    elif e["entity"] in TRACKED and e["entity_id"]:
        k, h = f"{e['entity']}:{e['entity_id']}", row_hash(after) if after is not None else None
        expected[k] = h
        if history is not None:
            history.setdefault(k, set()).add(h)


def expected_rows(con: sqlite3.Connection) -> tuple[dict, dict]:
    """("table:id" -> hash the log says the row has now, "table:id" -> every hash the log ever gave it).
    A hash of None means the row was removed on purpose."""
    expected, history = {}, {}
    for e in con.execute("SELECT * FROM audit ORDER BY id"):
        _expect(expected, history, dict(e))
    return expected, history


def verify(con: sqlite3.Connection) -> dict:
    """Check the chain, then every tracked row against what the log says it should be."""
    entries = con.execute("SELECT * FROM audit ORDER BY id").fetchall()
    prev, broken = GENESIS, None
    expected: dict[str, str | None] = {}          # "table:id" -> hash (None = removed on purpose)
    for e in entries:
        e = dict(e)
        if e["prev"] != prev or entry_hash(prev, e) != e["hash"]:
            broken = broken or {"id": e["id"], "at": e["at"]}
        prev = e["hash"]
        _expect(expected, None, e)
    if entries and entries[-1]["id"] != len(entries):
        broken = broken or {"id": None, "at": "", "note": "entries are missing"}
    changed, unknown = [], []
    seen = set()
    for t, key in TRACKED.items():
        for r in con.execute(f"SELECT * FROM {t}"):  # noqa: S608
            k = f"{t}:{r[key]}"
            seen.add(k)
            if k not in expected:
                unknown.append(k)
            elif expected[k] != row_hash(dict(r)):
                changed.append(k)
    missing = [k for k, h in expected.items() if h is not None and k not in seen]
    last = entries[-1]["hash"] if entries else ""
    return {"ok": not (broken or changed or unknown or missing), "entries": len(entries), "broken": broken,
            "changed": changed, "unknown": unknown, "missing": missing,
            "fingerprint": fingerprint(last), "hash": last}
