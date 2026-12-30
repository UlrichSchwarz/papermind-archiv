"""Find documents that were scanned or imported twice.

The file is never the same after a second scan. The recognised text finds the documents that
may be the same: letters of a series share nearly all words, dates and other numbers tell them
apart. Whether it is the same sheet is then decided by the pictures of the pages.
"""

import re
from collections import Counter

from .core import norm

NOTICE = "Mögliche Dublette"
# The same invoice number of one sender, but another page. It could be a corrected bill.
KNOWN = "Rechnungsnummer schon vorhanden"
# A higher number compares the whole archive again.
METHOD = 3
# Below this, photos and separator sheets would look the same.
MIN_TOKENS = 6
MAX_TEXT = 200_000
# The pictures of more pages would take minutes. Their text was compared.
MAX_PICTURES = 30
MONTH = re.compile(
    r"\b(?:januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember"
    r"|january|february|march|may|june|july|october|december)\b"
)
DATE = re.compile(r"\b(\d{1,2})\s?[./]\s?(\d{1,2})\s?[./]\s?(?:20)?(\d\d)\b")


def facts(text, exact=False):
    text = norm(text[:MAX_TEXT])
    dates = {
        (int(d), int(m), int(y))
        for d, m, y in DATE.findall(text)
        if 0 < int(d) < 32 and 0 < int(m) < 13
    }
    words = Counter(re.findall(r"[^\W\d_]{4,}", text))
    return {
        "exact": exact,
        "words": words,
        "numbers": Counter(re.sub(r"\D", "", n) for n in re.findall(r"\d[\d.,:/-]*", text)),
        # Two readings of one sheet can miss a date, but both do not have a different one.
        "dates": dates | set(MONTH.findall(text)),
    }


def overlap(a, b, extra=0):
    total = a.total() + b.total()
    return 1.0 if not total else 2 * ((a & b).total() + extra) / total


def misread(a, b):
    """Numbers of the same length that differ in a single digit."""
    left, right = list((a - b).elements()), list((b - a).elements())
    count = 0
    for number in left:
        for other in right:
            if len(number) == len(other) and sum(x != y for x, y in zip(number, other)) == 1:
                right.remove(other)
                count += 1
                break
    return count


