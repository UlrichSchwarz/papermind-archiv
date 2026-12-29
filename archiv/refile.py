"""Judge the proposal of the AI again after a new recognition or with better rules.

The AI reads a document only once. Without this, its first verdict would last for ever, and the
owner would have to file by hand what could be filed today.
"""

from . import stains, twins
from .core import checksum
from .processing import AI_REVIEW, REPEATED, ai_evidence, is_payslip, record_ai_filing, same_kind

# A higher number judges every waiting document again.
METHOD = 1
# The AI sees 4300 characters of a longer text. Up to here that is about two thirds.
MAX_TEXT = 6600
AI = "'KI-Scan eingeordnet'"
DECIDED = "'KI-Prüfung erforderlich','KI-Ablage automatisch'"
WAITING = f"""FROM documents d JOIN jobs j ON j.doc=d.id
LEFT JOIN filing_checks c ON c.doc=d.id
WHERE d.state='inbox' AND d.confirmed=0 AND d.legacy_id IS NULL AND d.note='' AND d.version>0
AND j.state='done' AND j.error='' AND d.id NOT IN (SELECT doc FROM trash)
AND NOT EXISTS (SELECT 1 FROM grants WHERE doc=d.id)
AND EXISTS (SELECT 1 FROM events WHERE doc=d.id AND action={AI})
AND NOT EXISTS (SELECT 1 FROM events WHERE doc=d.id AND actor='Nutzer' AND action!='{REPEATED}')
AND (c.doc IS NULL OR c.version!=d.version OR c.method!={METHOD})"""


def verdict(db, d):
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
    # The type of the AI is no longer stored. Only an unmistakable one settles the contradiction.
    payslip = is_payslip(pages[0]["text"])
    if last(db, doc) == "conflict" and not payslip:
        return "conflict"
    summary = db.execute("SELECT body FROM summaries_fts WHERE rowid=?", (doc,)).fetchone()
    if not summary:
        return "content"
    tags = [r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=?", (doc,))]
    # Earlier versions lost the tags of the AI with every new recognition.
    return ai_evidence(text, d["kind"], d["title"], summary[0], tags or None, payslip)


def last(db, doc):
    row = db.execute(
        f"SELECT action,detail FROM events WHERE doc=? AND action IN ({DECIDED}) ORDER BY id DESC",
        (doc,),
    ).fetchone()
    return row["detail"] if row and row["detail"] in AI_REVIEW else ""


def check_next(archive):
    """One waiting document. Runs after the search for duplicates, which has a say in this."""
    with archive.connect() as db:
        d = db.execute(f"SELECT d.* {WAITING} ORDER BY d.id LIMIT 1").fetchone()
        if not d:
            return False
        reason = verdict(db, d)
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
        if not reason or reason != last(db, d["id"]):
            record_ai_filing(db, now, reason)
        db.execute(
            "INSERT OR REPLACE INTO filing_checks VALUES (?,?,?)", (d["id"], d["version"], METHOD)
        )
    return True
