"""Find documents that were scanned or imported twice.

The file is never the same after a second scan, so the recognised text decides. Letters of a
series share nearly all words. Dates and other numbers tell them apart.
"""

import re
from collections import Counter

from .core import norm

NOTICE = "Mögliche Dublette"
# A higher number compares the whole archive again.
METHOD = 1
# Below this, blank forms and photos would look the same.
MIN_TOKENS = 12
MAX_TEXT = 200_000
MONTH = re.compile(
    r"\b(?:januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember)\b"
)
DATE = re.compile(r"\b(\d{1,2})\s?[./]\s?(\d{1,2})\s?[./]\s?(?:20)?(\d\d)\b")


def facts(text):
    text = norm(text[:MAX_TEXT])
    dates = {
        (int(d), int(m), int(y))
        for d, m, y in DATE.findall(text)
        if 0 < int(d) < 32 and 0 < int(m) < 13
    }
    words = Counter(re.findall(r"[^\W\d_]{4,}", text))
    return {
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


def check(db, doc, version, texts):
    """Compare one text with the archive and remember the result."""
    db.execute("DELETE FROM twins WHERE kept=0 AND (a=? OR b=?)", (doc, doc))
    own = facts(" ".join(texts))
    for other in candidates(db, doc, texts):
        rows = db.execute(
            """SELECT p.text FROM pages p JOIN documents d ON d.id=p.doc AND d.version=p.version
            WHERE p.doc=? ORDER BY p.number""",
            (other,),
        )
        if same(own, facts(" ".join(r[0] for r in rows))):
            db.execute(
                "INSERT OR IGNORE INTO twins(a,b) VALUES (?,?)", (min(doc, other), max(doc, other))
            )
    db.execute("INSERT OR REPLACE INTO twin_checks VALUES (?,?,?)", (doc, version, METHOD))


# The same invoice number of one sender counts too, unless it is the reminder or another bill.
PAIRS = """SELECT a,b FROM (
 SELECT a,b FROM twins WHERE kept=0 {twins}
 UNION SELECT min(x.id,y.id),max(x.id,y.id) FROM documents x JOIN documents y
 ON y.refkey=x.refkey AND y.party=x.party AND y.id!=x.id
 WHERE x.refkey!='' AND x.party!='' AND (x.kind='' OR y.kind='' OR x.kind=y.kind)
 AND (x.day='' OR y.day='' OR x.day=y.day) {reference})
WHERE NOT EXISTS (SELECT 1 FROM twins k WHERE k.kept=1 AND k.a=min(q.a,q.b) AND k.b=max(q.a,q.b))"""
PAIRS = PAIRS.replace("reference})", "reference}) q")


def partners(db, doc, *, trash=False):
    """Documents that are probably the same as this one."""
    rows = db.execute(PAIRS.format(twins="AND ? IN (a,b)", reference="AND x.id=?"), (doc, doc))
    found = {a if b == doc else b for a, b in rows}
    if not trash:
        found -= {r[0] for r in db.execute("SELECT doc FROM trash")}
    return sorted(found)


def overview(db):
    """All open pairs, and how many documents would go if one of each kind stayed."""
    gone = {r[0] for r in db.execute("SELECT doc FROM trash")}
    pairs = sorted(
        (a, b)
        for a, b in db.execute(PAIRS.format(twins="", reference=""))
        if a not in gone and b not in gone
    )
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
        notes = [note for note in row["warning"].split(" · ") if note and note != NOTICE]
        if (row["state"] != "filed" or NOTICE in row["warning"]) and partners(db, doc):
            notes.append(NOTICE)
        warning = " · ".join(notes)
        if warning != row["warning"]:
            db.execute("UPDATE documents SET warning=? WHERE id=?", (warning, doc))


def check_next(archive):
    """One document of the archive that was not compared yet. Runs when nothing else waits."""
    with archive.connect() as db:
        if not db.execute(f"SELECT 1 {WAITING} LIMIT 1").fetchone():
            return False
    with archive.connect(True) as db:
        row = db.execute(f"SELECT d.id,d.version {WAITING} ORDER BY d.id LIMIT 1").fetchone()
        if not row:
            return False
        doc, version = row
        texts = [
            r[0]
            for r in db.execute(
                "SELECT text FROM pages WHERE doc=? AND version=? ORDER BY number", (doc, version)
            )
        ]
        before = partners(db, doc)
        check(db, doc, version, texts)
        settle(db, {doc, *before, *partners(db, doc)})
    return True


def keep(db, a, b):
    """The owner compared both and wants both."""
    db.execute(
        "INSERT INTO twins(a,b,kept) VALUES (?,?,1) ON CONFLICT(a,b) DO UPDATE SET kept=1",
        (min(a, b), max(a, b)),
    )
    settle(db, (a, b))
