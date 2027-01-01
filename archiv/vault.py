"""The vault: files and notes that only the browser of the owner can read.

The browser encrypts everything before it sends it, see static/vault.js. This module stores the
result and never sees a password, a key or the name of a file. What moves here from the archive
disappears there for good, with its original, its text and its history of values.
"""

import base64
import binascii
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from .contracts import Contract
from .core import checksum, event, sync_dir

TABLES = (
    """CREATE TABLE IF NOT EXISTS vault (id INTEGER PRIMARY KEY CHECK(id=1), keys TEXT NOT NULL,
    revision INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS vault_entries (id TEXT PRIMARY KEY, body TEXT NOT NULL,
    revision INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS vault_files (id TEXT PRIMARY KEY,
    entry TEXT NOT NULL REFERENCES vault_entries, path TEXT NOT NULL, sha TEXT NOT NULL,
    size INTEGER NOT NULL)""",
    # Keeps the number of a deleted document from being used again. paths is what is still on disk.
    """CREATE TABLE IF NOT EXISTS erased (doc INTEGER PRIMARY KEY, sha TEXT NOT NULL,
    at INTEGER NOT NULL, paths TEXT NOT NULL)""",
)
FOLDER = "tresor"
# One encrypted piece of a file, with the proof of AES-GCM. The browser sends piece by piece.
PIECE = 4 * 1024**2 + 16
BODY = 3 * 1024**2
MOST = 512 * 1024**2
ROOM = 512 * 1024**2
DAY = 24 * 3600
NAME = r"^[0-9a-f]{32}$"
MOVED = "In den Tresor verschoben und hier gelöscht"
CHANGED = "Der Tresor wurde inzwischen an anderer Stelle geändert. Lade die Seite neu."


def secret(value, least, most):
    try:
        size = len(base64.b64decode(value, validate=True))
    except (binascii.Error, ValueError):
        size = 0
    if not least <= size <= most:
        raise ValueError("Ungültige Angaben zum Tresor.")
    return value


class Keys(Contract):
    """The key of the vault, locked once with the password and once with the recovery key."""

    format: Literal[1]
    rounds: int = Field(strict=True, ge=600_000, le=10_000_000)
    salt: str = Field(max_length=100)
    password: str = Field(max_length=200)
    recovery: str = Field(max_length=200)

    @field_validator("salt")
    @classmethod
    def random(cls, value):
        return secret(value, 16, 64)

    @field_validator("password", "recovery")
    @classmethod
    def locked(cls, value):
        # Nonce, key and proof
        return secret(value, 60, 60)


class Lock(Contract):
    revision: int = Field(ge=0, strict=True)
    keys: Keys


class Entry(Contract):
    """revision is the one this body replaces. 0 creates the entry."""

    revision: int = Field(ge=0, strict=True)
    body: str = Field(max_length=BODY)
    files: dict[str, int] = Field(max_length=200)

    @field_validator("body")
    @classmethod
    def encrypted(cls, value):
        return secret(value, 28, BODY)

    @field_validator("files")
    @classmethod
    def names(cls, value):
        for name in value:
            named(name)
        return value


class Documents(Contract):
    ids: list[int] = Field(min_length=1, max_length=100)


class Moved(Contract):
    entry: str = Field(pattern=NAME)
    revisions: dict[int, int] = Field(min_length=1, max_length=100)


def named(name):
    """Names come from the browser and become part of a path."""
    if not re.fullmatch(NAME[1:-1], name):
        raise LookupError
    return name


def folder(store):
    return store.home / FOLDER


def part(store, name):
    return folder(store) / f"{named(name)}.part"


def report(store, db):
    from . import integrity

    row = db.execute("SELECT keys,revision FROM vault").fetchone()
    return {
        "keys": json.loads(row["keys"]) if row else None,
        "revision": row["revision"] if row else 0,
        "entries": [dict(r) for r in db.execute("SELECT id,body,revision FROM vault_entries")],
        "limit": store.limit().megabytes,
        "sealed": integrity.ROOT.exists(),
    }


