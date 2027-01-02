"""Read, describe and summarize documents that are already in the archive once more.

The owner starts it, for example after a change of the AI, or a service in the background keeps
everything up to date with a share of the time. Each document gets one entry in its history that
says what was done and by which AI. What the owner has entered is never replaced.
"""

import json
import logging
import time
from functools import partial
from typing import Literal

from pydantic import BaseModel, Field

from . import ai_fields, history, stains, twins
from .contracts import LocalAI
from .core import change_summary, event, index_metadata, label, norm, refkey, type_checked
from .local_ai import (
    MAX_TEXT,
    UNCLEAR,
    BadAnswer,
    Refused,
    Service,
    Unavailable,
    ask,
    enough,
    own_kinds,
    reading,
    renew,
)
from .processing import DECISION, ai_evidence, is_payslip, same_kind, title_kind
from .search import agent_rights, agent_tags

# In this order, because the AI reads what the text recognition has found.
STEPS = ("ocr", "metadata", "summary")
KEY = "full_scan"
SERVICE = "scan_service"
DONE = "Komplettscan"
NOTHING = "Komplettscan ohne Ergebnis"
STARTED = "Komplettscan gestartet"
# What is left to do for each document of the present scan, and what has come out of it.
# queued holds the job as it was, while the text recognition has the document.
TABLE = """CREATE TABLE IF NOT EXISTS scan_docs (doc INTEGER PRIMARY KEY, todo TEXT NOT NULL,
done TEXT NOT NULL DEFAULT '{}', queued TEXT NOT NULL DEFAULT '',
tries INTEGER NOT NULL DEFAULT 0)"""
# The last attempt for each document, kept beyond the scan.
MARKS = """CREATE TABLE IF NOT EXISTS scan_marks (doc INTEGER, step TEXT, origin TEXT NOT NULL,
version INTEGER NOT NULL, result TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(doc,step))"""
# What the service has finished in the last days, for the dashboard.
SERVED = "CREATE TABLE IF NOT EXISTS scan_served (at INTEGER NOT NULL, doc INTEGER NOT NULL)"
# Without it, plan() reads all events once for every document.
PROPOSALS = """CREATE INDEX IF NOT EXISTS events_proposals ON events(doc)
WHERE action='KI-Scan eingeordnet'"""
DAY = 24 * 3600
ATTEMPTS = 2
# After so many refusals in a row, the AI is the problem and not the documents.
REFUSALS = 3
AGAIN = 7 * 24 * 3600
LOOK = 60
LATER = 3600
SHOWN = 100
TOO_LITTLE = "Das Dokument hat zu wenig lesbaren Text für die KI."
CHANGED_AI = "Die KI wurde inzwischen geändert oder ausgeschaltet."
UNREADABLE = "Papermind konnte die Antwort nicht verarbeiten."
AGENT = "Die neuen Angaben hätten einem Agenten Zugriff gegeben. Es wurde nichts geändert."

Step = Literal["ocr", "metadata", "summary"]


class Wish(BaseModel, extra="forbid"):
    kinds: list[Step] = Field(min_length=1, max_length=3)
    scope: Literal["all", "inbox", "filed"] = "all"
    which: Literal["all", "missing"] = "missing"
    # The AI that the owner has seen when starting. Empty for the text recognition alone.
    origin: str = Field(default="", max_length=1000)


class Background(BaseModel, extra="forbid"):
    """The service that works on its own, and how much of the time it may use."""

    active: bool = Field(default=False, strict=True)
    kinds: list[Step] = Field(default=list(STEPS), max_length=3)
    share: int = Field(default=30, strict=True, ge=10, le=100)
    # The online AI that the owner has agreed to.
    agreed: str = Field(default="", max_length=1000)

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key=?", (SERVICE,)).fetchone()
        return cls.model_validate_json(row[0]) if row else cls()

    def allowed(self, service):
        """The steps that can be done with the present AI."""
        ai = service.ready and (not service.online or self.agreed == service.origin)
        return [k for k in STEPS if k in self.kinds and (k == "ocr" or ai)]


