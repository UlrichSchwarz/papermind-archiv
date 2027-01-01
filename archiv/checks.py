"""Searches through the archive that the owner starts: damaged, blank, turned and double.

A search only collects findings. Nothing is corrected before the owner has chosen it.
"""

import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from . import edits, stains, twins
from .core import checksum, event
from .isolation import read_file, sandbox
from .sheets import looks_blank, original_page

KEY = "check_run"
TABLE = """CREATE TABLE IF NOT EXISTS check_finds (doc INTEGER, page INTEGER, kind TEXT,
detail TEXT NOT NULL, turn INTEGER NOT NULL, sure INTEGER NOT NULL, version INTEGER NOT NULL,
ignored INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(doc,page,kind))"""
STARTED = "Suchlauf gestartet"
# Between two parts of a long document, a new scan gets its turn.
PART = 20
SHOWN = 300
ACTIVE = "json_extract(r.value,'$.state')='running'"
SCOPE = """d.id NOT IN (SELECT doc FROM trash) AND (json_extract(r.value,'$.scope')='all'
OR (json_extract(r.value,'$.scope')='filed')=(d.state='filed'))"""
WAITING = f"""FROM documents d JOIN jobs j ON j.doc=d.id JOIN settings r ON r.key='{KEY}'
WHERE {ACTIVE} AND {SCOPE} AND d.id>json_extract(r.value,'$.last')"""
# A page that reads like this does not lie on its side.
COMMON = re.compile(
    r"\b(?:der|die|das|und|ist|von|mit|für|den|dem|nicht|the|and|of|for)\b", re.IGNORECASE
)

Kind = Literal["damaged", "blank", "turned", "twins"]


class Run(BaseModel, extra="forbid"):
    kinds: list[Kind] = Field(min_length=1, max_length=4)
    scope: Literal["all", "inbox", "filed"] = "all"


class Find(BaseModel, extra="forbid"):
    doc: int = Field(gt=0)
    page: int = Field(ge=0, le=200)
    kind: Kind


class Finds(BaseModel, extra="forbid"):
    items: list[Find] = Field(min_length=1, max_length=SHOWN)


def load(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    return json.loads(row[0]) if row else {"kinds": [], "scope": "all", "state": "never"}


def store_run(db, run):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (KEY, json.dumps(run)))


def start(db, wish):
    run = {
        "kinds": sorted(set(wish.kinds)),
        "scope": wish.scope,
        "state": "running",
        "last": 0,
        "started": int(time.time()),
        "ended": None,
    }
    store_run(db, run)
    run["total"] = db.execute(f"SELECT count(*) {WAITING}").fetchone()[0]
    store_run(db, run)
    event(db, None, STARTED, ", ".join(run["kinds"]), "Nutzer")


def stop(db):
    run = load(db)
    if run["state"] == "running":
        store_run(db, run | {"state": "stopped", "ended": int(time.time())})


def readable(path):
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def blank(path):
    try:
        return looks_blank(path)
    except (OSError, ValueError):
        return False


def damaged(archive, d, pages, pictures, empty):
    with archive.connect() as db:
        row = db.execute(
            "SELECT path,sha FROM files WHERE doc=? AND role='original'", (d["id"],)
        ).fetchone()
    try:
        if not row or not readable(archive.home / row[0]):
            yield 0, "Das Original fehlt. Es muss aus der Sicherung geholt werden.", 0, 0
        elif checksum(archive.home / row[0]) != row[1]:
            yield 0, "Das Original ist verändert. Es muss aus der Sicherung geholt werden.", 0, 0
        elif d["job"] == "error":
            yield 0, d["error"] or "Die Verarbeitung ist fehlgeschlagen.", 0, 1
    except OSError:
        yield 0, "Das Original ist nicht lesbar.", 0, 0
    for page in pages:
        picture = pictures.get(page["number"])
        if not picture or not readable(picture):
            yield original_page(page), "Die Vorschau fehlt.", 0, 1
        elif page["warning"] and page["warning"] != stains.TURNED and page["number"] not in empty:
            # Handwriting and photos have no text either. That is no damage for sure.
            yield (
                original_page(page),
                page["warning"],
                0,
                int(page["warning"] != stains.NO_TEXT),
            )


