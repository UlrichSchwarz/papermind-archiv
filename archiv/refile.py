"""Judge the proposal of the AI again after a new recognition or with better rules.

The AI reads a document only once. Without this, its first verdict would last for ever, and the
owner would have to file by hand what could be filed today.
"""

from . import kinds, stains, twins
from .core import checksum, event, index_metadata, label, norm
from .processing import (
    AI_REVIEW,
    REPEATED,
    ai_evidence,
    guessed,
    is_letter,
    is_payslip,
    kind_supported,
    record_ai_filing,
    retitled,
    same_kind,
    suggestions,
    title_kind,
)

# A higher number judges every waiting document again.
METHOD = 3
# The AI sees 4300 characters of a longer text. Up to here that is about two thirds.
MAX_TEXT = 6600
TOLERANT = "ai_any_kind"
CORRECTED = "Typ am Text berichtigt"
AI = "'KI-Scan eingeordnet'"
DECIDED = "'KI-Prüfung erforderlich','KI-Ablage automatisch'"
WAITING = f"""FROM documents d JOIN jobs j ON j.doc=d.id
LEFT JOIN filing_checks c ON c.doc=d.id
WHERE d.state='inbox' AND d.confirmed=0 AND d.legacy_id IS NULL AND d.note='' AND d.version>0
AND j.state='done' AND j.error='' AND d.id NOT IN (SELECT doc FROM trash)
AND NOT EXISTS (SELECT 1 FROM grants WHERE doc=d.id)
AND EXISTS (SELECT 1 FROM events WHERE doc=d.id AND action={AI})
AND NOT EXISTS (SELECT 1 FROM events WHERE doc=d.id AND actor='Nutzer' AND action!='{REPEATED}')
AND EXISTS (SELECT 1 FROM twin_checks t
    WHERE t.doc=d.id AND t.version=d.version AND t.method={twins.METHOD})
AND (c.doc IS NULL OR c.version!=d.version OR c.method!={METHOD})"""


def tolerant(db):
    """Whether the owner wants to file what only lacks the type in its text."""
    row = db.execute("SELECT value FROM settings WHERE key=?", (TOLERANT,)).fetchone()
    return bool(row and row[0] == "1")


def tolerate(db, value):
    db.execute(
        "INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (TOLERANT, str(int(value)))
    )
    # Judge everything that waits again with this answer.
    db.execute("DELETE FROM filing_checks")