class Pace:
    """What the scan is doing right now and how long it rests. A restart begins anew."""

    def __init__(self):
        self.now = None
        self.rests = {}
        self.error = ""
        # The service has looked and found nothing to do.
        self.idle = False

    def left(self, name):
        return max(0, self.rests.get(name, 0) - time.monotonic())

    def resting(self, name):
        return self.left(name) > 0

    def rest(self, name, seconds):
        self.rests[name] = time.monotonic() + seconds

    def worked(self, db, run, name, seconds):
        if run["auto"]:
            self.rest(name, seconds * (100 / Background.load(db).share - 1))


def load(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    return json.loads(row[0]) if row else {"state": "never", "auto": False}


def store_run(db, run):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (KEY, json.dumps(run)))


OPEN = """FROM scan_docs s JOIN documents d ON d.id=s.doc JOIN jobs j ON j.doc=d.id
WHERE s.todo!='[]' AND d.id NOT IN (SELECT doc FROM trash)"""


def plan(db, wish, service, auto=False, doc=None):
    """The steps for every document that needs them, the newest documents first."""
    rows = db.execute(
        """SELECT d.id,d.version,d.state,j.state job,g.body!='' written,g.origin,g.version read,
        EXISTS(SELECT 1 FROM pages p WHERE p.doc=d.id AND p.version=d.version
            AND p.warning!='' AND p.warning NOT IN (?,?)) flawed,
        coalesce((SELECT e.detail FROM events e WHERE e.doc=d.id
            AND e.action='KI-Scan eingeordnet' ORDER BY e.id DESC LIMIT 1),'') proposal
        FROM documents d JOIN jobs j ON j.doc=d.id LEFT JOIN digests g ON g.doc=d.id
        WHERE j.state IN ('done','error') AND d.id NOT IN (SELECT doc FROM trash)
        AND (?='all' OR (?='filed')=(d.state='filed')) AND (? IS NULL OR d.id=?)
        ORDER BY d.id DESC""",
        (stains.NO_TEXT, stains.TURNED, wish.scope, wish.scope, doc, doc),
    ).fetchall()
    kinds = [k for k in STEPS if k in wish.kinds]
    if wish.which == "all":
        return {r["id"]: list(kinds) for r in rows}
    marks = {(m["doc"], m["step"]): m for m in db.execute("SELECT * FROM scan_marks")}

    def settled(r, step):
        """Another attempt with the same text and the same AI would change nothing."""
        m = marks.get((r["id"], step))
        if not m or m["version"] != r["version"]:
            return False
        if m["result"] == "empty":
            return True
        if step != "ocr" and m["origin"] != service.origin:
            return False
        if m["result"] == "ok":
            # The owner has deleted the summary. Only the owner asks for it again.
            return step != "summary" or auto
        return auto and time.time() - m["at"] < AGAIN

    found = {}
    for r in rows:
        missing = {
            "ocr": r["job"] == "error" or not r["version"] or r["flawed"],
            "metadata": r["proposal"] != service.origin,
            "summary": not r["written"]
            or r["origin"] != service.origin
            or r["read"] != r["version"],
        }
        steps = [k for k in kinds if missing[k] and not settled(r, k)]
        # A new text deserves a new look at everything.
        if steps:
            found[r["id"]] = list(kinds) if steps[0] == "ocr" else steps
    return found


def count(db, wish):
    found = plan(db, wish, Service.load(db))
    return {
        "documents": len(found),
        "texts": sum(any(k != "ocr" for k in steps) for steps in found.values()),
    }


def begin(db, wish, service, auto=False):
    found = plan(db, wish, service, auto)
    if not found:
        return False
    # The text recognition still has the others, and their jobs are settled later.
    db.execute("DELETE FROM scan_docs WHERE queued=''")
    db.executemany(
        "INSERT INTO scan_docs(doc,todo) VALUES (?,?)",
        [
            (doc, json.dumps(steps))
            for doc, steps in found.items()
            if not db.execute("SELECT 1 FROM scan_docs WHERE doc=?", (doc,)).fetchone()
        ],
    )
    ai = any(k != "ocr" for k in wish.kinds)
    store_run(
        db,
        {
            "kinds": [k for k in STEPS if k in wish.kinds],
            "scope": wish.scope,
            "which": wish.which,
            "state": "running",
            "auto": auto,
            "origin": service.origin if ai else "",
            "started": int(time.time()),
            "ended": None,
            "error": "",
            "refused": 0,
        },
    )
    return True


