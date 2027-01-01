"""Limited accounts see only explicitly shared documents."""

import json
import secrets
from typing import Annotated, Literal

from argon2.exceptions import VerificationError
from cryptography.fernet import InvalidToken
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import access, copies, fullscan, i18n, local_ai, look, mail, refile, scanner, twins
from .contracts import AI_MINUTES, AI_PAGE_LIMITS, ArchiveName, BlankPages, FileSize, LocalAI
from .core import event
from .look import Look
from .search import AgentPolicy, agent_query, agent_record, agent_rights, search


class NewAgent(BaseModel, extra="forbid", str_strip_whitespace=True):
    name: str = Field(pattern=r"^[\p{L}\p{N}][\p{L}\p{N} ._-]{0,63}$")
    access: Literal["individual", "metadata", "text"] = "individual"
    preview: str = Field(default="", max_length=64)


class AgentChange(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=250)
    revision: str = Field(pattern="^[0-9a-f]{64}$")


class AgentSelection(AgentChange):
    policy: AgentPolicy
    preview: str = Field(default="", max_length=64)


class ScannerPath(BaseModel):
    root: str = Field(max_length=80)
    folder: str = Field(max_length=400)
    revision: str = Field(max_length=64)
    apply: bool = False
    check: str = Field(default="", max_length=64)


class ScannerFolder(BaseModel, extra="forbid", str_strip_whitespace=True):
    # Empty stands for the standard folder.
    path: str = Field(default="", max_length=1000)
    apply: bool = False


class AIService(BaseModel, extra="forbid"):
    active: bool = Field(default=False, strict=True)
    online: bool = Field(default=False, strict=True)
    agreed: bool = Field(default=False, strict=True)
    address: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=200)
    # Missing means: keep the stored one.
    key: str | None = Field(default=None, max_length=500)
    ca: str | None = Field(default=None, max_length=60_000)
    any_kind: bool | None = Field(default=None, strict=True)


class Mailbox(BaseModel):
    id: str = Field(default="", max_length=40)
    revision: str = Field(default="", max_length=40)
    host: str = Field(default="", max_length=253)
    user: str = Field(default="", max_length=254)
    password: str = Field(default="", max_length=1024)
    active: bool = False
    days: int = Field(default=7, ge=1, le=365)
    scope: Literal[1, 2, 3] = 1
    subject: str = Field(default="", max_length=200)
    include: str = Field(default="*.pdf", max_length=200)


class ImportRule(BaseModel):
    order: int | None = Field(default=None, ge=0)
    active: bool = False
    days: int = Field(ge=1, le=365)
    scope: Literal[1, 2, 3]
    action: Literal[3, 5]
    keyword: str = Field(default="", max_length=128)
    subject: str = Field(default="", max_length=500)
    include: str = Field(default="*.pdf", max_length=500)
    kind: str = Field(default="", max_length=250)
    tags: list[Annotated[str, Field(min_length=1, max_length=250)]] = Field(
        default_factory=list, max_length=200
    )


class RuleChange(BaseModel):
    id: str = Field(max_length=40)
    revision: str = Field(max_length=40)
    rule: ImportRule


class Account(BaseModel):
    login: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    role: Literal["reader", "editor"]
    active: bool
    password: str = Field(default="", max_length=1024)
    create: bool = False


class Language(BaseModel):
    language: str = Field(max_length=10)


class Password(BaseModel):
    current: str = Field(max_length=1024)
    password: str = Field(min_length=12, max_length=1024)


class Grant(BaseModel):
    login: str
    access: Literal["none", "read", "edit"]


class Change(BaseModel):
    revision: int
    title: str = Field(min_length=1, max_length=400)
    tags: list[str] = Field(max_length=200)