def lock(db, item):
    """The first keys, or the same key with a new password."""
    row = db.execute("SELECT revision FROM vault").fetchone()
    if (row[0] if row else 0) != item.revision:
        raise ValueError(CHANGED)
    db.execute(
        "INSERT OR REPLACE INTO vault VALUES (1,?,?)",
        (item.keys.model_dump_json(), item.revision + 1),
    )
    event(db, None, "Tresorschlüssel geändert" if row else "Tresor eingerichtet", actor="Nutzer")


def receive(store, name, offset, piece):
    """Add one piece. A repeated one after a broken connection is fine."""
    target = part(store, name)
    size = target.stat().st_size if target.is_file() else 0
    if not piece or len(piece) > PIECE or offset % PIECE or offset > size:
        raise ValueError("Die Übertragung ist unvollständig. Versuche es noch einmal.")
    # The browser knows the limit of the owner. Documents from before it was lowered may still move.
    if offset + len(piece) > MOST:
        raise ValueError("Datei zu groß.")
    if shutil.disk_usage(folder(store)).free < ROOM:
        raise ValueError("Auf dem Server ist zu wenig Speicherplatz frei.")
    with open(target, "r+b" if size else "wb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.seek(offset)
        f.truncate()
        f.write(piece)


def save(store, name, item):
    """Create or change an entry. Files it no longer names are deleted."""
    named(name)
    with store.connect(True) as db:
        if not db.execute("SELECT 1 FROM vault").fetchone():
            raise ValueError("Richte zuerst den Tresor ein.")
        row = db.execute("SELECT revision FROM vault_entries WHERE id=?", (name,)).fetchone()
        if (row[0] if row else 0) != item.revision:
            raise ValueError(CHANGED)
        db.execute(
            """INSERT INTO vault_entries VALUES (?,?,?)
            ON CONFLICT(id) DO UPDATE SET body=excluded.body,revision=excluded.revision""",
            (name, item.body, item.revision + 1),
        )
        known = {
            r["id"]: r["path"]
            for r in db.execute("SELECT id,path FROM vault_files WHERE entry=?", (name,))
        }
        for file, size in item.files.items():
            if file in known:
                continue
            source = part(store, file)
            if not source.is_file() or source.stat().st_size != size:
                raise ValueError("Die Übertragung ist unvollständig. Versuche es noch einmal.")
            target = source.with_suffix(".bin")
            if target.exists():
                raise ValueError(CHANGED)
            sync_dir(source)
            # Stays as it is if the rest fails. Nobody knows it then, and sweep() removes it.
            source.rename(target)
            db.execute(
                "INSERT INTO vault_files VALUES (?,?,?,?,?)",
                (file, name, str(target.relative_to(store.home)), checksum(target), size),
            )
        sync_dir(folder(store))
        gone = [file for file in known if file not in item.files]
        db.executemany("DELETE FROM vault_files WHERE id=?", [(file,) for file in gone])
    unlink(store, [known[file] for file in gone])
    return item.revision + 1


def remove(store, name, revision):
    with store.connect(True) as db:
        row = db.execute("SELECT revision FROM vault_entries WHERE id=?", (name,)).fetchone()
        if not row:
            raise LookupError
        if row[0] != revision:
            raise ValueError(CHANGED)
        paths = [r[0] for r in db.execute("SELECT path FROM vault_files WHERE entry=?", (name,))]
        db.execute("DELETE FROM vault_files WHERE entry=?", (name,))
        db.execute("DELETE FROM vault_entries WHERE id=?", (name,))
    unlink(store, paths)


def stored(store, db, name):
    row = db.execute("SELECT path FROM vault_files WHERE id=?", (name,)).fetchone()
    if not row or not (store.home / row[0]).is_file():
        raise LookupError
    return store.home / row[0]


def reset(store):
    """Password and recovery key are lost. Only the command line can do this."""
    with store.connect(True) as db:
        count = db.execute("SELECT count(*) FROM vault_entries").fetchone()[0]
        paths = [r[0] for r in db.execute("SELECT path FROM vault_files")]
        for table in ("vault_files", "vault_entries", "vault"):
            db.execute(f"DELETE FROM {table}")
        event(db, None, "Tresor gelöscht", actor="Nutzer")
    unlink(store, paths)
    return count


def unlink(store, paths):
    for path in paths:
        (store.home / path).unlink(missing_ok=True)


# From the archive into the vault


def related(db, doc):
    """Other documents that show the same sheets: duplicates and scans that were taken apart."""
    found = {r[0] for r in db.execute("SELECT a+b-? FROM twins WHERE ? IN (a,b)", (doc, doc))}
    action = "Aus Blättern zusammengestellt"
    for (detail,) in db.execute(
        "SELECT detail FROM events WHERE doc=? AND action=?", (doc, action)
    ).fetchall():
        found |= {int(n) for n in re.findall(r"D-(\d+) S\.", detail)}
    found |= {
        r[0]
        for r in db.execute(
            "SELECT doc FROM events WHERE action=? AND (', '||detail) LIKE ?",
            (action, f"%, D-{doc} S.%"),
        )
    }
    return sorted(found - {doc})


def candidates(db, ids):
    """What the browser needs to move these documents, and where else their content is."""
    items = []
    for doc in dict.fromkeys(ids):
        row = db.execute(
            """SELECT d.id,d.title,d.name,d.ext,d.sha,d.party,d.kind,d.day,d.reference,d.amount,
            d.currency,d.due,d.note,d.revision,d.version,j.state job,f.size,
            EXISTS(SELECT 1 FROM trash WHERE doc=d.id) trash
            FROM documents d JOIN jobs j ON j.doc=d.id
            JOIN files f ON f.doc=d.id AND f.role='original' WHERE d.id=?""",
            (doc,),
        ).fetchone()
        if not row:
            continue
        item = dict(row)
        item["busy"] = row["job"] in ("queued", "working")
        for key, table in (("summary", "summaries_fts"), ("description", "photos_fts")):
            text = db.execute(f"SELECT body FROM {table} WHERE rowid=?", (doc,)).fetchone()
            item[key] = text[0] if text else ""
        item["tags"] = [
            r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=? ORDER BY 1", (doc,))
        ]
        item["previews"] = [
            r[0]
            for r in db.execute(
                """SELECT role FROM files WHERE doc=? AND version=? AND role LIKE 'preview-%'
                ORDER BY cast(substr(role,9) AS INTEGER)""",
                (doc, row["version"]),
            )
        ]
        item["related"] = [
            dict(r)
            for other in related(db, doc)
            for r in db.execute(
                """SELECT id,title,EXISTS(SELECT 1 FROM trash WHERE doc=documents.id) trash
                FROM documents WHERE id=?""",
                (other,),
            )
        ]
        items.append(item)
    return items


def erase(store, item):
    """Delete documents for good after the browser has read them back from the vault."""
    from . import twins

    with store.connect(True) as db:
        # Overwrites the text in the database instead of only releasing its place.
        db.execute("PRAGMA secure_delete=ON")
        if not db.execute("SELECT 1 FROM vault_entries WHERE id=?", (item.entry,)).fetchone():
            raise ValueError("Der Eintrag im Tresor fehlt. Im Archiv wurde nichts gelöscht.")
        for doc, revision in item.revisions.items():
            row = db.execute(
                """SELECT d.revision,j.state FROM documents d JOIN jobs j ON j.doc=d.id
                WHERE d.id=?""",
                (doc,),
            ).fetchone()
            if not row or row[0] != revision or row[1] in ("queued", "working"):
                raise ValueError(
                    f"D-{doc} wurde geändert oder ist in Arbeit. Im Archiv wurde nichts gelöscht."
                )
        others = {
            other
            for doc in item.revisions
            for other in (*twins.partners(db, doc, trash=True), *twins.namesakes(db, doc))
        }
        for doc in item.revisions:
            forget(db, doc)
            event(db, doc, MOVED, actor="Nutzer")
        twins.settle(db, sorted(others - set(item.revisions)))
        # The search index keeps deleted words until its parts are merged.
        for index in ("pages_fts", "meta_fts", "summaries_fts", "photos_fts"):
            db.execute(f"INSERT INTO {index}({index}) VALUES ('optimize')")
    sweep(store)
    with store.connect() as db:
        db.commit()
        # The journal still holds the pages from before. Readers can delay this, then it comes later.
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"erased": len(item.revisions)}