def start(db, wish):
    run = load(db)
    if run["state"] in ("running", "paused") and not run["auto"]:
        raise ValueError("Es läuft schon ein Komplettscan.")
    service = Service.load(db)
    if any(k != "ocr" for k in wish.kinds):
        check_ai(service, wish.origin)
    if run["state"] == "running":
        stop(db)
    if not begin(db, wish, service):
        raise ValueError("Dafür gibt es gerade kein passendes Dokument.")
    event(db, None, STARTED, ", ".join(load(db)["kinds"]), "Nutzer")


def check_ai(service, origin):
    if not service.ready:
        raise ValueError("Es ist keine KI eingeschaltet. Das geht in den Einstellungen.")
    if service.origin != origin:
        raise ValueError("Die KI wurde inzwischen geändert. Öffne den Komplettscan bitte neu.")


def pause(db, error=""):
    run = load(db)
    if run["state"] == "running" and not run["auto"]:
        store_run(db, run | {"state": "paused", "error": error})


def resume(db, origin):
    """With another AI, the owner has seen its name and has agreed to it."""
    run = load(db)
    if run["state"] != "paused":
        raise ValueError("Der Komplettscan ist nicht angehalten.")
    if run["origin"]:
        check_ai(Service.load(db), origin)
        run["origin"] = origin
    store_run(db, run | {"state": "running", "error": "", "refused": 0})


def stop(db):
    """What is already done for a document stays and is written into its history."""
    run = load(db)
    if run["state"] not in ("running", "paused"):
        return
    for r in db.execute(f"SELECT s.* {OPEN}").fetchall():
        if r["queued"]:
            db.execute("UPDATE scan_docs SET todo='[\"ocr\"]' WHERE doc=?", (r["doc"],))
        elif r["done"] != "{}":
            close(db, r["doc"], json.loads(r["done"]), run["auto"])
        else:
            db.execute("DELETE FROM scan_docs WHERE doc=?", (r["doc"],))
    store_run(db, run | {"state": "stopped", "ended": int(time.time())})


def configure(db, wish, agreed):
    """The settings of the service. An online AI needs the agreement of the owner."""
    service, before = Service.load(db), Background.load(db)
    ai = any(k != "ocr" for k in wish.kinds)
    if wish.active and not wish.kinds:
        raise ValueError("Wähle mindestens eine Aufgabe aus.")
    if wish.active and ai and not service.ready:
        raise ValueError("Es ist keine KI eingeschaltet. Das geht in den Einstellungen.")
    if wish.active and ai and service.online and agreed != service.origin:
        raise ValueError("Bitte stimme zuerst zu, dass die Texte zum Online-Anbieter gehen.")
    wish = wish.model_copy(
        update={
            "agreed": agreed if service.online else "",
            "kinds": [k for k in STEPS if k in wish.kinds],
        }
    )
    if wish == before:
        return
    db.execute(
        "INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (SERVICE, wish.model_dump_json())
    )
    event(
        db,
        None,
        "Hintergrunddienst geändert",
        f"{wish.share} %" if wish.active else "Ausgeschaltet",
        "Nutzer",
    )
    # It begins again with the new tasks.
    if load(db)["auto"] and (not wish.active or wish.kinds != before.kinds):
        stop(db)