def sideways(archive, d, pages, pictures, empty):
    """Generates nothing for pages that the owner has turned. None if new work has come in."""
    with archive.connect() as db:
        own = {
            r[0]
            for r in db.execute(
                "SELECT page FROM page_edits WHERE doc=? AND turn IS NOT NULL", (d["id"],)
            )
        }
        pending = {
            int(r[0].rsplit("-", 1)[1])
            for r in db.execute(
                "SELECT key FROM settings WHERE key LIKE ?",
                (f"rotation:{d['id']}:{d['version']}:%",),
            )
        }
    found = [
        (original_page(p), "Schon gedreht. Der Text stammt noch von vorher.", 0, 1)
        for p in pages
        if p["number"] in pending
    ]
    look = [
        p
        for p in pages
        if original_page(p) not in own
        and p["number"] not in pending
        and p["number"] not in empty
        and p["number"] in pictures
        and readable(pictures[p["number"]])
    ]
    for first in range(0, len(look), PART):
        part = {p["number"]: p for p in look[first : first + PART]}
        if first:
            with archive.connect() as db:
                if db.execute("SELECT 1 FROM jobs WHERE state='queued' LIMIT 1").fetchone():
                    return None
        with tempfile.TemporaryDirectory(dir=archive.home / "tmp") as folder:
            work = Path(folder)
            for number in part:
                shutil.copyfile(pictures[number], work / f"look-{number}.jpg")
            source = work / f"look-{next(iter(part))}.jpg"
            sandbox(work, source, inspect=len(part))
            answer = json.loads(read_file(work / "turned.json", 64 * 1024))
        for number, (turn, sure) in answer.items():
            page = part.get(int(number))
            if not page or turn not in (90, 180, 270):
                raise ValueError("Ungültige Antwort der Lageprüfung.")
            if not sure and len({m.lower() for m in COMMON.findall(page["text"])}) > 3:
                continue
            words = {90: "nach links gekippt", 180: "auf dem Kopf", 270: "nach rechts gekippt"}
            detail = "Liegt " + ("" if sure else "vermutlich ") + words[turn] + "."
            found.append((original_page(page), detail, turn, int(sure)))
    return found


def examine(archive, d, kinds):
    """All findings for one document as (page, kind, detail, turn, sure)."""
    with archive.connect() as db:
        pages = edits.pages(db, d["id"], d["version"])
        pictures = {
            int(role.split("-")[1]): Path(path)
            for role, path in twins.previews(archive, db, d["id"], d["version"]).items()
        }
    # Only a page without any text is looked at. In case of doubt, it counts as written on.
    empty = {
        p["number"]
        for p in pages
        if not p["text"].strip()
        and p["number"] in pictures
        and (stains.NOTE in p["source"] or blank(pictures[p["number"]]))
    }
    found = []
    if "damaged" in kinds:
        found += [(p, "damaged", *rest) for p, *rest in damaged(archive, d, pages, pictures, empty)]
    if "blank" in kinds and empty:
        if len(empty) == len(pages):
            found.append((0, "blank", "Das ganze Dokument ist vermutlich leer.", 0, 0))
        else:
            found += [
                (original_page(p), "blank", "Die Seite ist vermutlich leer.", 0, 1)
                for p in pages
                if p["number"] in empty
            ]
    if "turned" in kinds:
        turned = sideways(archive, d, pages, pictures, empty)
        if turned is None:
            return None
        found += [(p, "turned", *rest) for p, *rest in turned]
    if "twins" in kinds and d["version"] and d["job"] == "done":
        twins.check(archive, d["id"], d["version"])
    return found


def check_next(archive):
    """One document of the running search. Comes last, when nothing else waits."""
    with archive.connect() as db:
        d = db.execute(
            f"""SELECT d.id,d.version,d.state,j.state job,j.error {WAITING}
            ORDER BY d.id LIMIT 1"""
        ).fetchone()
        run = load(db)
    if not d:
        archive.progress.rest("checks")
        if run["state"] == "running":
            with archive.connect(True) as db:
                now = load(db)
                if now.get("started") == run["started"] and now["state"] == "running":
                    store_run(db, now | {"state": "done", "ended": int(time.time())})
        return False
    with archive.progress.document("checks", d["id"], "check"):
        try:
            found = examine(archive, d, run["kinds"])
        except (OSError, ValueError, RuntimeError) as exc:
            # One broken document must not end the search for all others.
            text = f"Die Prüfung ist fehlgeschlagen. {str(exc)[:200]}"
            found = [(0, "damaged", text, 0, 0)]
    if found is None:
        return True
    with archive.connect(True) as db:
        now = load(db)
        if now.get("started") != run["started"] or now["state"] != "running":
            return True
        if not db.execute("SELECT 1 FROM documents WHERE id=?", (d["id"],)).fetchone():
            return True
        db.executemany(
            "DELETE FROM check_finds WHERE doc=? AND kind=? AND (ignored=0 OR version!=?)",
            [(d["id"], kind, d["version"]) for kind in {*run["kinds"], *(f[1] for f in found)}],
        )
        db.executemany(
            """INSERT OR IGNORE INTO check_finds(doc,page,kind,detail,turn,sure,version)
            VALUES (?,?,?,?,?,?,?)""",
            [(d["id"], *f, d["version"]) for f in found],
        )
        store_run(db, now | {"last": d["id"]})
    return True


# What changed since then or is being read again no longer counts.
OPEN = """FROM check_finds f JOIN documents d ON d.id=f.doc AND d.version=f.version
JOIN jobs j ON j.doc=d.id WHERE f.ignored=0 AND j.state NOT IN ('queued','working')
AND d.id NOT IN (SELECT doc FROM trash)"""


