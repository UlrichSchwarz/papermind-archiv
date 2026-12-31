"""Copies of all settings and views, to go back to them or to take them to another Papermind.

A copy never contains passwords, keys, accounts, agents, mailboxes or folders of the server.
"""

import json
import re
import time
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from . import checks, filters, fullscan, i18n, layout, local_ai, refile, summaries
from .checks import Run
from .contracts import ArchiveName, BlankPages, FileSize, LocalAI
from .core import event, label, norm
from .look import KEY as LOOK
from .look import Look

TABLE = """CREATE TABLE IF NOT EXISTS settings_copies (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
at INTEGER NOT NULL, automatic INTEGER NOT NULL, body TEXT NOT NULL)"""
MOST = 20
# Written before each restore, so that it can be taken back.
AUTOMATIC = 3
BEFORE = "Vor dem Wiederherstellen"
Text = Annotated[str, Field(min_length=1, max_length=250)]


class SavedFilter(filters.Preset):
    id: str = Field(pattern=r"^[a-z0-9]{1,40}$")


class SavedRule(BaseModel, extra="forbid"):
    phrase: str = Field(min_length=3, max_length=300)
    field: Literal["kind", "party", "tags"]
    value: Text
    auto: bool = False


class SavedAI(BaseModel, extra="forbid"):
    active: bool = False
    online: bool = False
    address: str = Field(default="", max_length=300)
    model: str = Field(default="", max_length=200)
    ca: str = Field(default="", max_length=60_000)


class Copy(BaseModel, extra="forbid"):
    papermind: Literal[1]
    dashboard: layout.Layout
    filters: list[SavedFilter] = Field(max_length=200)
    favorites: list[Text] = Field(max_length=500)
    rules: list[SavedRule] = Field(max_length=2000)
    aliases: dict[Text, Text] = Field(max_length=5000)
    name: ArchiveName
    blank_pages: BlankPages
    # Missing in copies from before 0.35.
    file_size: FileSize | None = None
    # Missing in copies from before 0.36.
    language: str | None = Field(default=None, max_length=10)
    look: Look | None = None
    # Missing in copies from before 0.42. Empty: the instructions of Papermind.
    summary: str | None = Field(default=None, max_length=summaries.MAX_TEMPLATE)
    ai: SavedAI
    ai_time: LocalAI
    any_kind: bool
    checks: Run | None = None
    # Missing in copies from before 0.44.
    scan_service: fullscan.Background | None = None


class Name(BaseModel, extra="forbid", str_strip_whitespace=True):
    name: str = Field(min_length=1, max_length=60)


def collect(db):
    service = local_ai.Service.load(db)
    run = checks.load(db)
    return Copy(
        papermind=1,
        dashboard=layout.load(db),
        filters=filters.saved(db),
        favorites=[
            r[0]
            for r in db.execute(
                "SELECT name FROM labels WHERE category='tag' AND favorite=1 ORDER BY key"
            )
        ],
        rules=[
            dict(r)
            for r in db.execute(
                "SELECT phrase,field,value,auto FROM rules WHERE active=1 ORDER BY id"
            )
        ],
        aliases=dict(
            db.execute(
                """SELECT a.alias,l.name FROM aliases a JOIN labels l
                ON a.category=l.category AND a.key=l.key WHERE a.category='party' ORDER BY a.alias"""
            ).fetchall()
        ),
        name=ArchiveName(name=ArchiveName.load(db)),
        blank_pages=BlankPages.load(db),
        file_size=FileSize.load(db),
        language=i18n.load(db),
        look=Look.load(db),
        summary=summaries.own_template(db),
        ai=service.model_dump(include=set(SavedAI.model_fields)),
        ai_time=LocalAI.load(db),
        any_kind=refile.tolerant(db),
        checks=Run(kinds=run["kinds"], scope=run["scope"]) if run["kinds"] else None,
        # The agreement to an online AI is given anew.
        scan_service=fullscan.Background.load(db).model_copy(update={"agreed": ""}),
    )


def listed(db):
    return [
        dict(r)
        for r in db.execute(
            "SELECT id,name,at,automatic FROM settings_copies ORDER BY at DESC,id DESC"
        )
    ]


def add(db, name, automatic=False):
    if not automatic:
        count = db.execute("SELECT count(*) FROM settings_copies WHERE automatic=0").fetchone()[0]
        if count >= MOST:
            raise ValueError(f"Mehr als {MOST} Stände sind nicht möglich. Lösche zuerst einen.")
    db.execute(
        "INSERT INTO settings_copies(name,at,automatic,body) VALUES (?,?,?,?)",
        (name, int(time.time()), int(automatic), collect(db).model_dump_json()),
    )
    if automatic:
        db.execute(
            """DELETE FROM settings_copies WHERE automatic=1 AND id NOT IN
            (SELECT id FROM settings_copies WHERE automatic=1 ORDER BY id DESC LIMIT ?)""",
            (AUTOMATIC,),
        )
    else:
        event(db, None, "Einstellungen gesichert", name, "Nutzer")