def close(db, doc, done, auto):
    """The one entry in the history of this document."""
    good = [k for k in STEPS if done.get(k, {}).get("ok")]
    texts, changes = [], []
    words = {
        "ocr": ("Text neu erkannt (OCR)", "Text nicht neu erkannt (OCR)"),
        "metadata": ("Metadaten neu gelesen", "Metadaten nicht gelesen"),
        "summary": ("Zusammenfassung neu geschrieben", "Zusammenfassung nicht geschrieben"),
    }
    for step in STEPS:
        if step in done:
            r = done[step]
            texts.append(words[step][not r["ok"]])
            if r["text"]:
                texts.append(r["text"])
            changes += r.get("changes", [])
    models = dict.fromkeys(done[k]["model"] for k in good if done[k].get("model"))
    texts += models or (["Ohne KI"] if good else [])
    # The service tries in vain now and then. That is no news for the document.
    if good or not auto:
        history.keep(db, event(db, doc, DONE if good else NOTHING, " · ".join(texts)), changes)
    if good and auto:
        now = int(time.time())
        db.execute("DELETE FROM scan_served WHERE at<=?", (now - 30 * DAY,))
        db.execute("INSERT INTO scan_served VALUES (?,?)", (now, doc))
    db.execute(
        "UPDATE scan_docs SET todo='[]',done=?,queued='' WHERE doc=?", (json.dumps(done), doc)
    )


def model_name(service):
    return f"KI-Modell: {service.model}" + (
        f" · online bei {service.place}" if service.online else ""
    )


def record(db, r, step, version, result, text="", service=None, changes=()):
    """The outcome of one step. After the last one, the document is done."""
    ai = service if step != "ocr" else None
    db.execute(
        "INSERT OR REPLACE INTO scan_marks VALUES (?,?,?,?,?,?)",
        (r["doc"], step, ai.origin if ai else "", version, result, int(time.time())),
    )
    row = db.execute("SELECT todo,done FROM scan_docs WHERE doc=?", (r["doc"],)).fetchone()
    todo = [k for k in json.loads(row["todo"]) if k != step]
    done = json.loads(row["done"]) | {
        step: {
            "ok": result == "ok",
            "text": text,
            "model": model_name(ai) if ai else "",
            "changes": list(changes),
        }
    }
    if todo:
        db.execute(
            "UPDATE scan_docs SET todo=?,done=?,queued='',tries=0 WHERE doc=?",
            (json.dumps(todo), json.dumps(done), r["doc"]),
        )
    else:
        close(db, r["doc"], done, load(db)["auto"])


def complete(db):
    """Nothing is left."""
    run = load(db)
    if run["state"] == "running" and not db.execute(f"SELECT 1 {OPEN} LIMIT 1").fetchone():
        store_run(db, run | {"state": "done", "ended": int(time.time())})


# Text recognition, in the thread that reads all documents


def read_step(archive):
    """Queue one document at a time, so that a new one never waits for the whole archive."""
    pace = archive.pace
    with archive.connect() as db:
        run = load(db)
        waiting = db.execute("SELECT 1 FROM scan_docs WHERE queued!='' LIMIT 1").fetchone()
        idle = run["state"] != "running" or run["auto"] and pace.resting("ocr")
        if not waiting and (idle or not next_row(db, "ocr")):
            return False
    with archive.connect(True) as db:
        r = db.execute(
            """SELECT s.*,j.state job,j.error,d.version FROM scan_docs s JOIN jobs j ON j.doc=s.doc
            JOIN documents d ON d.id=s.doc WHERE s.queued!='' LIMIT 1"""
        ).fetchone()
        if r and r["job"] in ("queued", "working"):
            return False
        if r:
            before = json.loads(r["queued"])
            result, text = "ok", ""
            if r["job"] == "error":
                result, text = "failed", r["error"]
                if before["version"]:
                    # The earlier text is still there. The document is as good as before.
                    db.execute(
                        "UPDATE jobs SET state=?,error=? WHERE doc=?",
                        (before["job"], before["error"], r["doc"]),
                    )
            record(db, r, "ocr", r["version"], result, text)
            pace.worked(db, run, "ocr", max(0, time.time() - before["at"]))
            complete(db)
            return True
        r = next_row(db, "ocr") if load(db)["state"] == "running" else None
        if r:
            before = {
                "job": r["job"],
                "error": r["error"],
                "version": r["version"],
                "at": time.time(),
            }
            db.execute("UPDATE scan_docs SET queued=? WHERE doc=?", (json.dumps(before), r["doc"]))
            db.execute(
                "UPDATE jobs SET state='queued',error='',attempts=0 WHERE doc=?", (r["doc"],)
            )
        return bool(r)


