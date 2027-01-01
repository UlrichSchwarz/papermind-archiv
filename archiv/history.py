"""When a document was made, imported and changed, and what has happened to it since."""

import json
import re
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from .core import BASIC, checksum, tags
from .isolation import read_file, sandbox

# modified comes with the import, the others are read from the file itself.
TABLE = """CREATE TABLE IF NOT EXISTS file_dates (doc INTEGER PRIMARY KEY,
modified TEXT NOT NULL DEFAULT '', made TEXT NOT NULL DEFAULT '', altered TEXT NOT NULL DEFAULT '',
method INTEGER NOT NULL DEFAULT 0)"""
# Values before and after an event. The events themselves are signed and keep their form.
CHANGES = """CREATE TABLE IF NOT EXISTS event_changes (event INTEGER PRIMARY KEY,
fields TEXT NOT NULL)"""
# Raise it to read the dates of all files once more.
METHOD = 1
SHOWN = 300
LONG = 200
STATES = {"filed": "Abgelegt", "held": "Zurückgestellt", "inbox": "Eingang"}
LEVELS = {"text": "Metadaten und Text", "metadata": "Metadaten", "none": "Gesperrt"}
RIGHTS = {"read": "Lesen", "edit": "Bearbeiten", "none": "Gesperrt"}
OWN = "actor IN ('Archiv','Nutzer')"
# These say something about the document without changing it.
SILENT = (
    "Gespeichert",
    "Duplikat",
    "Duplikat im Papierkorb",
    "Scanner quittiert",
    "Nach Abbruch wiedergefunden",
    "Paperless-Übernahme",
    "Rückimport",
    "Verarbeitung angefordert",
    "Fehler",
    "KI-Prüfung erforderlich",
    "Integritätsalarm",
    "Dublette · beide behalten",
    "Dokumentrecht geändert",
    "Workflow · Leserecht vergeben",
    "Komplettscan ohne Ergebnis",
)


def plausible(stamp):
    """Devices without a set clock write years like 1970."""
    known = stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    return stamp.year >= 1980 and known.timestamp() < time.time() + 86400


def written(value):
    """A date from the sandbox is as untrusted as the file it comes from."""
    if not isinstance(value, str) or not re.fullmatch(r"[\dT:+-]{10,25}", value):
        return ""
    try:
        return value if plausible(datetime.fromisoformat(value)) else ""
    except (ValueError, OverflowError):
        return ""


def remember(db, doc, modified):
    """The date of the file outside. A second import can add it, but does not replace it."""
    try:
        stamp = datetime.fromtimestamp(modified, UTC).replace(microsecond=0) if modified else None
    except (ValueError, OverflowError, OSError):
        return
    if stamp and plausible(stamp):
        db.execute(
            """INSERT INTO file_dates(doc,modified) VALUES (?,?)
            ON CONFLICT(doc) DO UPDATE SET modified=excluded.modified WHERE modified=''""",
            (doc, stamp.isoformat()),
        )


def state(db, doc):
    row = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
    found = {key: row[key] for key in BASIC}
    found["tags"] = ", ".join(tags(db, doc))
    found["state"] = STATES[row["state"]]
    for key, table in (("summary", "summaries_fts"), ("description", "photos_fts")):
        text = db.execute(f"SELECT body FROM {table} WHERE rowid=?", (doc,)).fetchone()
        found[key] = text[0] if text else ""
    return found


def compare(before, after):
    return [
        {"field": key}
        if key in ("summary", "description")
        else {"field": key, "old": before[key][:LONG], "new": after[key][:LONG]}
        for key in after
        if before[key] != after[key]
    ]


def note(db, doc, event, before):
    """Keep what the event has changed since state() was called."""
    keep(db, event, compare(before, state(db, doc)))


def keep(db, event, changed):
    if changed:
        db.execute(
            "INSERT INTO event_changes VALUES (?,?)",
            (event, json.dumps(changed, ensure_ascii=False)),
        )


def way(source):
    """How the document came here. Paths and mail numbers stay inside."""
    if source.startswith(("/", "Scanner")):
        return "Scanner"
    if source.startswith("IMAP/"):
        return "E-Mail"
    return "Hochgeladen" if source == "Upload" else source


