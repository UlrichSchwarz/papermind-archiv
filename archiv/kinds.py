"""Give similar documents the same type in one go. The owner sees the list and decides."""

import re

from .core import event, index_metadata, label, norm, type_checked

ACTION = "Typ übernommen"
# Forms of one kind share their printed words. Names, months and amounts differ.
SIMILAR = 0.5
MIN_WORDS = 8
MAX_FOUND = 500
MAX_TEXT = 60_000


def words(text):
    return set(re.findall(r"[^\W\d_]{4,}", norm(text[:MAX_TEXT])))


def read(db, doc, version):
    """The words of the first page and of the whole document. Not every scan has all pages."""
    texts = [
        r[0]
        for r in db.execute(
            "SELECT text FROM pages WHERE doc=? AND version=? ORDER BY number", (doc, version)
        )
    ]
    return words(texts[0] if texts else ""), words(" ".join(texts))


def likeness(a, b):
    return max(
        2 * len(x & y) / (len(x) + len(y)) if min(len(x), len(y)) >= MIN_WORDS else 0
        for x, y in zip(a, b)
    )


def similar(db, doc, kind):
    """Documents that look like this one but have another type, the most similar first."""
    row = db.execute("SELECT version FROM documents WHERE id=?", (doc,)).fetchone()
    if not row:
        raise LookupError
    own = read(db, doc, row[0])
    # The search index finds them by their long words. Most of those belong to the form.
    terms = sorted((w for w in own[1] if len(w) <= 40), key=lambda w: (-len(w), w))[:40]
    if not terms:
        return []
    others = db.execute(
        """SELECT d.id,d.title,d.kind,d.day,d.version,d.revision,d.state,
        EXISTS(SELECT 1 FROM files f WHERE f.doc=d.id AND f.version=d.version
            AND f.role='preview-1') preview,
        EXISTS(SELECT 1 FROM events e WHERE e.doc=d.id AND e.actor='Nutzer'
            AND e.action='Bearbeitet' AND e.detail='filed') chosen
        FROM documents d JOIN jobs j ON j.doc=d.id
        WHERE d.id!=? AND j.state='done' AND d.id NOT IN (SELECT doc FROM trash)
        AND d.id IN (SELECT doc FROM pages_fts WHERE pages_fts MATCH ? AND number IS NOT NULL
            ORDER BY bm25(pages_fts) LIMIT 2000)""",
        (doc, " OR ".join(f'"{w}"' for w in terms)),
    ).fetchall()
    found = []
    for other in others:
        if norm(other["kind"]) == norm(kind):
            continue
        score = likeness(own, read(db, other["id"], other["version"]))
        if score >= SIMILAR:
            found.append((score, dict(other)))
    found.sort(key=lambda t: (-t[0], t[1]["id"]))
    return [item for _, item in found[:MAX_FOUND]]


def assign(db, revisions, kind):
    """Change only the type. What waits in the inbox still waits for its confirmation."""
    from .processing import CONFLICT, conflicting

    kind = label(db, "kind", kind)
    if not kind:
        raise ValueError("Bitte einen Typ eingeben.")
    changed = 0
    for doc, revision in revisions.items():
        d = db.execute(
            """SELECT d.*,j.state job FROM documents d JOIN jobs j ON j.doc=d.id
            WHERE d.id=? AND d.id NOT IN (SELECT doc FROM trash)""",
            (doc,),
        ).fetchone()
        if not d or d["job"] != "done" or d["revision"] != revision:
            raise ValueError(
                f"D-{doc} wurde inzwischen geändert. Nichts gespeichert. Bitte noch einmal suchen."
            )
        if d["kind"] == kind:
            continue
        title = d["title"]
        if title == d["party"] + " · " + d["kind"]:
            title = d["party"] + " · " + kind
        db.execute(
            "UPDATE suggestions SET decision=CASE value WHEN ? THEN 'accepted' ELSE 'rejected' END"
            " WHERE doc=? AND version=? AND field='kind'",
            (kind, doc, d["version"]),
        )
        warning = d["warning"]
        if CONFLICT in warning and not conflicting(db, doc, d["version"]):
            warning = " · ".join(n for n in warning.split(" · ") if n != CONFLICT)
        db.execute(
            "UPDATE documents SET kind=?,title=?,warning=?,revision=revision+1 WHERE id=?",
            (kind, title, warning, doc),
        )
        index_metadata(db, doc, dict(d) | {"kind": kind, "title": title})
        type_checked(db, doc)
        event(db, doc, ACTION, f"{d['kind'] or 'Ohne Typ'} → {kind}", "Nutzer")
        changed += 1
    return {"changed": changed, "kind": kind}


def chosen(db, doc):
    """The owner gave this type. A new text recognition must not replace it."""
    return bool(
        db.execute(
            "SELECT 1 FROM events WHERE doc=? AND actor='Nutzer' AND action=?", (doc, ACTION)
        ).fetchone()
    )