def next_row(db, *steps):
    return db.execute(
        f"""SELECT s.*,j.state job,j.error,d.version {OPEN} AND s.queued=''
        AND j.state IN ('done','error') AND json_extract(s.todo,'$[0]') IN
        ({",".join("?" for _ in steps)}) ORDER BY s.doc DESC LIMIT 1""",
        steps,
    ).fetchone()


def service_step(archive):
    """Look now and then whether the service has something to do."""
    pace = archive.pace
    if pace.resting("service"):
        return False
    pace.rest("service", LOOK)
    with archive.connect() as db:
        background = Background.load(db)
        if not background.active or load(db)["state"] in ("running", "paused"):
            return False
        service = Service.load(db)
        kinds = background.allowed(service)
        pace.idle = not kinds or not plan(db, Wish(kinds=kinds), service, True)
        if pace.idle:
            return False
    with archive.connect(True) as db:
        if Background.load(db) != background or load(db)["state"] in ("running", "paused"):
            return False
        return begin(db, Wish(kinds=kinds), Service.load(db), True)


# Metadata and summaries, in the thread of the assistant


class Scan:
    """Comes last there: the AI first answers for new documents and for what the owner asks."""

    def __init__(self, store, assistant, writer):
        self.store = store
        self.assistant = assistant
        self.writer = writer
        assistant.last = self.step

    def step(self):
        pace = self.store.pace
        with self.store.connect() as db:
            run = load(db)
            if run["state"] != "running" or run["auto"] and pace.resting("ai"):
                return False
            r = next_row(db, "metadata", "summary")
            service = Service.load(db)
            open_ = r or db.execute(f"SELECT 1 {OPEN} LIMIT 1").fetchone()
        if not r:
            if not open_:
                with self.store.connect(True) as db:
                    complete(db)
            return False
        if not service.ready or service.origin != run["origin"]:
            with self.store.connect(True) as db:
                self.halt(db, run, CHANGED_AI)
            return False
        r, step = dict(r), json.loads(r["todo"])[0]
        begun = time.monotonic()
        pace.now = {"doc": r["doc"], "step": step, "since": begun}
        refused = False
        try:
            finished = getattr(self, step)(service, r, run)
        except (Refused, BadAnswer) as e:
            refused = isinstance(e, Refused)
            last = r["tries"] + 1 >= ATTEMPTS
            with self.store.connect(True) as db:
                if last:
                    self.fail(db, r, step, service, str(e))
                    if refused:
                        self.refusal(db, str(e))
                else:
                    db.execute("UPDATE scan_docs SET tries=tries+1 WHERE doc=?", (r["doc"],))
            if refused and not last:
                pace.error = str(e)
                raise
            finished = True
        except Unavailable as e:
            pace.error = str(e)
            raise
        except Exception:
            logging.getLogger(__name__).exception("Komplettscan")
            with self.store.connect(True) as db:
                self.fail(db, r, step, service, UNREADABLE)
            finished = True
        finally:
            pace.now = None
        pace.error = ""
        with self.store.connect(True) as db:
            now = load(db)
            if now.get("started") == run["started"] and now.get("refused") and not refused:
                store_run(db, now | {"refused": 0})
            pace.worked(db, run, "ai", time.monotonic() - begun)
            complete(db)
        return finished

    def halt(self, db, run, error):
        """The owner decides how a scan of their own goes on. The service tries again later."""
        if run["auto"]:
            stop(db)
            self.store.pace.rest("service", LOOK if error == CHANGED_AI else LATER)
        else:
            pause(db, error)

    def refusal(self, db, error):
        run = load(db)
        if run["state"] != "running":
            return
        run["refused"] += 1
        store_run(db, run)
        if run["refused"] >= REFUSALS:
            self.halt(db, run, error)

    def fail(self, db, r, step, service, text, result="failed"):
        if self.current(db, r, step):
            record(db, r, step, r["version"], result, text, service)

    def current(self, db, r, step):
        """Minutes have passed. The owner may have stopped the scan or changed the document."""
        row = db.execute(
            f"SELECT s.todo,s.queued,d.version {OPEN} AND s.doc=?", (r["doc"],)
        ).fetchone()
        return (
            row
            and not row["queued"]
            and json.loads(row["todo"])[0] == step
            and row["version"] == r["version"]
        )

    def text(self, db, r, step, service, run):
        """The text, or nothing if there is no work with it."""
        wish = Wish(kinds=[step])
        if (
            run["which"] == "missing"
            and "ocr" not in json.loads(r["done"])
            and not plan(db, wish, service, doc=r["doc"])
        ):
            # Since the start, the AI has read it on another way.
            todo = [k for k in json.loads(r["todo"]) if k != step]
            if todo or r["done"] == "{}":
                db.execute("UPDATE scan_docs SET todo=? WHERE doc=?", (json.dumps(todo), r["doc"]))
            else:
                close(db, r["doc"], json.loads(r["done"]), run["auto"])
            return "", 0
        text, pages = reading(db, {"id": r["doc"], "version": r["version"]})
        if not enough(text):
            self.fail(db, r, step, service, TOO_LITTLE, "empty")
            return "", 0
        return text, pages

    def metadata(self, service, r, run):
        with self.store.connect(True) as db:
            text, pages = self.text(db, r, "metadata", service, run)
            if not text:
                return True
            d = dict(db.execute("SELECT * FROM documents WHERE id=?", (r["doc"],)).fetchone())
            timeout = LocalAI.load(db).seconds(pages)
            own = () if service.online else own_kinds(db)
        self.assistant.current = r["doc"], time.monotonic()
        try:
            answer = ask(service, text, timeout, partial(self.assistant.used, service), own)
        finally:
            self.assistant.current = None
        self.assistant.answered = time.time()
        with self.store.connect(True) as db:
            now = db.execute("SELECT * FROM documents WHERE id=?", (r["doc"],)).fetchone()
            if not self.current(db, r, "metadata") or Service.load(db) != service:
                return True
            if dict(now) != d:
                # Someone was faster. The next round begins with what is there now.
                return True
            found = replaced(db, d, answer, text)
            if renew(db, service, [r["doc"]]) and r["job"] == "done" and not r["error"]:
                # Still undecided in the inbox: the same way as every new proposal.
                self.assistant.apply(db, found, answer, service, text)
                changes, note = [], ""
            else:
                changes, note = update(db, d, found, answer, service, text)
            if note == AGENT:
                self.fail(db, r, "metadata", service, note)
            else:
                record(db, r, "metadata", r["version"], "ok", note, service, changes)
        return True

    def summary(self, service, r, run):
        with self.store.connect(True) as db:
            text, _ = self.text(db, r, "summary", service, run)
            if not text:
                return True
            from .summaries import request

            try:
                request(db, r["doc"])
            except ValueError as e:
                self.fail(db, r, "summary", service, str(e), "empty")
                return True
        if not self.writer.step(r["doc"]):
            return False
        with self.store.connect(True) as db:
            if self.current(db, r, "summary"):
                record(db, r, "summary", r["version"], "ok", "", service)
        return True


