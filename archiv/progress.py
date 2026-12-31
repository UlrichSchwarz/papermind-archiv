"""What the background work is doing right now. Kept in memory, a restart begins anew."""

import os
import re
import time
from contextlib import contextmanager
from itertools import islice

from . import checks, fullscan, stains, twins
from .isolation import page_count

# In the order in which the worker takes them.
WAITING = {
    "read": "FROM jobs WHERE state IN ('queued','working')",
    "stains": stains.WAITING,
    "twins": twins.WAITING,
    "checks": checks.WAITING,
}
# An estimate from fewer documents would jump up and down.
ENOUGH = 3


def recognition(work):
    """The step inside the sandbox, seen from the names of its files. Their content is not read."""
    try:
        with os.scandir(work) as entries:
            found = {e.name: e.is_dir(follow_symlinks=False) for e in islice(entries, 1000)}
        if "1.jpg" in found:
            return "pictures", 0
        folder = next(
            (n for n, is_dir in found.items() if is_dir and n.startswith("ocrmypdf.io.")), ""
        )
        if not folder:
            return ("text" if "page-count" in found else "prepare"), 0
        with os.scandir(work / folder) as entries:
            names = [e.name for e in islice(entries, 5000)]
    except OSError:
        # The folder is gone as soon as the document is done.
        return "text", 0
    pages = [int(m[1]) for n in names if (m := re.fullmatch(r"(\d{6})_rasterize\.png", n))]
    return "text", max(pages, default=0)


class Progress:
    def __init__(self):
        self.now = None
        # Per kind of work: documents done and the start, until nothing of it is left.
        self.runs = {}
        # The full scan, the documents done and the time when it was first seen.
        self.scanned = None

    @contextmanager
    def document(self, kind, doc, step):
        run = self.runs.setdefault(kind, {"done": 0, "start": time.monotonic()})
        self.now = {"kind": kind, "doc": doc, "since": time.monotonic(), "step": step, "work": None}
        try:
            yield
        finally:
            self.now = None
            run["done"] += 1

    def step(self, name, work=None):
        if self.now:
            self.now = {**self.now, "step": name, "work": work}

    def rest(self, kind):
        self.runs.pop(kind, None)

    def scan(self, db, pace):
        """The full scan runs beside the other work and takes much longer."""
        run = fullscan.live(db, pace)
        done, clock = run["total"] - run["left"], time.monotonic()
        if not self.scanned or self.scanned[0] != run["started"]:
            self.scanned = run["started"], done, clock
        fresh = done - self.scanned[1]
        now = fullscan.current(db, pace)
        return {
            "kind": "service" if run["auto"] else "scan",
            "done": done,
            "total": run["total"],
            "remaining": round((clock - self.scanned[2]) / fresh * run["left"])
            if fresh >= ENOUGH and not run["auto"]
            else None,
            "later": {},
            "current": now and now | {"page": 0, "pages": 0},
        }

    def report(self, db, pace=None):
        now = self.now
        left = {k: db.execute(f"SELECT count(*) {sql}").fetchone()[0] for k, sql in WAITING.items()}
        # One document at a time is read again for the scan.
        own = db.execute(
            """SELECT count(*) FROM scan_docs s JOIN jobs j ON j.doc=s.doc
            WHERE s.queued!='' AND j.state IN ('queued','working')"""
        ).fetchone()[0]
        if (
            pace
            and fullscan.load(db)["state"] == "running"
            and left["read"] <= own
            and not left["checks"]
        ):
            return self.scan(db, pace)
        kind = now["kind"] if now else next((k for k, n in left.items() if n), None)
        if not kind:
            return {"kind": None}
        clock = time.monotonic()
        run = self.runs.get(kind, {"done": 0, "start": clock})
        # Between two requests to the database, the current document may already be done.
        waiting = max(left[kind], 1 if now else 0)
        result = {
            "kind": kind,
            "done": run["done"],
            "total": run["done"] + waiting,
            "remaining": round((clock - run["start"]) / run["done"] * waiting)
            if run["done"] >= ENOUGH
            else None,
            "later": {k: n for k, n in left.items() if n and k != kind},
            "current": None,
        }
        if now:
            step, page, pages = now["step"], 0, 0
            if now["work"]:
                step, page = recognition(now["work"])
                pages = page_count(now["work"])
            title = db.execute("SELECT title FROM documents WHERE id=?", (now["doc"],)).fetchone()
            result["current"] = {
                "doc": now["doc"],
                "title": title[0] if title else "",
                "step": step,
                "page": page,
                "pages": max(page, pages),
                "seconds": round(clock - now["since"]),
            }
        return result