def same(a, b):
    if min(d["words"].total() + d["numbers"].total() for d in (a, b)) < MIN_TOKENS:
        return False
    if a["dates"] - b["dates"] and b["dates"] - a["dates"]:
        return False
    if overlap(a["words"], b["words"]) < 0.8:
        return False
    if a["exact"] and b["exact"]:
        # No text recognition was involved, so no error of it can explain a difference.
        return a["words"] == b["words"] and a["numbers"] == b["numbers"]
    amount = max(a["numbers"].total(), b["numbers"].total())
    # An error of the text recognition is rare. More of them are real differences.
    slips = min(misread(a["numbers"], b["numbers"]), max(1, amount // 10))
    return overlap(a["numbers"], b["numbers"], slips) >= 0.85


def candidates(db, doc, texts):
    """The search index already knows which documents share rare words and numbers."""
    found = set()
    for text in sorted(texts, key=len, reverse=True)[:3]:
        tokens = {t for t in re.findall(r"\w+", norm(text[:MAX_TEXT])) if len(t) <= 40}
        numbers = sorted((t for t in tokens if any(c.isdigit() for c in t)), key=len)[-14:]
        words = sorted((t for t in tokens if t.isalpha() and len(t) > 3), key=len)[-14:]
        if not numbers + words:
            continue
        found |= {
            r[0]
            for r in db.execute(
                """SELECT doc FROM pages_fts WHERE pages_fts MATCH ? AND number IS NOT NULL
                AND doc!=? ORDER BY bm25(pages_fts) LIMIT 40""",
                (" OR ".join(f'"{t}"' for t in numbers + words), doc),
            )
        }
    return found


def readings(db, doc, version):
    return db.execute(
        "SELECT number,text,source FROM pages WHERE doc=? AND version=? ORDER BY number",
        (doc, version),
    ).fetchall()


def written(pages):
    return facts(" ".join(p["text"] for p in pages), all("OCR" not in p["source"] for p in pages))


def previews(archive, db, doc, version):
    return {
        role: str(archive.home / path)
        for role, path in db.execute(
            "SELECT role,path FROM files WHERE doc=? AND version=? AND role LIKE 'preview-%'",
            (doc, version),
        )
    }


def printed(pages, pictures):
    """The pictures in order. Blank backs do not count, not every import removes them."""
    from .sheets import looks_blank

    paths = [(p["text"], pictures.get(f"preview-{p['number']}")) for p in pages]
    return [path for text, path in paths if text.strip() or not path or not looks_blank(path)]


def look_same(a, b, limit):
    # Loaded on demand, because most documents have no counterpart.
    from .pictures import same_page

    return (
        len(a) == len(b)
        and None not in a + b
        and all(same_page(x, y, limit) for x, y in zip(a[:MAX_PICTURES], b[:MAX_PICTURES]))
    )


def search(archive, doc, version, pages, pictures, alive=None):
    """Compare one document with the archive. This takes time, so nothing is locked."""
    from .pictures import SAME, SAME_DOUBTFUL

    own, shown = written(pages), printed(pages, pictures)
    found = []
    with archive.connect() as db:
        others = candidates(db, doc, [p["text"] for p in pages])
        checked = {
            r[0]
            for r in db.execute(
                """SELECT t.a+t.b-? FROM twins t JOIN twin_checks c ON c.doc=t.a+t.b-?
                JOIN documents d ON d.id=c.doc AND d.version=c.version
                WHERE ? IN (t.a,t.b) AND c.method=? AND (SELECT version FROM documents WHERE id=?)=?""",
                (doc, doc, doc, METHOD, doc, version),
            )
        }
    for other in sorted(others):
        if other in checked:
            found.append(other)
            continue
        with archive.connect() as db:
            row = db.execute("SELECT version FROM documents WHERE id=?", (other,)).fetchone()
            theirs = readings(db, other, row[0])
            files = previews(archive, db, other, row[0])
        text = written(theirs)
        if not same(own, text):
            continue
        if alive:
            alive()
        doubt = own["numbers"] - text["numbers"] and text["numbers"] - own["numbers"]
        limit = SAME_DOUBTFUL if doubt else SAME
        if look_same(shown, printed(theirs, files), limit):
            found.append(other)
    return found


def remember(db, doc, version, found):
    db.execute("DELETE FROM twins WHERE kept=0 AND (a=? OR b=?)", (doc, doc))
    db.executemany(
        "INSERT OR IGNORE INTO twins(a,b) VALUES (?,?)",
        [(min(doc, other), max(doc, other)) for other in found],
    )
    db.execute("INSERT OR REPLACE INTO twin_checks VALUES (?,?,?)", (doc, version, METHOD))


# A pair from an older comparison only counts once it was checked again.
PAIRS = f"""SELECT a,b FROM twins WHERE kept=0
AND EXISTS (SELECT 1 FROM twin_checks c WHERE c.doc IN (a,b) AND c.method={METHOD})"""


def partners(db, doc, *, trash=False):
    """Documents that are probably the same as this one."""
    found = {a + b - doc for a, b in db.execute(PAIRS + " AND ? IN (a,b)", (doc,))}
    if not trash:
        found -= {r[0] for r in db.execute("SELECT doc FROM trash")}
    return sorted(found)


def namesakes(db, doc):
    """The same invoice number of one sender, unless it is the reminder or another bill."""
    return [
        r[0]
        for r in db.execute(
            """SELECT y.id FROM documents x JOIN documents y
            ON y.refkey=x.refkey AND y.party=x.party AND y.id!=x.id
            WHERE x.id=? AND x.refkey!='' AND x.party!=''
            AND (x.kind='' OR y.kind='' OR x.kind=y.kind) AND (x.day='' OR y.day='' OR x.day=y.day)
            AND y.id NOT IN (SELECT doc FROM trash)
            AND NOT EXISTS (SELECT 1 FROM twins WHERE kept=1 AND a=min(x.id,y.id) AND b=max(x.id,y.id))""",
            (doc,),
        )
    ]


def overview(db):
    """All open pairs, and how many documents would go if one of each kind stayed."""
    gone = {r[0] for r in db.execute("SELECT doc FROM trash")}
    pairs = sorted((a, b) for a, b in db.execute(PAIRS) if a not in gone and b not in gone)
    root = {}

    def top(doc):
        while root.setdefault(doc, doc) != doc:
            doc = root[doc]
        return doc

    count = 0
    for a, b in pairs:
        a, b = top(a), top(b)
        if a != b:
            root[max(a, b)] = min(a, b)
            count += 1
    return {
        "count": count,
        "pairs": pairs,
        "waiting": db.execute(f"SELECT count(*) {WAITING}").fetchone()[0],
    }


WAITING = f"""FROM documents d JOIN jobs j ON j.doc=d.id LEFT JOIN twin_checks c ON c.doc=d.id
WHERE j.state='done' AND d.version>0 AND d.id NOT IN (SELECT doc FROM trash)
AND (c.doc IS NULL OR c.version!=d.version OR c.method!={METHOD})"""


def settle(db, docs):
    """Only a document with a counterpart carries the notice. What is filed stays filed."""
    for doc in docs:
        row = db.execute(
            "SELECT state,warning FROM documents WHERE id=? AND id NOT IN (SELECT doc FROM trash)",
            (doc,),
        ).fetchone()
        if not row:
            continue
        notes = [note for note in row["warning"].split(" · ") if note not in ("", NOTICE, KNOWN)]
        if row["state"] != "filed" or NOTICE in row["warning"] or KNOWN in row["warning"]:
            if partners(db, doc):
                notes.append(NOTICE)
            elif namesakes(db, doc):
                notes.append(KNOWN)
        warning = " · ".join(notes)
        if warning != row["warning"]:
            db.execute("UPDATE documents SET warning=? WHERE id=?", (warning, doc))


def check_next(archive):
    """One document of the archive that was not compared yet. Runs when nothing else waits."""
    with archive.connect() as db:
        row = db.execute(f"SELECT d.id,d.version {WAITING} ORDER BY d.id LIMIT 1").fetchone()
        if not row:
            archive.progress.rest("twins")
            return False
        doc, version = row
    with archive.progress.document("twins", doc, "compare"):
        check(archive, doc, version)
    return True


def check(archive, doc, version):
    with archive.connect() as db:
        pages, pictures = readings(db, doc, version), previews(archive, db, doc, version)
    found = search(archive, doc, version, pages, pictures)
    with archive.connect(True) as db:
        now = db.execute("SELECT version FROM documents WHERE id=?", (doc,)).fetchone()
        if now and now[0] == version:
            before = partners(db, doc)
            remember(db, doc, version, found)
            settle(db, {doc, *before, *found})


def keep(db, a, b):
    """The owner compared both and wants both."""
    db.execute(
        "INSERT INTO twins(a,b,kept) VALUES (?,?,1) ON CONFLICT(a,b) DO UPDATE SET kept=1",
        (min(a, b), max(a, b)),
    )
    settle(db, (a, b))