def automatic(db, d):
    """Papermind has filed it alone and nobody has touched it since."""
    return d["legacy_id"] is None and bool(
        db.execute(
            f"""SELECT 1 FROM events WHERE doc=? AND action='KI-Ablage automatisch'
            AND NOT EXISTS (SELECT 1 FROM events WHERE doc=? AND {DECISION})""",
            (d["id"], d["id"]),
        ).fetchone()
    )


def replaced(db, d, answer, text):
    """The document without those values of an earlier AI for which there is a better one now.

    A value that also stands in the suggestions comes from the text itself or from a rule.
    """
    if d["confirmed"] and not automatic(db, d):
        return d
    found = ai_fields.verified(answer["fields"], text, ai_fields.parties(db))
    known = {
        (r[0], norm(r[1]))
        for r in db.execute("SELECT field,value FROM suggestions WHERE doc=?", (d["id"],))
    }
    empty = {k: "" for k, v in found.items() if d[k] and d[k] != v and (k, norm(d[k])) not in known}
    return d | empty


def emptied(db, doc):
    """Fields that the owner has cleared. Nothing may fill them again."""
    found = set()
    for (fields,) in db.execute(
        """SELECT c.fields FROM event_changes c JOIN events e ON e.id=c.event
        WHERE e.doc=? AND e.actor='Nutzer' ORDER BY e.id""",
        (doc,),
    ):
        for change in json.loads(fields):
            if change.get("old") and not change.get("new"):
                found.add(change["field"])
    return found