def forget(db, doc):
    """Every row about this document, except for the signed events. They name no content."""
    sha, party = db.execute("SELECT sha,party FROM documents WHERE id=?", (doc,)).fetchone()
    paths = [r[0] for r in db.execute("SELECT path FROM files WHERE doc=?", (doc,))]
    names = [
        ("party", party),
        *(("tag", r[0]) for r in db.execute("SELECT tag FROM document_tags WHERE doc=?", (doc,))),
    ]
    db.execute(
        "INSERT INTO erased VALUES (?,?,?,?)", (doc, sha, int(time.time()), json.dumps(paths))
    )
    db.execute(
        "DELETE FROM event_changes WHERE event IN (SELECT id FROM events WHERE doc=?)", (doc,)
    )
    for table in ("summaries_fts", "photos_fts"):
        db.execute(f"DELETE FROM {table} WHERE rowid=?", (doc,))
    db.execute("DELETE FROM twins WHERE ? IN (a,b)", (doc,))
    db.execute("DELETE FROM settings WHERE key LIKE ?", (f"rotation:{doc}:%",))
    for table in (
        "pages_fts", "meta_fts", "pages", "files", "document_tags", "jobs", "suggestions",
        "imports", "grants", "permissions", "trash", "legacy_text", "twin_checks",
        "filing_checks", "page_edits", "file_dates", "digests", "check_finds", "scan_docs",
        "scan_marks", "scan_served", "ai_requests",
    ):  # fmt: skip
        db.execute(f"DELETE FROM {table} WHERE doc=?", (doc,))
    db.execute("DELETE FROM documents WHERE id=?", (doc,))
    # A sender or tag that only this document had says something about it.
    for category, name in names:
        used = (
            "SELECT 1 FROM documents WHERE party=?"
            if category == "party"
            else "SELECT 1 FROM document_tags WHERE tag=?"
        )
        if name and not db.execute(used, (name,)).fetchone():
            db.execute(
                """DELETE FROM labels WHERE category=? AND name=? AND favorite=0 AND NOT EXISTS
                (SELECT 1 FROM aliases a WHERE a.category=labels.category AND a.key=labels.key)""",
                (category, name),
            )


