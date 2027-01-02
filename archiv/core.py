"""Private, local archive. Relative paths below a single data root."""

import contextlib
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from .contracts import FileSize

BASE = Path(__file__).resolve().parent
BASIC = ("title", "party", "kind", "day", "reference", "amount", "currency", "due")

# Without them, questions about single documents read a whole table for each one. The background
# work asks all the time, so a full inbox kept the server busy even when nothing was to be done.
INDEXES = (
    "CREATE INDEX IF NOT EXISTS events_by_doc ON events(doc,action)",
    "CREATE INDEX IF NOT EXISTS imports_by_doc ON imports(doc)",
    "CREATE INDEX IF NOT EXISTS suggestions_by_doc ON suggestions(doc)",
    "CREATE INDEX IF NOT EXISTS grants_by_doc ON grants(doc)",
    # Only the few pages with a warning. In the table it stands behind the whole text of the page.
    "CREATE INDEX IF NOT EXISTS pages_with_warning ON pages(doc,version,warning) WHERE warning!=''",
)


def norm(text):
    return " ".join(nfkc(text).casefold().split())


def nfkc(text):
    """PDF text can contain ligatures such as U+FB02. The index needs plain letters."""
    return unicodedata.normalize("NFKC", text)


def refkey(text):
    return "".join(c for c in norm(text) if c.isalnum())


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sync_dir(folder):
    """Also takes a single file."""
    # Some systems only sync a file that is open for writing, and folders only for reading.
    fd = os.open(folder, os.O_RDONLY if os.path.isdir(folder) else os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def event(db, doc, action, detail="", actor="Archiv"):
    return db.execute(
        "INSERT INTO events(doc,actor,action,detail) VALUES (?,?,?,?)", (doc, actor, action, detail)
    ).lastrowid


def tags(db, doc):
    return [
        r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=? ORDER BY tag", (doc,))
    ]


# The tag of what was filed although the text does not name the type.
UNCHECKED = "Typ ungeprüft"


def type_checked(db, doc):
    """The owner has chosen a type."""
    db.execute("DELETE FROM document_tags WHERE doc=? AND tag=?", (doc, UNCHECKED))


def label(db, category, name):
    key = norm(name)
    if not key:
        return ""
    row = db.execute(
        "SELECT key FROM aliases WHERE category=? AND alias=?", (category, key)
    ).fetchone()
    key = row[0] if row else key
    db.execute(
        "INSERT OR IGNORE INTO labels(category,key,name) VALUES (?,?,?)",
        (category, key, name.strip()),
    )
    return db.execute(
        "SELECT name FROM labels WHERE category=? AND key=?", (category, key)
    ).fetchone()[0]


def update_meta(db, doc, meta, origin, confirmed=True):
    vals = {k: str(meta.get(k) or "").strip() for k in BASIC}
    if not vals["title"]:
        raise ValueError("Ein Titel fehlt.")
    for key in ("day", "due"):
        if vals[key]:
            vals[key] = datetime.strptime(vals[key], "%Y-%m-%d").date().isoformat()
    for key in ("party", "kind"):
        vals[key] = label(db, key, vals[key])
    db.execute(
        """UPDATE documents SET title=:title, party=:party,kind=:kind,day=:day,
        reference=:reference,refkey=:refkey,amount=:amount,currency=:currency,due=:due,
        confirmed=:confirmed,revision=revision+1 WHERE id=:doc""",
        dict(vals, refkey=refkey(vals["reference"]), confirmed=int(confirmed), doc=doc),
    )
    previous = {
        r[0]: r[1] for r in db.execute("SELECT tag,origin FROM document_tags WHERE doc=?", (doc,))
    }
    db.execute("DELETE FROM document_tags WHERE doc=?", (doc,))
    for name in meta.get("tags", []):
        name = label(db, "tag", name)
        if name:
            db.execute(
                "INSERT OR IGNORE INTO document_tags VALUES (?,?,?,?)",
                (doc, name, previous.get(name, origin), int(confirmed)),
            )
    index_metadata(db, doc, vals)


def apply_tag_delta(db, doc, previous, selected):
    for t in previous - selected:
        db.execute("DELETE FROM document_tags WHERE doc=? AND tag=?", (doc, t))
    for t in selected - previous:
        db.execute("INSERT INTO document_tags VALUES (?,?,'Manuell',1)", (doc, t))


def index_metadata(db, doc, vals):
    db.execute("DELETE FROM meta_fts WHERE doc=?", (doc,))
    more = [vals[k] for k in ("kind", "day", "reference", "amount", "currency", "due")] + tags(
        db, doc
    )
    db.execute(
        "INSERT INTO meta_fts VALUES (?,?,?,?)",
        (doc, nfkc(vals["title"]), nfkc(vals["party"]), nfkc(" ".join(more))),
    )


def change_summary(db, doc, body, source):
    db.execute("DELETE FROM summaries_fts WHERE rowid=?", (doc,))
    if body.strip():
        db.execute(
            "INSERT INTO summaries_fts(rowid,body,source) VALUES (?,?,?)",
            (doc, body.strip(), source),
        )


def change_description(db, doc, body, source):
    db.execute("DELETE FROM photos_fts WHERE rowid=?", (doc,))
    if body.strip():
        db.execute(
            "INSERT INTO photos_fts(rowid,body,source) VALUES (?,?,?)", (doc, body.strip(), source)
        )


def normalize_index(db):
    """Update index rows written by earlier versions. Stored pages stay untouched."""
    db.create_function("nfkc", 1, nfkc, deterministic=True)
    db.execute("UPDATE pages_fts SET body=nfkc(body) WHERE body!=nfkc(body)")
    db.execute(
        """UPDATE meta_fts SET title=nfkc(title),party=nfkc(party),other=nfkc(other)
        WHERE title!=nfkc(title) OR party!=nfkc(party) OR other!=nfkc(other)"""
    )


def activate(db, doc, ver):
    db.create_function("nfkc", 1, nfkc, deterministic=True)
    db.execute("DELETE FROM pages_fts WHERE doc=?", (doc,))
    db.execute(
        "INSERT INTO pages_fts SELECT doc,number,nfkc(text) FROM pages WHERE doc=? AND version=?",
        (doc, ver),
    )
    db.execute(
        "INSERT INTO pages_fts SELECT doc,NULL,nfkc(body) FROM legacy_text WHERE doc=?", (doc,)
    )
    db.execute("UPDATE documents SET version=?,revision=revision+1 WHERE id=?", (ver, doc))


class Archive:
    def __init__(self, path=None):
        self.home = (
            Path(path or os.environ.get("ARCHIV_HOME", Path.home() / ".dokumentenarchiv"))
            .expanduser()
            .resolve()
        )
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.home.stat().st_mode & 0o077:
            raise PermissionError("Privates Datenverzeichnis mit Modus 0700 erforderlich.")
        self.db = self.home / "archiv.sqlite"
        # Loaded here, because its parts need this module.
        from . import (
            checks,
            copies,
            edits,
            fullscan,
            history,
            i18n,
            sheets,
            summaries,
            usage,
            vault,
        )
        from .progress import Progress

        self.progress = Progress()
        self.pace = fullscan.Pace()
        for folder in ("originale", "ableitungen", "tmp", vault.FOLDER):
            (self.home / folder).mkdir(mode=0o700, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 5:
                raise RuntimeError("Datenbank benötigt eine neuere Programmversion.")
            if version < 5:
                db.executescript((BASE / "schema.sql").read_text())
            if version == 0:
                for name in (
                    "Rechnung",
                    "Vertrag",
                    "Bescheid",
                    "Kontoauszug",
                    "Schreiben",
                    "Mahnung",
                ):
                    label(db, "kind", name)
                for name in ("Wohnen", "Mobilität", "Gesundheit", "Steuer"):
                    label(db, "tag", name)
                db.execute("UPDATE labels SET favorite=1 WHERE category='tag'")
                i18n.save(db, i18n.FIRST)
            db.execute(
                """CREATE TABLE IF NOT EXISTS twins (a INTEGER, b INTEGER,
                kept INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(a,b))"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS twin_checks (doc INTEGER PRIMARY KEY,
                version INTEGER NOT NULL, method INTEGER NOT NULL)"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS filing_checks (doc INTEGER PRIMARY KEY,
                version INTEGER NOT NULL, method INTEGER NOT NULL)"""
            )
            db.execute(usage.TABLE)
            db.execute(usage.LAST)
            db.execute(edits.TABLE)
            db.execute(checks.TABLE)
            db.execute(copies.TABLE)
            db.execute(sheets.TABLE)
            db.execute(summaries.TABLE)
            db.execute(history.TABLE)
            db.execute(history.CHANGES)
            db.execute(fullscan.TABLE)
            db.execute(fullscan.MARKS)
            db.execute(fullscan.SERVED)
            db.execute(fullscan.PROPOSALS)
            for index in INDEXES:
                db.execute(index)
            for table in vault.TABLES:
                db.execute(table)
            edits.adopt(db)
            # Documents for which the owner wants a second opinion of the AI.
            db.execute("CREATE TABLE IF NOT EXISTS ai_requests (doc INTEGER PRIMARY KEY)")
            # A restored database arrives without the journal mode from the schema.
            db.commit()
            db.execute("PRAGMA journal_mode=WAL")

    @contextlib.contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.db, timeout=12)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    def limit(self):
        with self.connect() as db:
            return FileSize.load(db)

    def ingest(
        self,
        stream,
        name,
        source="Upload",
        *,
        trusted=True,
        expected=None,
        mail_meta=None,
        revive=True,
        limit=None,
        modified=None,
    ):
        """Store an original once. A deliberate re-import returns it from the trash.

        modified is the date of the file outside, in seconds, if it is known.
        """
        from . import history, vault

        limit = limit or self.limit()
        name = Path(name).name[:240]
        ext = Path(name).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", ext):
            ext = ".bin"
        with tempfile.TemporaryDirectory(dir=self.home / "tmp") as work:
            part = Path(work) / "input"
            h = hashlib.sha256()
            with part.open("xb") as f:
                while block := stream.read(1024 * 1024):
                    limit.check(f.tell() + len(block))
                    h.update(block)
                    f.write(block)
                f.flush()
                os.fsync(f.fileno())
                size = f.tell()
            sha = h.hexdigest()
            limit.check(size)
            if expected and sha != expected:
                raise ValueError("Datei während der Übernahme verändert.")
            with self.connect(True) as db:
                row = db.execute("SELECT id FROM documents WHERE sha=?", (sha,)).fetchone()
                if row:
                    doc = row[0]
                    target = self.original(db, doc)
                    if not target.is_file() or checksum(target) != sha:
                        raise ValueError("Vorhandenes Original fehlt oder ist verändert.")
                    status = "Duplikat"
                    if db.execute("SELECT 1 FROM trash WHERE doc=?", (doc,)).fetchone():
                        if revive:
                            # Access stays withdrawn and the filing needs a new confirmation.
                            status = "Aus Papierkorb zurückgeholt"
                            db.execute("DELETE FROM trash WHERE doc=?", (doc,))
                            db.execute(
                                "UPDATE documents SET state='inbox',revision=revision+1 WHERE id=?",
                                (doc,),
                            )
                        else:
                            status = "Duplikat im Papierkorb"
                else:
                    status = "Gespeichert"
                    rel = f"originale/{sha}{ext}"
                    target = self.home / rel
                    if target.exists():
                        if checksum(target) != sha:
                            raise ValueError("Prüfsumme des Originalpfads stimmt nicht.")
                    else:
                        part.chmod(0o400)
                        os.link(part, target)
                        sync_dir(target.parent)
                    doc = db.execute(
                        """INSERT INTO documents(id,sha,name,ext,imported,title) VALUES (?,?,?,?,?,?)""",
                        (
                            vault.next_document(db),
                            sha,
                            name,
                            ext,
                            datetime.now(UTC).isoformat(),
                            name,
                        ),
                    ).lastrowid
                    db.execute(
                        "INSERT INTO files VALUES (?,?,?,?,?,?)",
                        (doc, "original", 0, rel, sha, size),
                    )
                    db.execute(
                        "INSERT INTO jobs(doc,state) VALUES (?,?)",
                        (doc, "queued" if trusted else "quarantine"),
                    )
                    if mail_meta is None:
                        update_meta(db, doc, {"title": Path(name).stem}, "Import", False)
                    else:
                        update_meta(db, doc, mail_meta, "Mailregel", True)
                db.execute(
                    "INSERT INTO imports(doc,source,sha,status) VALUES (?,?,?,?)",
                    (doc, source, sha, status),
                )
                event(db, doc, status)
                history.remember(db, doc, modified)
                return doc, status

    def original(self, db, doc):
        row = db.execute(
            "SELECT path FROM files WHERE doc=? AND role='original'", (doc,)
        ).fetchone()
        if not row:
            raise LookupError("Kein Dokument.")
        return self.home / row[0]

    def clean_tmp(self, age=86400):
        """Remove plaintext work copies left by a crash. Running jobs are far younger."""
        for path in (self.db.parent / "tmp").iterdir():
            with contextlib.suppress(FileNotFoundError):
                if (
                    path.name.startswith("tmp")
                    and path.is_dir()
                    and not path.is_symlink()
                    and time.time() - path.lstat().st_mtime > age
                ):
                    shutil.rmtree(path)

    def reconcile(self):
        from . import vault

        # First, otherwise a deletion that was interrupted would look like a lost original.
        vault.sweep(self)
        with self.connect(True) as db:
            normalize_index(db)
            known = {r[0] for r in db.execute("SELECT path FROM files WHERE role='original'")}
            for path in (self.home / "originale").iterdir():
                if (
                    str(path.relative_to(self.home)) not in known
                    and path.is_file()
                    and not path.is_symlink()
                ):
                    if (
                        re.fullmatch(r"[a-f0-9]{64}\.[a-z0-9]{1,10}", path.name)
                        and checksum(path) == path.stem
                    ):
                        cur = db.execute(
                            "INSERT OR IGNORE INTO documents(id,sha,name,ext,imported,title) VALUES (?,?,?,?,?,?)",
                            (
                                vault.next_document(db),
                                path.stem,
                                path.name,
                                path.suffix,
                                datetime.now(UTC).isoformat(),
                                "Wiedergefundenes Original",
                            ),
                        )
                        if cur.rowcount:
                            doc = cur.lastrowid
                            db.execute(
                                "INSERT INTO files VALUES (?,?,?,?,?,?)",
                                (
                                    doc,
                                    "original",
                                    0,
                                    str(path.relative_to(self.home)),
                                    path.stem,
                                    path.stat().st_size,
                                ),
                            )
                            db.execute(
                                "INSERT INTO jobs(doc,state) VALUES (?,'quarantine')", (doc,)
                            )
                            update_meta(
                                db,
                                doc,
                                {"title": "Wiedergefundenes Original"},
                                "Startprüfung",
                                False,
                            )
                            event(db, doc, "Nach Abbruch wiedergefunden")
                            continue
                    event(db, None, "Verwaistes Original", path.name)
            for doc, path in db.execute("SELECT doc,path FROM files WHERE role='original'"):
                if not (self.home / path).is_file():
                    db.execute(
                        "UPDATE jobs SET state='error', error='Original fehlt' WHERE doc=?", (doc,)
                    )

    def detail(self, doc):
        from .edits import turns
        from .twins import partners

        with self.connect() as db:
            row = db.execute(
                """SELECT d.*,j.state job,j.error FROM documents d JOIN jobs j ON d.id=j.doc WHERE d.id=?""",
                (doc,),
            ).fetchone()
            if not row:
                raise LookupError("Dokument nicht gefunden.")
            data = dict(row)
            data.pop("legacy_json")
            summary = db.execute(
                "SELECT body,source FROM summaries_fts WHERE rowid=?", (doc,)
            ).fetchone()
            data["summary"], data["summary_source"] = tuple(summary) if summary else ("", "")
            photo = db.execute(
                "SELECT body,source FROM photos_fts WHERE rowid=?", (doc,)
            ).fetchone()
            data["description"], data["description_source"] = tuple(photo) if photo else ("", "")
            data["tags"] = tags(db, doc)
            data["pages"] = [
                dict(r)
                for r in db.execute(
                    "SELECT number,source,warning FROM pages WHERE doc=? AND version=? ORDER BY number",
                    (doc, row["version"]),
                )
            ]
            data["turns"] = turns(db, doc, row["version"])
            data["suggestions"] = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM suggestions WHERE doc=? AND version=?", (doc, row["version"])
                )
            ]
            data["versions"] = [
                r[0]
                for r in db.execute(
                    "SELECT DISTINCT version FROM pages WHERE doc=? ORDER BY version DESC", (doc,)
                )
            ]
            data["files"] = [
                r[0]
                for r in db.execute(
                    "SELECT role FROM files WHERE doc=? AND (version=0 OR version=?)",
                    (doc, row["version"]),
                )
            ]
            data["similar"] = partners(db, doc)
            return data

    def gallery_tags(self, ids=(), *, revisions=None, add=(), remove=()):
        """Read a selection or atomically apply only explicit tag changes."""
        from . import history

        writing = revisions is not None
        with self.connect(writing) as db:
            if writing and (not (add or remove) or any(not norm(t) for t in [*add, *remove])):
                raise ValueError("Bitte mindestens einen Tag auswählen.")
            additions = {label(db, "tag", t) for t in add} if writing else set()
            removals = set(remove)
            if {norm(t) for t in additions} & {norm(t) for t in removals}:
                raise ValueError("Ein Tag kann nur hinzugefügt oder entfernt werden.")
            snapshot = []
            changed = 0
            for doc in revisions if writing else dict.fromkeys(ids):
                row = db.execute(
                    "SELECT d.*, j.state job FROM documents d JOIN jobs j ON d.id=j.doc WHERE d.id=?",
                    (doc,),
                ).fetchone()
                if not row or row["job"] in ("queued", "working", "quarantine"):
                    raise ValueError(
                        f"D-{doc} ist gerade nicht bearbeitbar. Bitte aus der Auswahl nehmen."
                    )
                current = tags(db, doc)
                if not writing:
                    snapshot.append({"id": doc, "revision": row["revision"], "tags": current})
                    continue
                if revisions.get(doc) != row["revision"]:
                    raise ValueError(
                        f"D-{doc} wurde geändert. Nichts gespeichert. Bitte den Dialog neu öffnen."
                    )
                previous = set(current)
                selected = (previous | additions) - removals
                if previous == selected:
                    continue
                if len(selected) > 200:
                    raise ValueError(f"D-{doc} hätte mehr als 200 Tags. Nichts gespeichert.")
                before = history.state(db, doc)
                apply_tag_delta(db, doc, previous, selected)
                db.execute("UPDATE documents SET revision=revision+1 WHERE id=?", (doc,))
                index_metadata(db, doc, row)
                edited = event(db, doc, "Bearbeitet", "Galerie · Tags", "Nutzer")
                history.note(db, doc, edited, before)
                changed += 1
            return {"changed": changed} if writing else {"items": snapshot}

    def edit_gallery(self, doc, revision, title, tags, *, editor=None):
        """Edit just the gallery fields without confirming other metadata."""
        from . import history

        title = title.strip()
        if not title:
            raise ValueError("Bitte einen Titel eingeben.")
        with self.connect(True) as db:
            row = db.execute(
                "SELECT d.*, j.state job FROM documents d JOIN jobs j ON d.id=j.doc WHERE d.id=?",
                (doc,),
            ).fetchone()
            if (
                editor is not None
                and not db.execute(
                    """SELECT 1 FROM permissions p join accounts a using(login)
                WHERE p.doc=? and login=? and editable=1 and active=1 and role='editor'
                and generation=? and p.doc not in (select doc from trash)""",
                    (doc, *editor),
                ).fetchone()
            ):
                raise LookupError
            if not row or row["revision"] != revision:
                raise ValueError("Dokument wurde geändert. Bitte neu öffnen.")
            if row["job"] in ("queued", "working", "quarantine"):
                raise ValueError("Zuerst die Verarbeitung abschließen.")
            before = history.state(db, doc)
            db.execute("UPDATE documents SET title=?,revision=revision+1 WHERE id=?", (title, doc))
            selected = {label(db, "tag", t) for t in tags} - {""}
            previous = {
                r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=?", (doc,))
            }
            if editor is not None:
                # Such a tag would open the document to an agent. Only the owner grants access.
                from .search import agent_tags

                if {norm(t) for t in selected - previous} & agent_tags(db):
                    raise ValueError(
                        "Dieser Tag regelt den Zugriff eines Agenten. "
                        "Nur der Administrator kann ihn vergeben."
                    )
            apply_tag_delta(db, doc, previous, selected)
            index_metadata(db, doc, dict(row) | {"title": title})
            edited = event(
                db,
                doc,
                "Bearbeitet",
                "Galerie · Titel und Tags" + (" · " + editor[0] if editor else ""),
                "Nutzer",
            )
            history.note(db, doc, edited, before)

    def save(self, doc, meta, revision, action="filed", note=""):
        from . import history

        with self.connect(True) as db:
            row = db.execute(
                "SELECT revision,version,sha,kind FROM documents WHERE id=?", (doc,)
            ).fetchone()
            if not row or row[0] != revision:
                raise ValueError("Das Dokument wurde inzwischen geändert. Bitte neu öffnen.")
            if action == "held" and not note.strip():
                raise ValueError("Bitte einen Grund angeben.")
            if action not in ("filed", "held", "inbox"):
                raise ValueError("Ungültiger Status.")
            job = db.execute("SELECT state,error FROM jobs WHERE doc=?", (doc,)).fetchone()
            if job[0] in ("working", "queued", "quarantine"):
                raise ValueError("Zuerst die Verarbeitung abschließen.")
            before = history.state(db, doc)
            update_meta(db, doc, meta, "Manuell")
            if meta.get("kind") is not None and meta["kind"] != row["kind"]:
                type_checked(db, doc)
            if meta.get("summary") is not None:
                saved = db.execute(
                    "SELECT body FROM summaries_fts WHERE rowid=?", (doc,)
                ).fetchone()
                if meta["summary"].strip() != (saved[0] if saved else ""):
                    change_summary(db, doc, meta["summary"], "Manuell")
            if meta.get("description") is not None:
                saved = db.execute("SELECT body FROM photos_fts WHERE rowid=?", (doc,)).fetchone()
                if meta["description"].strip() != (saved[0] if saved else ""):
                    change_description(db, doc, meta["description"], "Manuell")
            if action == "filed" and job[0] == "error":
                path = self.original(db, doc)
                if not path.is_file() or checksum(path) != row["sha"]:
                    raise ValueError("Original fehlt oder ist verändert. Sicherung prüfen.")
                db.execute(
                    "UPDATE documents SET warning=? WHERE id=?",
                    ("Manuell bestätigt · " + job[1], doc),
                )
                db.execute("UPDATE jobs SET state='done',error='' WHERE doc=?", (doc,))
            db.execute("UPDATE documents SET state=?,note=? WHERE id=?", (action, note, doc))
            for s in db.execute(
                "SELECT rowid,field,value FROM suggestions WHERE doc=? AND version=?", (doc, row[1])
            ).fetchall():
                value = meta.get(s["field"])
                ok = s["value"] in value if isinstance(value, list) else value == s["value"]
                db.execute(
                    "UPDATE suggestions SET decision=? WHERE rowid=?",
                    ("accepted" if ok else "rejected", s[0]),
                )
            edited = event(db, doc, "Bearbeitet", action, "Nutzer")
            history.note(db, doc, edited, before)