def update(db, d, base, answer, service, text):
    """A document that is filed or that the owner has worked on. It stays where it is.

    base is the document without outdated values of an earlier AI.
    """
    doc = d["id"]
    before, rights = history.state(db, doc), agent_rights(db, doc=doc)[0]
    pages = db.execute(
        "SELECT text FROM pages WHERE doc=? AND version=? ORDER BY number", (doc, d["version"])
    ).fetchall()
    first = pages[0][0]
    kind = d["kind"] if answer["kind"] in ("", UNCLEAR) else answer["kind"]
    other = [
        r[0]
        for r in db.execute(
            """SELECT value FROM suggestions WHERE doc=? AND version=? AND field='kind'
            AND decision!='rejected'""",
            (doc, d["version"]),
        )
    ]
    # The same evidence as before an automatic filing. Of a longer text, the AI sees only a part.
    sound = (
        len(text) <= MAX_TEXT
        and all(same_kind(value, kind) for value in other)
        and not ai_evidence(
            " ".join(text.split()),
            kind,
            answer["title"],
            answer["summary"],
            answer["tags"] or None,
            is_payslip(first),
            title_kind(first)[0],
        )
    )
    found = ai_fields.verified(answer["fields"], text, ai_fields.parties(db))
    found = ai_fields.missing(db, base, found)
    if "party" in found:
        found["party"] = label(db, "party", found["party"])
    closed = emptied(db, doc)
    found = {k: v for k, v in found.items() if k not in closed}
    own = not automatic(db, d)
    db.execute("SAVEPOINT details")
    if sound and (not own or not d["kind"] and "kind" not in closed):
        found["kind"] = label(db, "kind", kind)
    if sound and not own:
        found["title"] = answer["title"]
        type_checked(db, doc)
        # A tag can open the document to an agent. Only the owner gives and takes such a one.
        guarded = agent_tags(db)
        for (tag,) in db.execute(
            "SELECT tag FROM document_tags WHERE doc=? AND confirmed=0 AND origin LIKE 'KI-%'",
            (doc,),
        ).fetchall():
            if norm(tag) not in guarded:
                db.execute("DELETE FROM document_tags WHERE doc=? AND tag=?", (doc, tag))
        for tag in answer["tags"]:
            tag = label(db, "tag", tag)
            if norm(tag) not in guarded:
                db.execute(
                    "INSERT OR IGNORE INTO document_tags VALUES (?,?,?,0)",
                    (doc, tag, service.origin),
                )
    short = db.execute("SELECT source FROM summaries_fts WHERE rowid=?", (doc,)).fetchone()
    if sound and (short[0].startswith("KI-") if short else "summary" not in closed):
        change_summary(db, doc, answer["summary"], service.origin)
    vals = d | found
    db.execute(
        """UPDATE documents SET title=:title,kind=:kind,party=:party,day=:day,
        reference=:reference,refkey=:refkey,amount=:amount,currency=:currency,due=:due
        WHERE id=:id""",
        vals | {"refkey": refkey(vals["reference"])},
    )
    index_metadata(db, doc, vals)
    changes = history.compare(before, history.state(db, doc))
    # An agent can also be allowed to read everything of one type or sender.
    after = agent_rights(db, doc=doc)[0].get(doc, {})
    if any(level > rights.get(doc, {}).get(name, -1) for name, level in after.items()):
        db.execute("ROLLBACK TO details")
        db.execute("RELEASE details")
        return [], AGENT
    db.execute("RELEASE details")
    if not changes:
        return [], "Nichts Neues belegt"
    db.execute("UPDATE documents SET revision=revision+1 WHERE id=?", (doc,))
    twins.settle(db, [doc, *twins.namesakes(db, doc)])
    return changes, ""


# What the owner sees


def live(db, pace):
    """The present scan in numbers."""
    run = load(db)
    total, left = db.execute(
        """SELECT count(*),coalesce(sum(todo!='[]'),0) FROM scan_docs
        WHERE doc NOT IN (SELECT doc FROM trash)"""
    ).fetchone()
    if run["state"] in ("never", "stopped", "done"):
        total, left = total - left, 0
    return run | {"total": total, "left": left, "waiting": pace.error}


