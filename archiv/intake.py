"""What the owner can do with the whole inbox or a whole folder at once."""

from pathlib import Path

from .core import event, norm
from .processing import LATE, REPEATED

HERE = "d.id NOT IN (SELECT doc FROM trash)"
# A file that was never released stays untouched.
REPEATABLE = f"(d.state!='filed' OR j.state!='done') AND j.state IN ('done','error') AND {HERE}"
# Not what was put aside on purpose or could not be read.
READY = f"d.state='inbox' AND j.state='done' AND d.warning NOT LIKE '%{LATE}%' AND {HERE}"
UNSEEN = "Ungeprüft abgelegt"


def select(db, condition, columns="d.id"):
    return db.execute(
        f"SELECT {columns} FROM documents d JOIN jobs j ON j.doc=d.id WHERE {condition} ORDER BY d.id"
    ).fetchall()


def repeat(db, chosen=None):
    docs = [r[0] for r in select(db, REPEATABLE) if chosen is None or r[0] in chosen]
    for doc in docs:
        db.execute("UPDATE jobs SET state='queued',error='',attempts=0 WHERE doc=?", (doc,))
        event(db, doc, REPEATED, "Ganzer Eingang", "Nutzer")
    return {"count": len(docs)}


def ready(db, chosen=None):
    """The revisions make sure that only what was counted here is filed later."""
    rows = select(db, READY, "d.id,d.revision,d.warning!='' noted")
    if chosen is not None:
        rows = [r for r in rows if r["id"] in chosen]
        return {"items": [dict(r) for r in rows], "left": len(chosen) - len(rows)}
    total = select(db, f"(d.state!='filed' OR j.state!='done') AND {HERE}", "count(*)")[0][0]
    return {"items": [dict(r) for r in rows], "left": total - len(rows)}


def file(db, revisions):
    """File with the recognised values. What changed in the meantime stays in the inbox."""
    current = {r["id"]: r for r in select(db, READY, "d.*")}
    count = 0
    for doc, revision in revisions.items():
        d = current.get(doc)
        if not d or d["revision"] != revision:
            continue
        db.execute(
            "UPDATE documents SET state='filed',confirmed=1,note='',revision=revision+1 WHERE id=?",
            (doc,),
        )
        db.execute("UPDATE document_tags SET confirmed=1 WHERE doc=?", (doc,))
        names = {r[0] for r in db.execute("SELECT tag FROM document_tags WHERE doc=?", (doc,))}
        for rowid, field, value in db.execute(
            "SELECT rowid,field,value FROM suggestions WHERE doc=? AND version=?",
            (doc, d["version"]),
        ).fetchall():
            ok = value in names if field == "tags" else d[field] == value
            db.execute(
                "UPDATE suggestions SET decision=? WHERE rowid=?",
                ("accepted" if ok else "rejected", rowid),
            )
        event(db, doc, UNSEEN, "Ganzer Eingang", "Nutzer")
        count += 1
    return {"count": count}


def same_name(db, names):
    """For each file name, the documents that came in under it. The newest is first."""
    # The name is cut when it is stored. macOS also writes umlauts in another form.
    keys = [norm(Path(name).name[:240]) for name in names]
    found = {key: [] for key in keys}
    for d in db.execute(
        """SELECT d.id,d.name,d.title,d.imported,f.size,
        EXISTS(SELECT 1 FROM trash t WHERE t.doc=d.id) trash,
        EXISTS(SELECT 1 FROM files p WHERE p.doc=d.id AND p.version=d.version
        AND p.role='preview-1') preview
        FROM documents d JOIN files f ON f.doc=d.id AND f.role='original' ORDER BY d.id DESC"""
    ):
        same = found.get(norm(d["name"]))
        if same is not None and len(same) < 5:
            same.append(dict(d))
    return [found[key] for key in keys]