def fixable(row):
    return row["kind"] in ("turned", "blank", "damaged") and not (
        row["page"] == 0 and (row["kind"] == "blank" or not row["sure"])
    )


def counts(db):
    found = {k: 0 for k in ("damaged", "blank", "turned")}
    found.update(db.execute(f"SELECT f.kind,count(*) {OPEN} GROUP BY f.kind").fetchall())
    return found | {"twins": twins.overview(db)["count"]}


def summary(db):
    """For the dashboard."""
    run = load(db)
    left = db.execute(f"SELECT count(*) {WAITING}").fetchone()[0]
    return run | {"left": left, "counts": counts(db)}


def report(db):
    rows = db.execute(
        f"""SELECT f.doc,f.page,f.kind,f.detail,f.turn,f.sure,d.title,d.version,d.revision,d.state
        {OPEN} ORDER BY f.kind,f.sure DESC,f.doc DESC,f.page LIMIT ?""",
        (SHOWN,),
    ).fetchall()
    numbers = {}
    items = []
    for row in rows:
        if row["doc"] not in numbers:
            numbers[row["doc"]] = {
                original_page(p): p["number"] for p in edits.pages(db, row["doc"], row["version"])
            }
        items.append(
            dict(row) | {"number": numbers[row["doc"]].get(row["page"]), "fixable": fixable(row)}
        )
    hidden = {}
    for r in db.execute(
        """SELECT e.doc,e.page,d.title FROM page_edits e JOIN documents d ON d.id=e.doc
        JOIN jobs j ON j.doc=d.id WHERE e.hidden=1 AND j.state NOT IN ('queued','working')
        AND d.id NOT IN (SELECT doc FROM trash) ORDER BY e.doc DESC,e.page"""
    ):
        hidden.setdefault(r[0], {"doc": r[0], "title": r[2], "pages": []})["pages"].append(r[1])
    return summary(db) | {
        "items": items,
        "ignored": db.execute("SELECT count(*) FROM check_finds WHERE ignored=1").fetchone()[0],
        "hidden": list(hidden.values()),
    }


def read_again(db, doc):
    if not db.execute(
        """UPDATE jobs SET state='queued',error='',attempts=0 WHERE doc=?
        AND state NOT IN ('working','queued')""",
        (doc,),
    ).rowcount:
        raise ValueError("Auftrag bereits aktiv.")
    # Imported here, because that module starts the searches of this one.
    from .processing import REPEATED

    event(db, doc, REPEATED, "Korrektur aus dem Suchlauf", "Nutzer")


def ask_again(db, doc):
    """The AI has judged a text that came from a page lying on its side."""
    from .local_ai import Service, renew

    service = Service.load(db)
    # An online AI costs money, so only the owner sends a text there twice.
    if not service.online:
        db.executemany(
            "INSERT OR IGNORE INTO ai_requests VALUES (?)",
            [(i,) for i in renew(db, service, [doc])],
        )


def fix(archive, wish):
    """Correct what was chosen, each document on its own."""
    chosen = {}
    for item in wish.items:
        chosen.setdefault(item.doc, set()).add((item.page, item.kind))
    done, left = 0, []
    for doc, wanted in chosen.items():
        try:
            with archive.connect(True) as db:
                finds = [
                    r
                    for r in db.execute(
                        f"SELECT f.*,d.version now {OPEN} AND f.doc=?", (doc,)
                    ).fetchall()
                    if (r["page"], r["kind"]) in wanted and fixable(r)
                ]
                if not finds:
                    raise ValueError("Der Fund ist nicht mehr aktuell.")
                rows = edits.pages(db, doc, finds[0]["now"])
                numbers = {original_page(p): p["number"] for p in rows}
                blank_pages = [numbers[r["page"]] for r in finds if r["kind"] == "blank"]
                for r in finds:
                    if r["kind"] == "turned" and r["turn"]:
                        edits.turn(db, doc, r["now"], numbers[r["page"]], r["turn"])
                if blank_pages:
                    edits.hide(db, doc, blank_pages)
                read_again(db, doc)
                ask_again(db, doc)
                db.executemany(
                    "DELETE FROM check_finds WHERE doc=? AND page=? AND kind=?",
                    [(doc, r["page"], r["kind"]) for r in finds],
                )
            done += 1
        except (ValueError, KeyError, LookupError) as exc:
            left.append({"doc": doc, "reason": str(exc) if type(exc) is ValueError else ""})
    return {"count": done, "left": left}


def ignore(db, wish):
    db.executemany(
        "UPDATE check_finds SET ignored=1 WHERE doc=? AND page=? AND kind=?",
        [(f.doc, f.page, f.kind) for f in wish.items],
    )


def unignore(db):
    db.execute("UPDATE check_finds SET ignored=0")


def restore(db, doc):
    edits.restore(db, doc)
    read_again(db, doc)