def report(db, pace):
    service = Service.load(db)
    background = Background.load(db)
    result = live(db, pace) | {"counts": {k: 0 for k in STEPS}, "failed": [], "failures": 0}
    for doc, title, done in db.execute(
        """SELECT s.doc,d.title,s.done FROM scan_docs s JOIN documents d ON d.id=s.doc
        WHERE s.done!='{}' AND d.id NOT IN (SELECT doc FROM trash) ORDER BY s.doc DESC"""
    ):
        for step, r in json.loads(done).items():
            if r["ok"]:
                result["counts"][step] += 1
            else:
                result["failures"] += 1
                if len(result["failed"]) < SHOWN:
                    result["failed"].append(
                        {"doc": doc, "title": title, "step": step, "reason": r["text"]}
                    )
    return result | {
        "now": current(db, pace),
        "ai": {
            "ready": service.ready,
            "model": service.model,
            "place": service.place,
            "origin": service.origin,
        },
        "service": background.model_dump(exclude={"agreed"})
        | {
            "agreed": not service.online or background.agreed == service.origin,
            "resting": pace.resting("ai") or pace.resting("ocr"),
        },
    }


def finished(db, kinds, service):
    """How many of all documents need nothing more from the service, and how many there are."""
    total, ready = db.execute(
        """SELECT count(*),count(*) FILTER (WHERE j.state IN ('done','error'))
        FROM documents d JOIN jobs j ON j.doc=d.id WHERE d.id NOT IN (SELECT doc FROM trash)"""
    ).fetchone()
    # What is being read right now is not finished either.
    return ready - len(plan(db, Wish(kinds=kinds), service, True)), total


def overview(db, pace):
    """The service on the dashboard: what it is doing, and what it has done lately."""
    r, service, background = report(db, pace), Service.load(db), Background.load(db)
    auto = r["auto"]
    now = int(time.time())
    month, day, last = db.execute(
        """SELECT count(*),count(*) FILTER (WHERE at>?),max(at) FROM scan_served WHERE at>?""",
        (now - DAY, now - 30 * DAY),
    ).fetchone()
    # After too many refusals, the service waits much longer than between two looks.
    again = pace.left("service")
    rest = 0
    if not background.active:
        state = "off"
    elif r["state"] in ("running", "paused") and not auto:
        state = "scan"
    elif len(background.allowed(service)) < len(background.kinds):
        state = "agree" if service.ready else "no_ai"
    elif auto and r["state"] == "running":
        rest = 0 if r["now"] else max(pace.left("ai"), pace.left("ocr"))
        state = "waiting" if r["waiting"] else "resting" if rest else "working"
    elif again > LOOK:
        state, rest = "later", again
    else:
        state = "idle" if pace.idle or auto and r["state"] == "done" else "looking"
    done = documents = 0
    if state not in ("off", "no_ai"):
        done, documents = finished(db, background.kinds, service)
    return {
        "state": state,
        "done": done,
        "documents": documents,
        "share": background.share,
        "kinds": background.kinds,
        "model": service.model if service.ready else "",
        "place": service.place,
        "total": r["total"],
        "left": r["left"],
        "running": auto and r["state"] == "running",
        "now": r["now"] if auto else None,
        "waiting": r["waiting"],
        "failures": r["failures"] if auto else 0,
        "rest": round(rest),
        "month": month,
        "day": day,
        "last": last,
    }


def current(db, pace):
    now = pace.now
    if now:
        doc, step, since = now["doc"], now["step"], time.monotonic() - now["since"]
    else:
        row = db.execute("SELECT doc,queued FROM scan_docs WHERE queued!='' LIMIT 1").fetchone()
        if not row:
            return None
        doc, step, since = row[0], "ocr", time.time() - json.loads(row[1])["at"]
    title = db.execute("SELECT title FROM documents WHERE id=?", (doc,)).fetchone()
    return {
        "doc": doc,
        "title": title[0] if title else "",
        "step": step,
        "seconds": max(0, round(since)),
    }