def register(app, store, templates, account, ph, sessions, digest, reserve, inbox, assistant):
    def expire(login):
        for sid, session in list(sessions.items()):
            if session[2] == login:
                sessions.pop(sid, None)

    @app.get("/portal")
    def portal(request: Request):
        login = request.state.session[2]
        with store.connect() as db:
            users = (
                [
                    dict(r)
                    for r in db.execute("select login,role,active from accounts order by login")
                ]
                if login == account
                else []
            )
            clients = (
                [r[0] for r in db.execute("select name from clients")] if login == account else []
            )
            name = ArchiveName.load(db)
            blank_pages = BlankPages.load(db)
            file_size = FileSize.load(db)
        return templates.TemplateResponse(
            request,
            "portal.html",
            {
                "admin": login == account,
                "login": login,
                "csrf": request.state.csrf,
                "users": users,
                "clients": clients,
                "archive_name": name,
                "blank_pages": blank_pages,
                "file_size": file_size,
            },
        )

    def agent_state(db, name, revision=None):
        key, policy = agent_record(db, name)
        stamp = digest(key + policy.model_dump_json())
        if revision is not None and revision != stamp:
            raise HTTPException(409, "Der Zugang wurde geändert. Lade die Seite neu.")
        return key, policy, stamp

    def matches(db, name, policy):
        return sorted(tuple(r) for r in db.execute(*agent_query(name, policy)))

    def all_documents(db):
        rows = matches(db, "", AgentPolicy(scope="all"))
        return {
            "total": len(rows),
            "metadata": digest("metadata" + json.dumps(rows)),
            "text": digest("text" + json.dumps(rows)),
        }

    @app.get("/portal/agents")
    def agents():
        with store.connect() as db:
            items = []
            for (name,) in db.execute("SELECT name FROM clients ORDER BY name COLLATE NOCASE"):
                _, policy, stamp = agent_state(db, name)
                rows = matches(db, name, policy)
                items.append(
                    {
                        "name": name,
                        "policy": policy,
                        "revision": stamp,
                        "total": len(rows),
                        "text": sum(r[1] for r in rows),
                        "individual": db.execute(
                            "SELECT count(*) FROM grants WHERE client=?", (name,)
                        ).fetchone()[0],
                    }
                )
            kinds = [
                r[0]
                for r in db.execute(
                    """SELECT name FROM labels WHERE category='kind' AND name!=''
                   UNION SELECT kind FROM documents WHERE kind!='' AND id NOT IN (SELECT doc FROM trash)
                   ORDER BY 1 COLLATE NOCASE"""
                )
            ]
            available = all_documents(db)
        return {"items": items, "kinds": kinds, "available": available}

    @app.post("/portal/agents")
    def create_agent(item: NewAgent):
        token = secrets.token_urlsafe(36)
        with store.connect(True) as db:
            if any(
                r[0].casefold() == item.name.casefold()
                for r in db.execute("SELECT name FROM clients")
            ):
                raise ValueError("Dieser Agentenname ist bereits vergeben.")
            key = digest(token)
            db.execute("INSERT INTO clients VALUES(?,?)", (item.name, key))
            event(db, None, "Agent angelegt", item.name, "Nutzer")
            if item.access != "individual":
                if item.preview != all_documents(db)[item.access]:
                    raise HTTPException(409, "Die Auswahl hat sich geändert. Lade die Seite neu.")
                policy = AgentPolicy(scope="all", level=item.access)
                db.execute(
                    "INSERT INTO settings(key,value) VALUES(?,?)",
                    ("agent_policy/" + key, policy.model_dump_json()),
                )
                event(
                    db,
                    None,
                    "Agentenrechte geändert",
                    item.name + " · all · " + item.access,
                    "Nutzer",
                )
        return {"token": token}

    @app.post("/portal/agents/preview")
    @app.put("/portal/agents/access")
    def agent_access(request: Request, item: AgentSelection):
        apply = request.method == "PUT"
        with store.connect(apply) as db:
            key, _, stamp = agent_state(db, item.name, item.revision)
            rows = matches(db, item.name, item.policy)
            raw = item.policy.model_dump_json()
            check = digest(stamp + raw + json.dumps(rows))
            if apply:
                if item.preview != check:
                    raise HTTPException(
                        409, "Die Auswahl hat sich geändert. Prüfe die Vorschau erneut."
                    )
                db.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                    ("agent_policy/" + key, raw),
                )
                event(
                    db,
                    None,
                    "Agentenrechte geändert",
                    item.name
                    + " · "
                    + (
                        "pausiert"
                        if item.policy.paused
                        else item.policy.scope + " · " + item.policy.level
                    ),
                    "Nutzer",
                )
        return {"total": len(rows), "text": sum(r[1] for r in rows), "preview": check}

    @app.post("/portal/agents/key/{action}")
    def agent_key(action: Literal["rotate", "revoke"], item: AgentChange):
        with store.connect(True) as db:
            key, _, _ = agent_state(db, item.name, item.revision)
            if action == "revoke":
                db.execute("DELETE FROM settings WHERE key=?", ("agent_policy/" + key,))
                db.execute("DELETE FROM clients WHERE name=?", (item.name,))
                event(db, None, "Agent entfernt", item.name, "Nutzer")
                return {"ok": True}
            token = secrets.token_urlsafe(36)
            new = digest(token)
            db.execute("UPDATE clients SET digest=? WHERE name=?", (new, item.name))
            db.execute(
                "UPDATE settings SET key=? WHERE key=?",
                ("agent_policy/" + new, "agent_policy/" + key),
            )
            event(db, None, "Agentenschlüssel erneuert", item.name, "Nutzer")
            return {"token": token}

    @app.get("/portal/local-ai")
    def ai_timeout():
        with store.connect() as db:
            return {"settings": LocalAI.load(db), "presets": AI_MINUTES, "pages": AI_PAGE_LIMITS}

    @app.put("/portal/local-ai")
    def save_local_ai(item: LocalAI):
        with store.connect(True) as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES('local_ai_timeout',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (item.model_dump_json(),),
            )
        return item

    def ai_service(item, db):
        """The stored key is never shown. It must not follow to another address either."""
        old = local_ai.Service.load(db)
        try:
            service = local_ai.Service(**item.model_dump(exclude_none=True, exclude={"any_kind"}))
        except ValidationError as exc:
            reason = exc.errors()[0].get("ctx", {}).get("error")
            raise HTTPException(400, str(reason or "Die Eingabe ist ungültig.")) from None
        if item.key is None and service.address == old.address:
            service.key = old.key
        if item.ca is None:
            service.ca = old.ca
        return service

    @app.get("/portal/ai-service")
    def show_ai_service():
        with store.connect() as db:
            service = local_ai.Service.load(db)
            any_kind = refile.tolerant(db)
        return {
            "any_kind": any_kind,
            "settings": service.model_dump(exclude={"key"}),
            "key": bool(service.key),
            "certificate": service.certificate(),
            **assistant.report(),
        }

    @app.put("/portal/ai-service")
    def save_ai_service(item: AIService):
        with store.connect(True) as db:
            service = ai_service(item, db)
            if service.active and not (service.address and service.model):
                raise HTTPException(400, "Trage zuerst Adresse und Modell ein.")
            if service.active and service.online and not service.agreed:
                raise HTTPException(
                    400,
                    f"Bestätige zuerst, dass Papermind Dokumenttexte an {service.place} schickt.",
                )
            if service != local_ai.Service.load(db):
                service.save(db)
                event(
                    db,
                    None,
                    "KI geändert",
                    ("eingeschaltet" if service.active else "ausgeschaltet")
                    + (f" · online bei {service.place}" if service.online else ""),
                    "Nutzer",
                )
            if item.any_kind is not None and item.any_kind != refile.tolerant(db):
                refile.tolerate(db, item.any_kind)
                event(
                    db,
                    None,
                    "Ablage mit ungeprüftem Typ",
                    "eingeschaltet" if item.any_kind else "ausgeschaltet",
                    "Nutzer",
                )
        assistant.changed()
        return show_ai_service()

    @app.post("/portal/ai-service/test")
    def test_ai_service(item: AIService):
        with store.connect() as db:
            service = ai_service(item, db)
        try:
            return {"address": service.address, "models": local_ai.models(service)}
        except (local_ai.Unavailable, local_ai.BadAnswer) as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/portal/name")
    async def save_name(request: Request):
        try:
            name = ArchiveName.model_validate_json(await request.body()).name
        except ValidationError as exc:
            reason = exc.errors()[0].get("ctx", {}).get("error")
            raise HTTPException(400, str(reason or "Der Name ist ungültig.")) from None

        def save():
            with store.connect(True) as db:
                if name == ArchiveName.load(db):
                    return
                if name:
                    db.execute(
                        "INSERT OR REPLACE INTO settings(key,value) VALUES('archive_name',?)",
                        (name,),
                    )
                else:
                    db.execute("DELETE FROM settings WHERE key='archive_name'")
                event(db, None, "Name geändert", name or "Papermind", "Nutzer")

        await run_in_threadpool(save)
        return {"name": name}

    @app.put("/portal/language")
    def save_language(item: Language):
        with store.connect(True) as db:
            if item.language != i18n.load(db):
                i18n.save(db, item.language)
                event(db, None, "Sprache geändert", i18n.LANGUAGES[item.language], "Nutzer")
        return item

    @app.put("/portal/look")
    def save_look(item: Look):
        with store.connect(True) as db:
            if item != Look.load(db):
                copies.put(db, look.KEY, item.model_dump_json())
                event(db, None, "Aussehen geändert", item.theme, "Nutzer")
        return item

    @app.put("/portal/blank-pages")
    def save_blank_pages(item: BlankPages):
        with store.connect(True) as db:
            if item != BlankPages.load(db):
                db.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES('blank_pages',?)",
                    (item.model_dump_json(),),
                )
                state = [
                    name + (" ein" if on else " aus")
                    for name, on in (("Scannereingang", item.scanner), ("Import", item.upload))
                ]
                event(db, None, "Leerseiten-Erkennung geändert", ", ".join(state), "Nutzer")
        return item

    @app.put("/portal/file-size")
    def save_file_size(item: FileSize):
        with store.connect(True) as db:
            if item != FileSize.load(db):
                db.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES('file_size',?)",
                    (item.model_dump_json(),),
                )
                event(db, None, "Größenlimit geändert", f"{item.megabytes} MB", "Nutzer")
        inbox.limit_changed()
        return item

    @app.get("/portal/access")
    def show_access(request: Request):
        # An own proxy in front of Papermind keeps its own list.
        return app.state.gate.report(request) | {"proxy": app.state.proxied}

    @app.put("/portal/access")
    def save_access(item: access.Access, request: Request):
        if not access.available():
            raise ValueError("Der Zugriff im Netzwerk lässt sich hier nicht einstellen.")
        rules, gate = item.checked(), app.state.gate
        if "network_origin" in request.scope and not rules.admits(request.client.host, gate.nearby):
            raise ValueError(
                "Damit würdest du dieses Gerät aussperren. Nimm es in die Liste auf oder ändere den Zugriff über den SSH-Tunnel."
            )
        if rules != gate.rules:
            access.save(store.home, rules)
            names = {"tunnel": "Nur SSH-Tunnel", "network": "Alle Geräte im eigenen Netzwerk"}
            text = names.get(rules.mode) or ", ".join(d.address for d in rules.devices)
            with store.connect(True) as db:
                event(db, None, "Zugriff im Netzwerk geändert", text, "Nutzer")
        return show_access(request)

    @app.get("/portal/access/certificate")
    def access_certificate():
        path = app.state.gate.certificates.authority
        if not path.is_file():
            raise LookupError
        return FileResponse(
            path,
            media_type="application/x-x509-ca-cert",
            filename="papermind.crt",
            # Shown inline, a phone offers to install it.
            content_disposition_type="inline",
        )

    @app.get("/portal/scan-service")
    def show_scan_service():
        with store.connect() as db:
            return fullscan.report(db, store.pace)

    @app.put("/portal/scan-service")
    def save_scan_service(item: fullscan.Background):
        with store.connect(True) as db:
            fullscan.configure(db, item, item.agreed)
        # Begin at once and with the new share.
        store.pace.rests.clear()
        store.pace.idle = False
        assistant.changed()
        return show_scan_service()

    @app.get("/portal/copies")
    def list_copies():
        with store.connect() as db:
            return {"items": copies.listed(db)}

    @app.post("/portal/copies")
    def add_copy(item: copies.Name):
        with store.connect(True) as db:
            copies.add(db, item.name)
        return list_copies()

    @app.delete("/portal/copies/{copy}")
    def remove_copy(copy: int):
        with store.connect(True) as db:
            copies.remove(db, copy)
        return list_copies()

    @app.get("/portal/copies/{copy}/file")
    def download_copy(copy: int):
        with store.connect() as db:
            name, body = copies.body(db, copy)
        return Response(
            body,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{copies.file_name(name)}.json"'
            },
        )

    @app.post("/portal/copies/{copy}/restore")
    def restore_copy(copy: int):
        with store.connect(True) as db:
            name, body = copies.body(db, copy)
            result = copies.restore(db, copies.parse(body), name)
        assistant.changed()
        return result

    @app.post("/portal/copies/file")
    async def restore_file(request: Request):
        text = await request.body()

        def restore():
            with store.connect(True) as db:
                return copies.restore(db, copies.parse(text), "Aus einer Datei")

        result = await run_in_threadpool(restore)
        assistant.changed()
        return result

    @app.get("/portal/scanner")
    def scanner_status():
        state = scanner.scanner_control(store.db.parent)
        return state if "status" in state else state | {"inbox": inbox.report()}

    @app.put("/portal/scanner/folder")
    def scanner_folder(item: ScannerFolder):
        return inbox.choose(item.path, item.apply)

    @app.put("/portal/scanner")
    def scanner_request(item: ScannerPath):
        state = scanner.scanner_control(store.db.parent, request=item)
        if item.apply:
            with store.connect(True) as db:
                event(db, None, "Wechsel des Scannereingangs angefordert")
        return state

    @app.get("/portal/mail")
    def mailboxes():
        try:
            data = mail.accounts()
        except Exception:  # noqa: BLE001 - never return mail data
            raise HTTPException(
                503, "Postfachspeicher nicht eingerichtet oder nicht verfügbar."
            ) from None
        with store.connect() as db:
            results = []
            for uid, cfg in data.items():
                status = db.execute(
                    "select value from settings where key=?", ("mail_status/" + uid,)
                ).fetchone()
                results.append(
                    {
                        "id": uid,
                        "revision": cfg["revision"],
                        "host": cfg["host"],
                        "user": cfg["user"],
                        "active": cfg["mode"] == "active",
                        "rules": [
                            mail.visible_rule(r)
                            for r in sorted(cfg["rules"], key=lambda r: r["order"])
                        ],
                        "status": status[0] if status else "Noch kein Abruf",
                    }
                )
            return results

    @app.put("/portal/mail/rules")
    async def update_rule(request: Request):
        if int(request.headers["content-length"]) > 65536:
            raise HTTPException(413)
        try:
            item = RuleChange.model_validate_json(await request.body())
        except ValueError:
            raise HTTPException(400, "Zeitraum, Auswahl und Länge der Eingaben prüfen.") from None
        try:
            await run_in_threadpool(mail.save_rule, item.model_dump())
        except (OSError, KeyError, InvalidToken):
            raise HTTPException(503, "Postfachspeicher nicht verfügbar.") from None
        with store.connect(True) as db:
            event(
                db,
                None,
                "E-Mail-Regel angelegt" if item.rule.order is None else "E-Mail-Regel geändert",
            )
        return {"ok": True}

    @app.post("/portal/mail/{action}")
    async def mailbox(request: Request, action: Literal["test", "save", "delete"]):
        if int(request.headers["content-length"]) > 16384:
            raise HTTPException(413)
        try:
            item = Mailbox.model_validate_json(await request.body())
        except ValueError:
            raise HTTPException(400, "Bitte alle Postfachfelder prüfen.") from None
        try:
            await run_in_threadpool(mail.configure, action, item.model_dump())
        except (OSError, KeyError, InvalidToken):
            raise HTTPException(503, "Postfachspeicher nicht verfügbar.") from None
        if action != "test":
            with store.connect(True) as db:
                event(
                    db,
                    None,
                    "E-Mail-Konto entfernt" if action == "delete" else "E-Mail-Konto gespeichert",
                )
        return {"ok": True}

    @app.put("/portal/account")
    def manage(item: Account):
        if item.login.casefold() == account.casefold() or (
            item.password and len(item.password) < 12
        ):
            raise ValueError("Reservierter Name oder Passwort zu kurz.")
        new = ph.hash(item.password) if item.password else ""
        with store.connect(True) as db:
            old = db.execute("select digest from accounts where login=?", (item.login,)).fetchone()
            if old and item.active and not old[0] and not item.password:
                raise ValueError("Vor der ersten Aktivierung ein neues Passwort vergeben.")
            if bool(old) == item.create or (not old and not item.password):
                raise ValueError("Konto prüfen. Neue Konten benötigen ein Passwort.")
            db.execute(
                """insert into accounts(login,digest,role,active) values(?,?,?,?)
            on conflict(login) do update set digest=excluded.digest,role=excluded.role,
            active=excluded.active,generation=generation+1""",
                (
                    item.login,
                    new or old[0],
                    item.role,
                    item.active,
                ),
            )
            event(
                db,
                None,
                "Konto geändert",
                item.login + " · " + item.role + (" aktiv" if item.active else " gesperrt"),
                "Nutzer",
            )
        expire(item.login)
        return {"ok": True}

    @app.put("/portal/password")
    def change(request: Request, item: Password):
        login = request.state.session[2]
        admin = login == account

        def stored(db):
            return (
                db.execute("select value from settings where key='password'")
                if admin
                else db.execute("select digest from accounts where login=?", (login,))
            ).fetchone()[0]

        # The slow checks run before the write lock, otherwise one account could block the archive.
        release = reserve({("Passwort", login): 8})
        with store.connect() as db:
            old = stored(db)
        try:
            ph.verify(old, item.current)
        except VerificationError:
            raise HTTPException(403, "Passwort falsch.") from None
        new = ph.hash(item.password)
        with store.connect(True) as db:
            if stored(db) != old:
                raise HTTPException(409, "Das Passwort wurde inzwischen geändert.")
            if admin:
                db.execute("update settings set value=? where key='password'", (new,))
            else:
                db.execute(
                    "update accounts set digest=?,generation=generation+1 where login=?",
                    (new, login),
                )
            event(db, None, "Passwort geändert", login, "Nutzer")
        release()
        expire(login)
        return {"ok": True}

    @app.put("/portal/grant/{doc}")
    def grant(doc: int, item: Grant):
        with store.connect(True) as db:
            user = db.execute("select role from accounts where login=?", (item.login,)).fetchone()
            if (
                not user
                or not db.execute(
                    "select 1 from documents where id=? and id not in (select doc from trash)",
                    (doc,),
                ).fetchone()
            ):
                raise LookupError
            if item.access == "edit" and user[0] != "editor":
                raise ValueError("Bearbeiterrolle erforderlich.")
            db.execute("delete from permissions where doc=? and login=?", (doc, item.login))
            if item.access != "none":
                db.execute(
                    "insert into permissions values(?,?,?)",
                    (item.login, doc, item.access == "edit"),
                )
            event(db, doc, "Dokumentrecht geändert", item.login + " · " + item.access, "Nutzer")
        return {"ok": True}

    @app.get("/portal/search")
    def shared(
        request: Request,
        q: str = "",
        offset: int = 0,
        mode: Literal["all", "trash", "mcp", "shared"] = "all",
    ):
        login = request.state.session[2]
        admin = login == account
        if mode != "all" and not admin:
            raise HTTPException(403)
        with store.connect() as db:
            rights, managed = agent_rights(db) if admin else ({}, [])
            result = search(
                db,
                q[:300],
                login=None if admin else login,
                management=mode,
                managed_docs=rights,
                limit=20,
                offset=max(0, offset),
            )
            for d in result["items"]:
                doc = d["id"]
                if admin:
                    d["revision"] = db.execute(
                        "select revision from documents where id=?", (doc,)
                    ).fetchone()[0]
                    d["rights"] = {
                        r[0]: ("edit" if r[1] else "read")
                        for r in db.execute(
                            "select login,editable from permissions where doc=?", (doc,)
                        )
                    }
                    d["mcp"] = {
                        name: ("text" if full else "metadata")
                        for name, full in rights.get(doc, {}).items()
                    }
                    d["managed_agents"] = managed
                else:
                    d["editable"] = bool(
                        db.execute(
                            """select 1 from accounts join permissions using(login)
                        where doc=? and login=? and role='editor' and editable=1""",
                            (doc, login),
                        ).fetchone()
                    )
                    d["revision"] = db.execute(
                        "select revision from documents where id=?", (doc,)
                    ).fetchone()[0]
            return result

    @app.patch("/portal/edit/{doc}")
    def edit(request: Request, doc: int, item: Change):
        store.edit_gallery(
            doc, item.revision, item.title, item.tags, editor=request.state.session[2:]
        )
        return {"ok": True}

    @app.put("/portal/trash/{doc}")
    def trash(doc: int, restore: bool, revision: int):
        with store.connect(True) as db:
            row = db.execute(
                """select revision,j.state from documents d join jobs j on d.id=j.doc where d.id=?""",
                (doc,),
            ).fetchone()
            if not row or row[0] != revision or row[1] in ("working", "queued"):
                raise ValueError("Dokument geändert oder in Bearbeitung.")
            if restore:
                if not db.execute("delete from trash where doc=?", (doc,)).rowcount:
                    raise LookupError
            else:
                if not db.execute("insert or ignore into trash(doc) values(?)", (doc,)).rowcount:
                    raise LookupError
                db.execute("delete from permissions where doc=?", (doc,))
                db.execute("delete from grants where doc=?", (doc,))
            db.execute("update documents set revision=revision+1 where id=?", (doc,))
            twins.settle(db, [doc, *twins.partners(db, doc, trash=True), *twins.namesakes(db, doc)])
            event(
                db,
                doc,
                "Wiederhergestellt" if restore else "Papierkorb · Freigaben entzogen",
                "",
                "Nutzer",
            )
        return {"ok": True}