def body(db, copy):
    row = db.execute("SELECT name,body FROM settings_copies WHERE id=?", (copy,)).fetchone()
    if not row:
        raise ValueError("Diesen Stand gibt es nicht mehr. Lade die Seite neu.")
    return row


def parse(text):
    try:
        return Copy.model_validate_json(text)
    except ValueError:
        raise ValueError(
            "Das ist keine gesicherte Einstellung von Papermind, oder die Datei ist beschädigt."
        ) from None


def remove(db, copy):
    name = body(db, copy)[0]
    db.execute("DELETE FROM settings_copies WHERE id=?", (copy,))
    event(db, None, "Gesicherte Einstellungen gelöscht", name, "Nutzer")


def file_name(name):
    return "papermind-" + (re.sub(r"[^a-z0-9]+", "-", norm(name)).strip("-") or "einstellungen")


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (key, value))


def restore_ai(db, saved):
    """A key belongs to one address. Texts must not go to another one without a new consent."""
    now = local_ai.Service.load(db)
    wanted = saved.model_dump()
    same = (now.address, now.online) == (saved.address, saved.online)
    if same:
        wanted |= {"key": now.key, "agreed": now.agreed}
    service = local_ai.Service(**wanted)
    if service.active and (not same or service.online and not service.agreed):
        service = service.model_copy(update={"active": False})
    if service != now:
        service.save(db)
    if saved.active and not service.active:
        return ["Die KI ist ausgeschaltet. Prüfe Adresse und Schlüssel und schalte sie wieder ein."]
    return []


def restore(db, copy, name):
    """Replaces the present settings. They are kept as a copy of their own."""
    add(db, BEFORE, automatic=True)
    notes = []
    layout.save(db, copy.dashboard)
    put(db, filters.KEY, json.dumps([f.model_dump() for f in copy.filters]))
    if copy.name.name:
        put(db, "archive_name", copy.name.name)
    else:
        db.execute("DELETE FROM settings WHERE key='archive_name'")
    put(db, "blank_pages", copy.blank_pages.model_dump_json())
    if copy.file_size:
        put(db, "file_size", copy.file_size.model_dump_json())
    if copy.language in i18n.LANGUAGES:
        i18n.save(db, copy.language)
    if copy.look:
        put(db, LOOK, copy.look.model_dump_json())
    if copy.summary is not None:
        summaries.save_template(db, copy.summary)
    put(db, "local_ai_timeout", copy.ai_time.model_dump_json())
    notes += restore_ai(db, copy.ai)
    if copy.any_kind != refile.tolerant(db):
        refile.tolerate(db, copy.any_kind)
    run = checks.load(db)
    if copy.checks and run["state"] != "running":
        checks.store_run(db, run | copy.checks.model_dump())
    if copy.scan_service:
        agreed = fullscan.Background.load(db).agreed
        put(
            db,
            fullscan.SERVICE,
            copy.scan_service.model_copy(update={"agreed": agreed}).model_dump_json(),
        )
    db.execute("UPDATE labels SET favorite=0 WHERE category='tag'")
    for tag in copy.favorites:
        label(db, "tag", tag)
        db.execute("UPDATE labels SET favorite=1 WHERE category='tag' AND key=?", (norm(tag),))
    wanted = {(r.phrase, r.field, r.value, int(r.auto)) for r in copy.rules}
    for row in db.execute("SELECT id,phrase,field,value,auto FROM rules WHERE active=1").fetchall():
        if tuple(row)[1:] in wanted:
            wanted.discard(tuple(row)[1:])
        else:
            db.execute("UPDATE rules SET active=0 WHERE id=?", (row[0],))
    db.executemany(
        "INSERT INTO rules(phrase,field,value,auto,active) VALUES (?,?,?,?,1)", sorted(wanted)
    )
    db.execute("DELETE FROM aliases WHERE category='party'")
    skipped = 0
    for alias, party in copy.aliases.items():
        key = norm(alias)
        if (
            not key
            or key == norm(party)
            or db.execute(
                "SELECT 1 FROM labels WHERE category='party' AND key=?", (key,)
            ).fetchone()
        ):
            # In the meantime, a sender of its own has this name.
            skipped += 1
            continue
        target = label(db, "party", party)
        db.execute("INSERT OR REPLACE INTO aliases VALUES ('party',?,?)", (key, norm(target)))
    if skipped:
        notes.append(f"{skipped} andere Schreibweisen von Absendern ließen sich nicht übernehmen.")
    event(db, None, "Einstellungen wiederhergestellt", name, "Nutzer")
    return {"notes": notes}
