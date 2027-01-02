"""Does a page without text show only dirt? Such a page stays, but nobody has to check it.

Writing consists of thin lines on clean paper. Mould and water leave soft patches, and what is
dark in them lies on a dark ground. When in doubt, the page counts as written on.
"""

import numpy as np
from PIL import Image, ImageFilter

from .core import event
from .pictures import load, paper

# Added to the source of a page. It says why the missing text is no reason to look.
NOTE = " · vermutlich unbeschrieben"
NO_TEXT = "Kein lesbarer Text"
TURNED = "Seite vermutlich gedreht"

# All sizes in pixels of a page that is 1130 wide, so 5.4 pixels are one millimetre.
PEN = 9
FAINT = 30
# Specks in mould reach 15, a short word about 30. A single small digit can be missed.
SHORTEST = 20
# In the middle of mould, specks join up to 30. There a mark has to be 7 millimetres long.
SHORTEST_IN_DIRT = 38
GROUND = 4
FOLD = 7
CREASE = 8
SOFT = 25
SHARP = 90
MOST = 0.08
MARGIN = 12
HOLE = (20, 44)
MAX_MARKS = 60_000


def groups(mask):
    """The boxes of all connected marks as (top, bottom, left, right)."""
    runs = []
    parent = []

    def top(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    before = []
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    for y in np.flatnonzero(mask.any(axis=1)):
        starts, ends = np.flatnonzero(edges[y] == 1), np.flatnonzero(edges[y] == -1)
        now = []
        for a, b in zip(starts.tolist(), ends.tolist()):
            i = len(runs)
            runs.append((int(y), a, b))
            parent.append(i)
            for j in before:
                if runs[j][0] == y - 1 and runs[j][1] <= b and a <= runs[j][2]:
                    parent[top(j)] = top(i)
            now.append(i)
        before = now
    boxes = {}
    for i, (y, a, b) in enumerate(runs):
        t, u, left, right = boxes.get(top(i), (y, y + 1, a, b))
        boxes[top(i)] = (min(t, y), max(u, y + 1), min(left, a), max(right, b))
    return list(boxes.values())


def creases(depth):
    """Rows of a crease: a mark across most of the page that is thinner than any writing."""

    def share(part):
        return (part > CREASE).any(axis=0).mean() if len(part) else 0

    found = np.zeros(len(depth), bool)
    dark = (depth > CREASE).mean(axis=1)
    for y in np.flatnonzero(dark > 0.15):
        a, b = max(0, y - FOLD // 2), y + FOLD // 2 + 1
        near = max(share(depth[max(0, a - 6) : a]), share(depth[b : b + 6]))
        if share(depth[a:b]) > 0.6 and near < 0.3:
            found[a:b] = True
    return found


def hole(box, shape):
    """Filing holes: round, of a fixed size and close to the edge of the sheet."""
    top, bottom, left, right = box
    high, wide = bottom - top, right - left
    middle = (top + bottom) / 2, (left + right) / 2
    edge = min(*middle, shape[0] - middle[0], shape[1] - middle[1])
    return HOLE[0] <= min(high, wide) and max(high, wide) <= HOLE[1] and edge < 90


def only_dirt(path):
    """Checks the preview of a page. That is our own picture, not the uploaded file."""
    gray = load(path).filter(ImageFilter.BoxBlur(1))
    white = paper(gray)
    if white < 200:
        return False
    depth = np.clip(white - np.asarray(gray, np.float32), 0, 255)
    # Opening removes every line that is thinner than a pen stroke. Patches remain.
    patches = Image.fromarray(depth.astype(np.uint8)).filter(ImageFilter.MinFilter(PEN))
    patches = patches.filter(ImageFilter.MaxFilter(PEN))
    ground = np.asarray(patches.filter(ImageFilter.BoxBlur(3 * PEN)), np.float32)
    around = np.asarray(patches.filter(ImageFilter.BoxBlur(PEN)), np.float32)
    patches = np.asarray(patches, np.float32)
    if (patches > SOFT).mean() > MOST:
        return False
    lines = depth - patches
    marks = (lines > FAINT) & (lines > around)
    marks[creases(depth)] = False
    marks[:, creases(depth.T)] = False
    # Printed shapes and photos end abruptly, dirt fades out.
    steps = np.zeros(depth.shape, bool)
    steps[:, 4:] = abs(patches[:, 4:] - patches[:, :-4]) > SHARP
    steps[4:] |= abs(patches[4:] - patches[:-4]) > SHARP
    for box in groups(patches > SOFT):
        if hole(box, depth.shape):
            top, bottom, left, right = box
            area = slice(max(0, top - 5), bottom + 5), slice(max(0, left - 5), right + 5)
            marks[area] = steps[area] = False
    # The scanner leaves shadows along the edge.
    for found in (marks, steps):
        found[:MARGIN] = found[-MARGIN:] = found[:, :MARGIN] = found[:, -MARGIN:] = False
    if steps.any() or marks.sum() > MAX_MARKS:
        return False
    # Letters of one word are only a pixel or two apart.
    marks = np.asarray(Image.fromarray(marks).convert("L").filter(ImageFilter.MaxFilter(3))) > 0
    for top, bottom, left, right in groups(marks):
        dirt = ground[(top + bottom) // 2, (left + right) // 2] > GROUND
        if max(bottom - top, right - left) >= (SHORTEST_IN_DIRT if dirt else SHORTEST):
            return False
    return True


def settle(pages, pictures, alive=None):
    """Take the hint from pages with nothing on them. Another page has to carry the text."""
    if not any(p["text"].strip() and p["warning"] in ("", TURNED) for p in pages):
        return False
    changed = False
    for page in pages:
        path = pictures.get(f"preview-{page['number']}")
        if page["warning"] != NO_TEXT or not path:
            continue
        if alive:
            alive()
        try:
            dirt = only_dirt(str(path))
        except (OSError, ValueError):
            # Without a readable picture the hint stays.
            continue
        if dirt:
            page["warning"] = ""
            page["source"] += NOTE
            changed = True
    return changed


def summary(pages):
    return ", ".join(f"S. {p['number']} {p['warning']}" for p in pages if p["warning"])


WAITING = f"""FROM documents d JOIN jobs j ON j.doc=d.id
WHERE d.id>coalesce((SELECT CAST(value AS INTEGER) FROM settings WHERE key='stains_checked'),0)
AND d.state!='filed' AND j.state='done' AND d.id NOT IN (SELECT doc FROM trash)
AND EXISTS (SELECT 1 FROM pages p
  WHERE p.doc=d.id AND p.version=d.version
  AND p.warning!='' AND p.warning='{NO_TEXT}')"""


def check_next(archive):
    """One document that was already waiting in the inbox before this check existed."""
    with archive.connect() as db:
        row = db.execute(f"SELECT d.id,d.version {WAITING} ORDER BY d.id LIMIT 1").fetchone()
        if not row:
            archive.progress.rest("stains")
            return False
        doc, version = row
        pages = [
            dict(r)
            for r in db.execute(
                """SELECT number,text,source,warning FROM pages WHERE doc=? AND version=?
                ORDER BY number""",
                (doc, version),
            )
        ]
        pictures = {
            role: archive.home / path
            for role, path in db.execute(
                "SELECT role,path FROM files WHERE doc=? AND version=? AND role LIKE 'preview-%'",
                (doc, version),
            )
        }
    before = summary(pages)
    with archive.progress.document("stains", doc, "stains"):
        changed = settle(pages, pictures)
    with archive.connect(True) as db:
        now = db.execute("SELECT version,warning FROM documents WHERE id=?", (doc,)).fetchone()
        if changed and now and now[0] == version:
            db.executemany(
                "UPDATE pages SET source=?,warning=? WHERE doc=? AND version=? AND number=?",
                [(p["source"], p["warning"], doc, version, p["number"]) for p in pages],
            )
            notes = [summary(pages) if n == before else n for n in now[1].split(" · ")]
            db.execute(
                "UPDATE documents SET warning=? WHERE id=?",
                (" · ".join(filter(None, notes)), doc),
            )
            event(db, doc, "Hinweis auf fehlenden Text entfernt", "Seite ohne Schrift")
        db.execute(
            "INSERT OR REPLACE INTO settings(key,value) VALUES ('stains_checked',?)", (str(doc),)
        )
    return True