def erased(db, sha):
    """Nothing that repeats itself, like a mail rule, may bring such a document back."""
    return bool(db.execute("SELECT 1 FROM erased WHERE sha=?", (sha,)).fetchone())


def next_document(db):
    """Links, events and signed lists still name the number of a deleted document."""
    return db.execute(
        """SELECT 1+max(coalesce((SELECT max(id) FROM documents),0),
        coalesce((SELECT max(doc) FROM erased),0))"""
    ).fetchone()[0]


def sweep(store):
    """Delete the files of erased documents, also after a crash, and abandoned uploads."""
    with store.connect(True) as db:
        known = {r[0] for r in db.execute("SELECT path FROM files")}
        for doc, paths in db.execute("SELECT doc,paths FROM erased WHERE paths!='[]'").fetchall():
            # The same file may have been imported once more on purpose.
            unlink(store, [path for path in json.loads(paths) if path not in known])
            shutil.rmtree(store.home / "ableitungen" / str(doc), ignore_errors=True)
            db.execute("UPDATE erased SET paths='[]' WHERE doc=?", (doc,))
        kept = {Path(r[0]).name for r in db.execute("SELECT path FROM vault_files")}
        for path in folder(store).iterdir():
            old = time.time() - path.lstat().st_mtime > DAY
            ours = re.fullmatch(r"[0-9a-f]{32}\.(bin|part)", path.name)
            if ours and old and path.name not in kept:
                path.unlink(missing_ok=True)
