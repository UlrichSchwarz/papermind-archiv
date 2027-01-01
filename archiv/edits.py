"""What the owner has corrected on single pages: turned upright or left out.

The original never changes. The corrections belong to its pages, so they outlive every new
recognition and count for the preview, the text and the reading copy alike.
"""

import json
import re

from .core import event
from .sheets import original_page

TABLE = """CREATE TABLE IF NOT EXISTS page_edits (doc INTEGER, page INTEGER, turn INTEGER,
hidden INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(doc,page))"""
TURNED = "Seite gedreht"
HIDDEN = "Leere Seite weggelassen"
RESTORED = "Seiten zurückgeholt"


def preview_key(doc, version, role):
    return f"rotation:{doc}:{version}:{role}"


def applied(source):
    """How far this version of the page is already turned, measured from the original."""
    m = re.search(r"um (\d+)° gedreht", source)
    return int(m[1]) if m else 0


def pages(db, doc, version):
    return db.execute(
        "SELECT number,text,source,warning FROM pages WHERE doc=? AND version=? ORDER BY number",
        (doc, version),
    ).fetchall()


def adopt(db):
    """Up to 0.33 a turned preview belonged to one version and was lost with the next."""
    for key, angle in db.execute(
        "SELECT key,value FROM settings WHERE key LIKE 'rotation:%'"
    ).fetchall():
        m = re.fullmatch(r"rotation:(\d+):(\d+):preview-(\d+)", key)
        page = (
            m
            and db.execute(
                """SELECT p.number,p.source FROM pages p JOIN documents d
            ON d.id=p.doc AND d.version=p.version WHERE p.doc=? AND p.version=? AND p.number=?""",
                m.groups(),
            ).fetchone()
        )
        if page:
            db.execute(
                "INSERT OR IGNORE INTO page_edits(doc,page,turn) VALUES (?,?,?)",
                (m[1], original_page(page), (applied(page["source"]) + int(angle)) % 360),
            )


def turn(db, doc, version, number, degrees):
    """Turn the page as it is shown now. Returns the angle that is left for the preview."""
    page = db.execute(
        """SELECT p.number,p.source FROM pages p JOIN documents d ON d.id=p.doc
        AND d.version=p.version JOIN files f ON f.doc=p.doc AND f.version=p.version
        AND f.role='preview-'||p.number WHERE p.doc=? AND p.version=? AND p.number=?""",
        (doc, version, number),
    ).fetchone()
    if not page:
        raise ValueError("Vorschau nicht aktuell. Bitte erneut öffnen.")
    row = db.execute(
        "SELECT value FROM settings WHERE key=?", (preview_key(doc, version, f"preview-{number}"),)
    ).fetchone()
    angle = ((int(row[0]) if row else 0) + degrees) % 360
    db.execute(
        """INSERT INTO page_edits(doc,page,turn) VALUES (?,?,?)
        ON CONFLICT(doc,page) DO UPDATE SET turn=excluded.turn""",
        (doc, original_page(page), (applied(page["source"]) + angle) % 360),
    )
    show(db, doc, version)
    event(db, doc, TURNED, f"Seite {number} · {angle}°", "Nutzer")
    return angle


def show(db, doc, version):
    """Turn the previews of this version by what is still missing in them."""
    turns = dict(
        db.execute("SELECT page,turn FROM page_edits WHERE doc=? AND turn IS NOT NULL", (doc,))
    )
    for page in pages(db, doc, version) if turns else ():
        wanted = turns.get(original_page(page))
        if wanted is None:
            continue
        key = preview_key(doc, version, f"preview-{page['number']}")
        if angle := (wanted - applied(page["source"])) % 360:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(angle)))
        else:
            db.execute("DELETE FROM settings WHERE key=?", (key,))


def turns(db, doc, version):
    """What each preview of this version is turned by when it is shown."""
    start = preview_key(doc, version, "preview-")
    rows = db.execute("SELECT key,value FROM settings WHERE key LIKE ?", (start + "%",))
    return {int(key.removeprefix(start)): int(angle) for key, angle in rows}


def outdated(db, doc, version):
    """Whether the text was read while a page still lay the wrong way."""
    return bool(
        db.execute(
            "SELECT 1 FROM settings WHERE key LIKE ? LIMIT 1", (f"rotation:{doc}:{version}:%",)
        ).fetchone()
    )


def hide(db, doc, numbers):
    """Leave blank pages out of the reading copy. They stay in the original."""
    version = db.execute("SELECT version FROM documents WHERE id=?", (doc,)).fetchone()[0]
    rows = {p["number"]: original_page(p) for p in pages(db, doc, version)}
    if not set(numbers) <= rows.keys():
        raise ValueError("Seite nicht aktuell. Bitte den Suchlauf neu starten.")
    if len(set(numbers)) >= len(rows):
        raise ValueError("Mindestens eine Seite muss bleiben. Lege das Dokument in den Papierkorb.")
    db.executemany(
        """INSERT INTO page_edits(doc,page,hidden) VALUES (?,?,1)
        ON CONFLICT(doc,page) DO UPDATE SET hidden=1""",
        [(doc, rows[n]) for n in numbers],
    )
    event(db, doc, HIDDEN, "Originalseite " + ", ".join(str(rows[n]) for n in numbers), "Nutzer")


def restore(db, doc):
    if not db.execute("UPDATE page_edits SET hidden=0 WHERE doc=? AND hidden=1", (doc,)).rowcount:
        raise LookupError
    event(db, doc, RESTORED, "", "Nutzer")


def reveal(db, doc, version):
    """The owner went back to a version that still has these pages."""
    db.executemany(
        "UPDATE page_edits SET hidden=0 WHERE doc=? AND page=?",
        [(doc, original_page(p)) for p in pages(db, doc, version)],
    )


def missing(rows):
    """Pages of the original that the present version already lacks."""
    if not rows or not (m := re.search(r"Originalseite \d+ von (\d+)", rows[0]["source"])):
        return set()
    return set(range(1, int(m[1]) + 1)) - {original_page(p) for p in rows}


def plan(db, doc):
    """For the recognition: how to turn which page of the original and what to leave out."""
    rows = db.execute("SELECT page,turn,hidden FROM page_edits WHERE doc=?", (doc,)).fetchall()
    return {
        "turns": {str(r["page"]): r["turn"] for r in rows if r["turn"] is not None},
        "hidden": sorted(r["page"] for r in rows if r["hidden"]),
        "known": {r["page"] for r in rows},
    }


def write(work, found):
    if found["turns"] or found["hidden"]:
        (work / "edits.json").write_text(
            json.dumps({"turns": found["turns"], "hidden": found["hidden"]})
        )