def dates(db, doc):
    d = db.execute("SELECT day,imported,legacy_json FROM documents WHERE id=?", (doc,)).fetchone()
    if not d:
        raise LookupError
    row = db.execute("SELECT * FROM file_dates WHERE doc=?", (doc,)).fetchone()
    source = db.execute("SELECT source FROM imports WHERE doc=? ORDER BY id", (doc,)).fetchone()
    last = db.execute(
        f"""SELECT at,actor FROM events WHERE doc=? AND {OWN} AND action NOT LIKE 'Freigabe %'
        AND action NOT IN ({",".join("?" for _ in SILENT)}) ORDER BY id DESC LIMIT 1""",
        (doc, *SILENT),
    ).fetchone()
    legacy = json.loads(d["legacy_json"]) if d["legacy_json"] else {}
    return {
        "day": d["day"],
        "made": row["made"] if row else "",
        "altered": row["altered"] if row else "",
        "modified": row["modified"] if row else "",
        "read": bool(row and row["method"] >= METHOD),
        "paperless": str(legacy.get("added") or ""),
        "imported": d["imported"],
        "way": way(source[0] or "") if source else "",
        "changed": utc(last["at"]) if last else "",
        "by_owner": bool(last and last["actor"] == "Nutzer"),
    }


def utc(stamp):
    """SQLite writes UTC without saying so."""
    return stamp.replace(" ", "T") + "+00:00"


def explain(action, detail, changes):
    """Older versions stored codes in some places."""
    if action.startswith("Freigabe ") and action[9:] in LEVELS:
        return "Freigabe geändert", f"{detail} · {LEVELS[action[9:]]}"
    if action == "Bearbeitet":
        return action, "" if changes else STATES.get(detail, detail)
    if action in ("Verarbeitet", "Fassung wiederhergestellt"):
        return action, f"Fassung {detail}"
    if action == "KI-Prüfung erforderlich":
        from .processing import AI_REVIEW

        return action, AI_REVIEW.get(detail, "")
    if action == "Dokumentrecht geändert":
        name, _, right = detail.rpartition(" · ")
        return action, f"{name} · {RIGHTS.get(right, right)}"
    if action == "KI-Angaben gelesen":
        return action, "" if changes else detail.replace(", ", " · ")
    if action == "Fehler":
        # Only the name of an exception.
        return action, detail if " " in detail else ""
    return action, detail


def show(db, doc):
    found = {"dates": dates(db, doc), "events": []}
    rows = db.execute(
        f"""SELECT e.id,at,actor,action,detail,fields FROM events e
        LEFT JOIN event_changes c ON c.event=e.id
        WHERE doc=? AND {OWN} ORDER BY e.id DESC LIMIT ?""",
        (doc, SHOWN + 1),
    ).fetchall()
    for r in rows[:SHOWN]:
        changes = json.loads(r["fields"]) if r["fields"] else []
        action, detail = explain(r["action"], r["detail"] or "", changes)
        found["events"].append(
            {
                "at": utc(r["at"]),
                "owner": r["actor"] == "Nutzer",
                "action": action,
                "detail": detail,
                "changes": changes,
            }
        )
    found["more"] = len(rows) > SHOWN
    # Reading changes nothing, and an agent may do it hundreds of times.
    found["agents"] = [
        {"name": r[0], "count": r[1], "at": utc(r[2])}
        for r in db.execute(
            f"""SELECT actor,count(*),max(at) FROM events WHERE doc=? AND NOT {OWN}
            GROUP BY actor ORDER BY 3 DESC LIMIT 20""",
            (doc,),
        )
    ]
    return found


def check_next(archive):
    """Read the dates inside one original. Also for documents from before this existed."""
    with archive.connect() as db:
        row = db.execute(
            """SELECT d.id,d.sha,d.ext FROM documents d JOIN jobs j ON j.doc=d.id
            LEFT JOIN file_dates f ON f.doc=d.id
            WHERE coalesce(f.method,0)<? AND j.state IN ('done','error')
            AND d.id NOT IN (SELECT doc FROM trash) ORDER BY d.id DESC LIMIT 1""",
            (METHOD,),
        ).fetchone()
        if not row:
            return False
        doc, sha, ext = row
        source = archive.original(db, doc)
    made = altered = ""
    try:
        with tempfile.TemporaryDirectory(dir=archive.home / "tmp") as folder:
            work = Path(folder)
            copy = work / ("input" + ext)
            shutil.copyfile(source, copy)
            if checksum(copy) == sha:
                sandbox(work, copy, dates=True)
                found = json.loads(read_file(work / "dates.json", 1000))
                made, altered = (written(found.get(key)) for key in ("made", "altered"))
    except (OSError, ValueError, RuntimeError, AttributeError):
        # Without a date inside, the document is as good as before. It must not be tried forever.
        pass
    with archive.connect(True) as db:
        # The owner may have moved the document to the vault in the meantime.
        if not db.execute("SELECT 1 FROM documents WHERE id=?", (doc,)).fetchone():
            return True
        db.execute(
            """INSERT INTO file_dates(doc,made,altered,method) VALUES (?,?,?,?)
            ON CONFLICT(doc) DO UPDATE SET made=excluded.made,altered=excluded.altered,
            method=excluded.method""",
            (doc, made, altered, METHOD),
        )
    return True
