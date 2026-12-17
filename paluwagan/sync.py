"""Share the coop's data between computers with one password-protected backup file.

Export packs everything (the coop records, the matching decisions, the statements and the
workbook) into a `.tugma` file encrypted with AES-256-GCM, the key made from a password with
scrypt. Nothing in the file can be read without the password; a wrong password or a damaged
file is refused.

Import merges, so several people can each keep working on their own copy:

* Every record carries its history in the audit log, so for each record Tugma can tell which
  side changed it since the copies split. If only one side did, that version wins. If both
  did, it is a conflict and the person importing chooses.
* Records made on different computers never share an id (db.replica / db.new_id).
* The other copy's audit entries are added to this log as they were (who, when, why), plus a
  "merge" entry for anything this import decided, so the log stays intact and complete.
* The matching decisions are combined (this copy's wins where both set the same thing), and
  statements and a workbook this copy doesn't have are added.

Everything is backed up to backups/ first. Nothing is deleted.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import audit
from .db import DB_FILE, SCHEMA_VERSION, CoopDB, new_replica_code
from .store import STATE_FILE, State, Workspace

MAGIC = b"TUGMA-BACKUP\n"
FORMAT = 1
EXT = ".tugma"
MIN_PASSWORD = 8
KDF = {"n": 2 ** 15, "r": 8, "p": 1}

TABLE_LABEL = {"members": "Member", "transactions": "Entry", "loans": "Loan", "loan_payments": "Loan payment",
               "savings_credits": "Savings credit", "users": "Person using the app", "loan_requests": "Loan request",
               "payouts": "Payout", "holds": "Hold", "rotation": "Rotation place", "settings": "Setting"}


class SyncError(Exception):
    """A message for the person using the app."""


# ---------------------------------------------------------------- encryption
def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _key(password: str, salt: bytes, kdf: dict) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=int(kdf["n"]), r=int(kdf["r"]), p=int(kdf["p"])).derive(password.encode("utf-8"))


def encrypt(data: bytes, password: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    head = json.dumps({"format": FORMAT, "cipher": "AES-256-GCM", "kdf": "scrypt", **KDF,
                       "salt": _b64(salt), "nonce": _b64(nonce)}, sort_keys=True).encode("ascii")
    return MAGIC + head + b"\n" + AESGCM(_key(password, salt, KDF)).encrypt(nonce, data, head)


def decrypt(blob: bytes, password: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC):
        raise SyncError("This isn't a Tugma backup file.")
    rest = blob[len(MAGIC):]
    i = rest.find(b"\n")
    if i < 0:
        raise SyncError("The backup file is damaged.")
    head_b, ct = rest[:i], rest[i + 1:]
    try:
        head = json.loads(head_b)
        salt, nonce = base64.b64decode(head["salt"]), base64.b64decode(head["nonce"])
    except (ValueError, KeyError) as e:
        raise SyncError("The backup file is damaged.") from e
    if head.get("format", 0) > FORMAT:
        raise SyncError("This backup was made with a newer version of Tugma. Update Tugma, then import it.")
    try:
        return AESGCM(_key(password, salt, head)).decrypt(nonce, ct, head_b)
    except InvalidTag:
        raise SyncError("Wrong password, or the file is damaged.") from None


# ---------------------------------------------------------------- export
def coop_id(con: sqlite3.Connection) -> str:
    """Which set of records this is: the workbook import it all started from."""
    meta = dict(con.execute("SELECT key, value FROM meta WHERE key IN ('imported_from', 'imported_at')").fetchall())
    if meta:
        return hashlib.sha256(json.dumps(meta, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    first = con.execute("SELECT * FROM audit ORDER BY id LIMIT 1").fetchone()
    return audit.content_id(dict(first))[:16] if first else ""


def _statements(folder: Path) -> list[Path]:
    st = folder / "statements"
    return sorted(p for p in st.iterdir() if p.is_file() and p.suffix.lower() == ".pdf") if st.is_dir() else []


def _workbook(ws: Workspace) -> Path | None:
    try:
        p = ws.workbook_path()
    except Exception:            # no workbook in the workspace
        return None
    return p if p and p.is_file() and p.parent == ws.folder else None


def export(ws: Workspace, dest: str | Path, password: str, by: str, app_version: str = "") -> dict:
    if len(password or "") < MIN_PASSWORD:
        raise SyncError(f"Use a password of at least {MIN_PASSWORD} characters.")
    dest = Path(dest)
    ws.save()
    buf = io.BytesIO()
    manifest = {"format": FORMAT, "app": app_version, "made": datetime.now().isoformat(timespec="seconds"),
                "by": by, "statements": 0, "workbook": "", "records": False}
    with tempfile.TemporaryDirectory(prefix="tugma-export-") as tmp, \
            zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if ws.has_db():
            db = ws.db()                  # upgrades an older file first
            try:
                copy = Path(tmp) / DB_FILE
                dst = sqlite3.connect(copy)
                db.con.backup(dst)        # a consistent copy, even while the app has it open
                dst.close()
                chk = audit.verify(db.con)
                manifest.update(records=True, replica=db.replica(), coop=coop_id(db.con), schema=db.version(),
                                entries=chk["entries"], fingerprint=chk["fingerprint"], intact=chk["ok"])
            finally:
                db.close()
            z.write(copy, DB_FILE)
        if ws.state_path.exists():
            z.write(ws.state_path, STATE_FILE)
        for p in _statements(ws.folder):
            z.write(p, f"statements/{p.name}")
            manifest["statements"] += 1
        wb = _workbook(ws)
        if wb:
            z.write(wb, wb.name)
            manifest["workbook"] = wb.name
        z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    blob = encrypt(buf.getvalue(), password)
    part = dest.with_name(dest.name + ".part")
    part.write_bytes(blob)
    os.replace(part, dest)
    return {**manifest, "path": str(dest), "size": len(blob)}


# ---------------------------------------------------------------- open
_SAFE = re.compile(r"(manifest\.json|tugma\.db|recon_state\.json|statements/[^/\\:]+\.pdf|[^/\\:]+\.xls[xm])", re.I)


@dataclass
class Incoming:
    folder: Path                  # a private temporary folder; removed by close()
    manifest: dict
    name: str                     # the backup's file name

    def close(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def open_backup(path: str | Path, password: str) -> Incoming:
    path = Path(path)
    if not path.is_file():
        raise SyncError("That file doesn't exist.")
    data = decrypt(path.read_bytes(), password)
    tmp = Path(tempfile.mkdtemp(prefix="tugma-import-"))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                n = info.filename
                if info.is_dir():
                    continue
                if not _SAFE.fullmatch(n) or ".." in n or n.startswith((".", "/")):
                    raise SyncError("The backup has something unexpected in it, so it wasn't opened.")
                target = tmp / n
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(info))
        mf = tmp / "manifest.json"
        manifest = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else {}
    except zipfile.BadZipFile as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise SyncError("The backup file is damaged.") from e
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return Incoming(tmp, manifest, path.name)


# ---------------------------------------------------------------- plan
@dataclass
class Change:
    table: str
    rid: str
    kind: str                     # new | update | remove | conflict
    ours: dict | None
    theirs: dict | None
    our_last: dict | None = None  # the last log entry for it on each side (who, when, why)
    their_last: dict | None = None

    @property
    def key(self) -> str:
        return f"{self.table}:{self.rid}"


@dataclass
class Plan:
    kind: str                     # install | merge
    manifest: dict
    name: str
    take: list[Change] = field(default_factory=list)       # their version wins
    conflicts: list[Change] = field(default_factory=list)
    kept: int = 0                                          # ours is newer
    audit_new: list[dict] = field(default_factory=list)    # their log entries this copy hasn't got
    state: State | None = None
    state_added: int = 0
    state_notes: list[str] = field(default_factory=list)
    files_new: list[Path] = field(default_factory=list)
    files_kept: list[str] = field(default_factory=list)    # same name, different file: ours kept
    workbook_new: Path | None = None
    their_db: Path | None = None

    def nothing_to_do(self) -> bool:
        return self.kind == "merge" and not (self.take or self.conflicts or self.audit_new or self.state_added
                                             or self.files_new or self.workbook_new)


def _rows(con: sqlite3.Connection) -> dict[str, tuple[str, str, dict]]:
    out = {}
    for t, key in audit.TRACKED.items():
        for r in con.execute(f"SELECT * FROM {t}"):  # noqa: S608 – fixed names
            d = dict(r)
            out[f"{t}:{d[key]}"] = (t, str(d[key]), d)
    return out


def _last_entries(con: sqlite3.Connection) -> dict[str, dict]:
    last = {}
    for e in con.execute("SELECT at, user, action, entity, entity_id, reason FROM audit ORDER BY id"):
        if e["entity"] in audit.TRACKED and e["entity_id"]:
            last[f"{e['entity']}:{e['entity_id']}"] = {"at": e["at"], "user": e["user"], "action": e["action"],
                                                       "reason": e["reason"]}
    return last


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def merge_state(ours: State, theirs: State) -> tuple[State, int, list[str]]:
    """Combine the matching decisions. Where both copies decided the same thing differently, ours wins."""
    m = State(**json.loads(json.dumps(ours.__dict__)))
    added, notes = 0, []
    for f in ("aliases", "ignored_bank", "ignored_ledger", "notes", "personal_bank"):
        mine, other = getattr(m, f), getattr(theirs, f)
        for k, v in other.items():
            if k not in mine:
                mine[k] = v
                added += 1
            elif mine[k] != v and f == "aliases":
                notes.append(f"Bank name {k}: kept yours ({mine[k]}), the backup says {v}.")
    used = {i for x in m.links for i in x["bank"] + x["ledger"]} | set(m.ignored_bank) | set(m.ignored_ledger)
    have = {(tuple(sorted(x["bank"])), tuple(sorted(x["ledger"]))) for x in m.links}
    for x in theirs.links:
        sig = (tuple(sorted(x["bank"])), tuple(sorted(x["ledger"])))
        if sig in have:
            continue
        clash = used & set(x["bank"] + x["ledger"])
        if clash:
            notes.append(f"A match in the backup uses {', '.join(sorted(clash))}, which you already matched or "
                         "set aside differently: kept yours.")
            continue
        m.links.append(x)
        used |= set(x["bank"] + x["ledger"])
        have.add(sig)
        added += 1
    rej = {(tuple(sorted(x["bank"])), tuple(sorted(x["ledger"]))) for x in m.rejected}
    for x in theirs.rejected:
        if (tuple(sorted(x["bank"])), tuple(sorted(x["ledger"]))) not in rej:
            m.rejected.append(x)
            added += 1
    una = {(x["start"], x["end"]) for x in m.unavailable}
    for x in theirs.unavailable:
        if (x["start"], x["end"]) not in una:
            m.unavailable.append(x)
            added += 1
    for n in theirs.holder_names:
        if n not in m.holder_names:
            m.holder_names.append(n)
            added += 1
    if not m.workbook and theirs.workbook:
        m.workbook = theirs.workbook
    return m, added, notes


def plan(ws: Workspace, inc: Incoming) -> Plan:
    p = Plan(kind="merge" if ws.has_db() else "install", manifest=inc.manifest, name=inc.name)
    their = inc.folder / DB_FILE
    if their.exists():
        tdb = CoopDB(their)
        try:
            if tdb.version() > SCHEMA_VERSION:
                raise SyncError("This backup was made with a newer version of Tugma. Update Tugma, then import it.")
            if tdb.needs_upgrade() and not tdb.is_empty():
                tdb.upgrade()
            p.their_db = their
            if p.kind == "merge":
                db = ws.db()
                try:
                    if coop_id(db.con) != coop_id(tdb.con):
                        raise SyncError("This backup holds a different set of coop records (from another workbook "
                                        "import), so it can't be merged with yours.")
                    _plan_rows(p, db.con, tdb.con)
                finally:
                    db.close()
        finally:
            tdb.close()
    elif p.kind == "install":
        p.kind = "merge"          # nothing but decisions and files
    st = inc.folder / STATE_FILE
    if st.exists():
        p.state, p.state_added, p.state_notes = merge_state(ws.state, State.load(st))
    mine = {x.name.lower(): x for x in _statements(ws.folder)}
    shas = {_sha(x) for x in mine.values()}
    for x in _statements(inc.folder):
        if x.name.lower() in mine:
            if _sha(x) != _sha(mine[x.name.lower()]):
                p.files_kept.append(x.name)
        elif _sha(x) not in shas:
            p.files_new.append(x)
    wbs = [x for x in inc.folder.iterdir() if x.is_file() and x.suffix.lower() in (".xlsx", ".xlsm")]
    if wbs and not _workbook(ws) and not ws._workbooks():
        p.workbook_new = wbs[0]
    return p


def _plan_rows(p: Plan, ours: sqlite3.Connection, theirs: sqlite3.Connection) -> None:
    ro, rt = _rows(ours), _rows(theirs)
    _, ho = audit.expected_rows(ours)
    _, ht = audit.expected_rows(theirs)
    lo, lt = _last_entries(ours), _last_entries(theirs)
    for k in sorted(set(ro) | set(rt)):
        o, t = ro.get(k), rt.get(k)
        hash_o = audit.row_hash(o[2]) if o else None
        hash_t = audit.row_hash(t[2]) if t else None
        if hash_o == hash_t:
            continue
        table, rid = (o or t)[0], (o or t)[1]
        c = Change(table, rid, "", o[2] if o else None, t[2] if t else None, lo.get(k), lt.get(k))
        if o is None and k not in ho:            # made on their side
            c.kind = "new"
            p.take.append(c)
        elif t is None and k not in ht:          # made on ours
            p.kept += 1
        elif hash_t in ho.get(k, set()):         # we've had their version and moved on
            p.kept += 1
        elif hash_o in ht.get(k, set()):         # they've had ours and moved on
            c.kind = "remove" if t is None else "update"
            p.take.append(c)
        else:
            c.kind = "conflict"
            p.conflicts.append(c)
    have = {audit.content_id(dict(e)) for e in ours.execute("SELECT * FROM audit")}
    p.audit_new = [dict(e) for e in theirs.execute("SELECT * FROM audit ORDER BY id")
                   if audit.content_id(dict(e)) not in have]


# ---------------------------------------------------------------- apply
def _put(con: sqlite3.Connection, table: str, row: dict | None, rid: str) -> None:
    key = audit.TRACKED[table]
    if row is None:
        con.execute(f"DELETE FROM {table} WHERE {key} = ?", (rid,))  # noqa: S608
        return
    cols = list(row)
    exists = con.execute(f"SELECT 1 FROM {table} WHERE {key} = ?", (row[key],)).fetchone()  # noqa: S608
    if exists:
        con.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in cols if c != key)} WHERE {key} = ?",  # noqa: S608
                    [row[c] for c in cols if c != key] + [row[key]])
    else:
        con.execute(f"INSERT INTO {table}({', '.join(cols)}) VALUES({', '.join('?' for _ in cols)})",  # noqa: S608
                    [row[c] for c in cols])


def apply(ws: Workspace, inc: Incoming, p: Plan, choices: dict[str, str], user: str) -> dict:
    """choices: "table:id" -> "ours" | "theirs" for every conflict."""
    if not user:
        raise SyncError("Choose who you are first.")
    missing = [c.key for c in p.conflicts if choices.get(c.key) not in ("ours", "theirs")]
    if missing:
        raise SyncError("Choose which version to keep for every record changed on both computers.")
    backup = ws._backup_dir(f"before importing {Path(p.name).stem}")
    if ws.db_path.exists():
        src = sqlite3.connect(ws.db_path)
        dst = sqlite3.connect(backup / DB_FILE)
        src.backup(dst)
        src.close()
        dst.close()
    if ws.state_path.exists():
        shutil.copy2(ws.state_path, backup / STATE_FILE)
    info = {"from": p.name, "by": p.manifest.get("by", ""), "made": p.manifest.get("made", ""),
            "copy": p.manifest.get("replica", "")}
    result = {"backup": backup.name, "added": 0, "updated": 0, "conflicts": len(p.conflicts), "log": 0,
              "decisions": p.state_added, "statements": len(p.files_new), "workbook": bool(p.workbook_new)}

    if p.kind == "install" and p.their_db:
        src = sqlite3.connect(p.their_db)
        dst = sqlite3.connect(ws.db_path)
        src.backup(dst)
        src.close()
        dst.close()
        db = CoopDB(ws.db_path)
        try:
            with db.con:
                db.set_meta("replica", new_replica_code())       # this computer is a copy of its own
                audit.append(db.con, user, "merge", "records", "", f"set up from the backup {p.name}", None,
                             {**info, "install": True})
        finally:
            db.close()
        result["installed"] = True
    elif p.their_db and (p.take or p.conflicts or p.audit_new):
        take = p.take + [c for c in p.conflicts if choices[c.key] == "theirs"]
        db = ws.db()
        try:
            con = db.con
            with con:
                con.execute("PRAGMA defer_foreign_keys = ON")
                order = list(audit.TRACKED)
                for c in sorted(take, key=lambda c: (order.index(c.table), c.kind == "remove")):
                    _put(con, c.table, c.theirs, c.rid)
                    result["added" if c.kind == "new" else "updated"] += 1
                for e in p.audit_new:
                    audit.append(con, "", "", "", None, raw=e)
                result["log"] = len(p.audit_new)
                # make the log agree with the rows this merge touched (whichever side won)
                touched = {c.key for c in p.take + p.conflicts} | {
                    f"{e['entity']}:{e['entity_id']}" for e in p.audit_new if e["entity"] in audit.TRACKED}
                expected, _ = audit.expected_rows(con)
                by_key = {c.key: c for c in p.take + p.conflicts}
                for k in sorted(touched):
                    table, rid = k.split(":", 1)
                    row = audit.row_dict(con, table, rid)
                    if expected.get(k) != (audit.row_hash(row) if row is not None else None) and \
                            not (row is None and k not in expected):
                        c = by_key.get(k)
                        if c is not None and c.kind == "conflict" and choices.get(k) == "ours":
                            before, why = c.theirs, "kept this computer's version, not the backup's"
                        elif c is not None:
                            before, why = c.ours, "took the backup's version"
                        else:            # unchanged here; the log just needs to say so after the backup's entries
                            before, why = row, "unchanged by the merge"
                        audit.append(con, user, "merge", table, rid, f"{why} ({p.name})", before, row)
                audit.append(con, user, "merge", "records", "", f"merged the backup {p.name}", None,
                             {**info, **{k: result[k] for k in ("added", "updated", "conflicts", "log")}})
        finally:
            db.close()

    if p.state is not None:
        ws.state = p.state
    if p.files_new:
        (ws.folder / "statements").mkdir(parents=True, exist_ok=True)
        for f in p.files_new:
            shutil.copy2(f, ws.folder / "statements" / f.name)
    if p.workbook_new:
        shutil.copy2(p.workbook_new, ws.folder / p.workbook_new.name)
        if not ws.state.workbook:
            ws.state.workbook = p.workbook_new.name
    ws.save()
    ws.result = None
    return result


def _peso(v) -> str:
    from decimal import Decimal, InvalidOperation
    try:
        return f"₱{Decimal(str(v)):,.2f}"
    except (InvalidOperation, ValueError):
        return f"₱{v}"


def describe(c: Change) -> dict:
    """A plain-language view of one record for the conflict list."""
    r = c.ours or c.theirs or {}
    t = c.table
    if t == "transactions":
        amt = r.get("amount_in") if r.get("amount_in") not in (None, "", "0", "0.00") else r.get("amount_out")
        title = f"{r.get('type', '')} · {r.get('member') or ''} · {_peso(amt)} · {r.get('date') or r.get('date_raw') or ''}"
    elif t == "loans":
        title = f"{r.get('borrower', '')} · {_peso(r.get('principal'))} released {r.get('released', '')}"
    elif t in ("members", "users"):
        title = r.get("name", "")
    elif t == "settings":
        title = r.get("key", "")
    else:
        title = f"#{c.rid}"
    fields = []
    if c.ours and c.theirs:
        for k in c.ours:
            if c.ours.get(k) != c.theirs.get(k):
                fields.append({"field": k, "ours": c.ours.get(k), "theirs": c.theirs.get(k)})
    elif c.ours is None or c.theirs is None:
        fields.append({"field": "record", "ours": "exists" if c.ours else "removed",
                       "theirs": "exists" if c.theirs else "removed"})
    return {"key": c.key, "what": TABLE_LABEL.get(t, t), "title": title, "fields": fields,
            "ours": c.our_last, "theirs": c.their_last}