def verdict(db, d, any_kind=False):
    """The same questions as for a new proposal, but asked of what is stored now."""
    doc, version = d["id"], d["version"]
    if d["warning"]:
        return "warning"
    pages = db.execute(
        "SELECT text,source,warning FROM pages WHERE doc=? AND version=? ORDER BY number",
        (doc, version),
    ).fetchall()

    if not pages or any(
        p["warning"] or not (p["text"].strip() or p["source"].endswith(stains.NOTE)) for p in pages
    ):
        return "text"
    text = " ".join(" ".join(p["text"].split()) for p in pages).strip()
    if len(text) > MAX_TEXT:
        return "excerpt"
    if twins.partners(db, doc):
        return "duplicate"
    kinds = db.execute(
        """SELECT value FROM suggestions WHERE doc=? AND version=? AND field='kind'
        AND decision!='rejected'""",
        (doc, version),
    ).fetchall()
    if any(not same_kind(r[0], d["kind"]) for r in kinds):
        return "conflict"
    # Only an unmistakable type, or one that the AI has merely guessed, settles the contradiction.
    payslip = is_payslip(pages[0]["text"])
    if last(db, doc) == "conflict" and not payslip and not settled(db, doc, norm(text)):
        return "conflict"
    titled = title_kind(pages[0]["text"])[0]
    summary = db.execute("SELECT body FROM summaries_fts WHERE rowid=?", (doc,)).fetchone()
    if not summary:
        return "content"
    tags = [r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=?", (doc,))]
    # Earlier versions lost the tags of the AI with every new recognition.
    return ai_evidence(
        text, d["kind"], d["title"], summary[0], tags or None, payslip, titled, any_kind
    )


def settled(db, doc, source):
    """Papermind has replaced a type of the AI that is nowhere in the text."""
    row = db.execute(
        "SELECT detail FROM events WHERE doc=? AND action=? ORDER BY id DESC", (doc, CORRECTED)
    ).fetchone()
    return bool(row and guessed(row[0].split(" → ")[0], source))


def last(db, doc):
    """The verdict on the latest proposal. An earlier one says nothing about it."""
    row = db.execute(
        f"""SELECT action,detail FROM events WHERE doc=? AND action IN ({DECIDED})
        AND id>(SELECT coalesce(max(id),0) FROM events WHERE doc=? AND action={AI})
        ORDER BY id DESC""",
        (doc, doc),
    ).fetchone()
    return row["detail"] if row and row["detail"] in AI_REVIEW else ""


def correct(db, d):
    """Take the type from the text already read. Nobody has to wait for a new recognition."""
    doc, version = d["id"], d["version"]
    pages = db.execute(
        "SELECT number,text FROM pages WHERE doc=? AND version=? ORDER BY number", (doc, version)
    ).fetchall()
    found = [f for f in suggestions(db, pages) if f[0] == "kind"]
    if len(found) > 1 or not pages or kinds.chosen(db, doc):
        return
    source = norm(" ".join(" ".join(p["text"].split()) for p in pages))
    if found:
        key, value, page, line, rule = found[0]
    elif guessed(d["kind"], source) and is_letter(source):
        # No line names this type, so there is no place in the text to point to.
        key, value, page, line, rule = "kind", "Brief", 1, "", ""
    else:
        return
    if same_kind(value, d["kind"]):
        return
    # A title line does not outweigh a type that the text supports as well.
    if (
        rule == "Überschrift"
        and value not in ("Vertrag", "Bescheid", "Kontoauszug", "Mahnung")
        and kind_supported(norm(d["kind"]), source, is_payslip(pages[0]["text"]))
    ):
        return
    if any(
        norm(r[0]) == norm(value)
        for r in db.execute(
            "SELECT value FROM suggestions WHERE doc=? AND field='kind' AND decision='rejected'",
            (doc,),
        )
    ):
        return
    db.execute("DELETE FROM suggestions WHERE doc=? AND version=? AND field='kind'", (doc, version))
    if line:
        db.execute(
            "INSERT INTO suggestions VALUES (?,?,?,?,?,?,?,'open')",
            (doc, version, key, value, page, line, rule),
        )
    kind = label(db, "kind", value)
    title = retitled(d["title"], d["kind"], kind)
    db.execute(
        "UPDATE documents SET kind=?,title=?,revision=revision+1 WHERE id=?", (kind, title, doc)
    )
    index_metadata(db, doc, dict(d) | {"kind": kind, "title": title})
    event(db, doc, CORRECTED, f"{d['kind'] or 'Ohne Typ'} → {kind}")


def check_next(archive):
    """One waiting document. Runs after the search for duplicates, which has a say in this."""
    with archive.connect() as db:
        d = db.execute(f"SELECT d.* {WAITING} ORDER BY d.id LIMIT 1").fetchone()
    if not d:
        return False
    with archive.connect(True) as db:
        d = db.execute(f"SELECT d.* {WAITING} AND d.id=?", (d["id"],)).fetchone()
        if not d:
            return True
        correct(db, d)
        d = db.execute("SELECT * FROM documents WHERE id=?", (d["id"],)).fetchone()
        reason = verdict(db, d)
        unchecked = reason == "kind" and tolerant(db) and not verdict(db, d, True)
        if unchecked:
            reason = ""
        path = archive.original(db, d["id"]) if not reason else None
    if path:
        try:
            if path.is_symlink() or checksum(path) != d["sha"]:
                reason = "original"
        except OSError:
            reason = "original"
    with archive.connect(True) as db:
        # Whatever happened in the meantime counts, so the question is asked again under the lock.
        now = db.execute(f"SELECT d.* {WAITING} AND d.id=?", (d["id"],)).fetchone()
        if not now or now["revision"] != d["revision"] or now["warning"] != d["warning"]:
            return True
        # The owner may have changed the setting while the original was checked.
        if unchecked and not reason and not tolerant(db):
            return True
        if not reason or reason != last(db, d["id"]):
            record_ai_filing(db, now, reason, unchecked)
        db.execute(
            "INSERT OR REPLACE INTO filing_checks VALUES (?,?,?)", (d["id"], d["version"], METHOD)
        )
    return True
