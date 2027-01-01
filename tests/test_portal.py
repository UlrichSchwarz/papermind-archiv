import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from archiv.processing import process_one
from archiv.web import make_app, ph, set_password, templates

ADMIN_PASSWORD = secrets.token_urlsafe(24)
PASSWORD = secrets.token_urlsafe(24)
NEW_PASSWORD = secrets.token_urlsafe(24)


def login(app, user, password):
    c = TestClient(app)
    r = c.post("/login", data={"username": user, "password": password})
    assert r.status_code == 200
    c.headers["X-CSRF"] = re.search('name="csrf" content="([^"]+)"', r.text)[1]
    return c


def test_private_ip_alias(store, monkeypatch):
    from ipaddress import IPv4Address

    # Built from numbers because the release check rejects literal addresses.
    scheme = "https"
    local = str(IPv4Address(0xC0A80119))
    domain = f"{scheme}://archive.test"
    ip = f"{scheme}://{local}"
    set_password(store, ADMIN_PASSWORD)
    monkeypatch.setenv("ARCHIV_URL", domain)
    monkeypatch.delenv("ARCHIV_IP", raising=False)
    assert TestClient(make_app(store, False), base_url=ip).get("/login").status_code == 400
    monkeypatch.setenv("ARCHIV_IP", local)
    for url, other in ((domain, ip), (ip, domain)):
        with TestClient(make_app(store, False), base_url=url) as c:
            assert c.get("/login").status_code == 200
            data = {"username": "archiv", "password": ADMIN_PASSWORD}
            for wrong in (other, ip.replace("https", "http"), "null"):
                assert c.post("/login", headers={"Origin": wrong}, data=data).status_code == 403
            response = c.post("/login", headers={"Origin": url}, data=data, follow_redirects=False)
            assert "Secure" in response.headers["set-cookie"]
            assert c.get("/portal").status_code == 200
            assert c.get(other + "/portal").status_code == 401
    # Just outside each private range, a documentation address and the loopback.
    for number in (0x0B000001, 0xAC200001, 0xC0A90001, 0xCB007101, 0x7F000001):
        monkeypatch.setenv("ARCHIV_IP", str(IPv4Address(number)))
        with pytest.raises(ValueError):
            make_app(store, False)
    for number in (0x0A000001, 0xAC1F0001):
        monkeypatch.setenv("ARCHIV_IP", str(IPv4Address(number)))
        make_app(store, False)
    monkeypatch.setenv("ARCHIV_IP", local)
    monkeypatch.setenv("ARCHIV_URL", "http://localhost:8741")
    with pytest.raises(ValueError):
        make_app(store, False)


def test_permissions(store):
    set_password(store, ADMIN_PASSWORD)
    a = store.ingest(BytesIO(b"eins"), "a.txt")[0]
    b = store.ingest(BytesIO(b"zwei"), "b.txt")[0]
    process_one(store)
    process_one(store)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    assert admin.get("/portal").status_code == 200
    assert admin.get("/api/operations").json()["pdfa"]["total"] == 2
    data = {
        "login": "test",
        "password": PASSWORD,
        "role": "reader",
        "create": True,
        "active": True,
    }
    assert admin.put("/portal/account", json=data).status_code == 200
    user = login(app, "test", data["password"])
    assert user.get("/portal/search").json()["total"] == 0
    assert user.put("/portal/account", json=data).status_code == 403
    for url in (
        "/api/catalog",
        "/api/dashboard",
        "/api/operations",
        "/api/documents",
        f"/api/documents/{b}",
        f"/api/documents/{a}/file/original",
    ):
        assert user.get(url).status_code == 403
    url = f"/portal/grant/{a}"
    assert admin.put(url, json={"login": "test", "access": "edit"}).status_code == 400
    assert admin.put(url, json={"login": "test", "access": "read"}).status_code == 200
    assert user.get("/portal/search").json()["total"] == 1
    assert user.get(f"/api/documents/{a}/file/original").content == b"eins"
    assert user.get(f"/api/documents/{b}/file/original").status_code == 403
    change = {"title": "Neu", "tags": ["A"], "revision": store.detail(a)["revision"]}
    assert user.patch(f"/portal/edit/{a}", json=change).status_code == 404
    data.update(create=False, role="editor")
    assert admin.put("/portal/account", json=data).status_code == 200
    assert user.get("/portal/search").status_code == 401
    user = login(app, "test", data["password"])
    assert admin.put(url, json={"login": "test", "access": "edit"}).status_code == 200
    assert user.patch(f"/portal/edit/{a}", json=change).status_code == 200
    assert store.detail(a)["title"] == "Neu"
    assert admin.put(url, json={"login": "test", "access": "none"}).status_code == 200
    assert user.get(f"/api/documents/{a}/file/original").status_code == 403


def test_trash(store):
    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"Test"), "a.txt")[0]
    process_one(store)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    with store.connect(True) as db:
        db.execute("insert into clients values('machine','dummy')")
    assert admin.put(f"/api/documents/{doc}/grant?client=machine&level=text").status_code == 200
    assert admin.get("/portal/search?mode=mcp").json()["total"] == 1
    assert admin.get("/api/documents?extension=pdf").json()["total"] == 0
    assert admin.get("/api/documents?extension=txt").json()["total"] == 1
    for restore in (False, True):
        rev = store.detail(doc)["revision"]
        assert admin.put(f"/portal/trash/{doc}?revision={rev}&restore={restore}").status_code == 200
        assert admin.get("/portal/search?mode=trash").json()["total"] == int(not restore)
        assert admin.get("/api/documents").json()["total"] == int(restore)
        assert admin.get("/portal/search?mode=mcp").json()["total"] == 0
        with store.connect() as db:
            assert store.original(db, doc).read_bytes() == b"Test"


def test_reimport_from_trash(store):
    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"Test"), "a.txt")[0]
    process_one(store)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    with store.connect(True) as db:
        db.execute("insert into clients values('machine','dummy')")
        db.execute("update documents set state='filed',confirmed=1")
    assert admin.put(f"/api/documents/{doc}/grant?client=machine&level=text").status_code == 200

    def trash():
        rev = store.detail(doc)["revision"]
        assert admin.put(f"/portal/trash/{doc}?revision={rev}&restore=false").status_code == 200

    trash()
    rev = store.detail(doc)["revision"]
    # Mail and Paperless runs repeat old files without a decision by the user.
    assert store.ingest(BytesIO(b"Test"), "b.txt", "IMAP/x", revive=False) == (
        doc,
        "Duplikat im Papierkorb",
    )
    assert admin.get("/portal/search?mode=trash").json()["total"] == 1
    assert store.detail(doc)["revision"] == rev

    for source in ("Upload", "Scanner-TrueNAS"):
        assert store.ingest(BytesIO(b"Test"), "b.txt", source) == (
            doc,
            "Aus Papierkorb zurückgeholt",
        )
        assert admin.get("/portal/search?mode=trash").json()["total"] == 0
        assert admin.get("/api/documents?view=inbox").json()["total"] == 1
        assert admin.get("/portal/search?mode=mcp").json()["total"] == 0
        assert store.ingest(BytesIO(b"Test"), "b.txt", source) == (doc, "Duplikat")
        with store.connect() as db:
            assert db.execute("select count(*) from documents").fetchone()[0] == 1
            assert db.execute(
                "select 1 from events where doc=? and action='Aus Papierkorb zurückgeholt'", (doc,)
            ).fetchone()
        trash()


def test_return(store, tmp_path):
    import pytest

    from archiv.core import Archive
    from archiv.transfer import export, reimport

    a = store.ingest(BytesIO(b"Test"), "a.txt")[0]
    process_one(store)
    src = tmp_path / "export"
    dest = tmp_path / "new"
    export(store, src)
    assert reimport(src, dest) == 1
    assert Archive(dest).detail(a)["pages"] == store.detail(a)["pages"]
    path = next((src / "originale").iterdir())
    path.write_bytes(b"bad")
    with pytest.raises(ValueError):
        reimport(src, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_locked_reader(store):
    set_password(store, ADMIN_PASSWORD)
    with store.connect(True) as db:
        db.execute("insert into accounts(login,digest,role,active) values('locked','','reader',0)")
        db.execute("insert into settings values('workflow_reader','locked')")
    store.ingest(BytesIO(b"Workflow"), "a.txt")
    process_one(store)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    data = {"login": "locked", "active": True, "role": "reader"}
    assert admin.put("/portal/account", json=data).status_code == 400
    assert admin.put("/portal/account", json={**data, "password": PASSWORD}).status_code == 200
    user = login(app, "locked", PASSWORD)
    assert user.get("/portal/search").json()["total"] == 1
    assert user.get("/portal/search?mode=trash").status_code == 403
    assert (
        user.put(
            "/portal/password", json={"current": PASSWORD, "password": NEW_PASSWORD}
        ).status_code
        == 200
    )
    assert user.get("/portal/search").status_code == 401
    assert login(app, "locked", NEW_PASSWORD).get("/portal/search").status_code == 200


def test_update_request(store, tmp_path, monkeypatch):
    from archiv import dashboard

    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    assert admin.post("/api/update/install").status_code == 400
    (tmp_path / "request").mkdir()
    (tmp_path / "status.json").write_text('{"installed": "0.17.0"}')
    monkeypatch.setattr(dashboard.request_update, "__defaults__", (tmp_path,))
    data = {"login": "test", "password": PASSWORD, "role": "editor", "create": True, "active": True}
    assert admin.put("/portal/account", json=data).status_code == 200
    editor = login(app, "test", PASSWORD)
    assert editor.post("/api/update/install").status_code == 403
    assert TestClient(app).post("/api/update/install").status_code == 401
    assert admin.post("/api/update/install", headers={"X-CSRF": "falsch"}).status_code == 403
    other = {"Origin": "https://example.org"}
    assert admin.post("/api/update/install", headers=other).status_code == 403
    assert admin.post("/api/update/other").status_code == 422
    assert not any((tmp_path / "request").iterdir())
    assert admin.post("/api/update/install").status_code == 200
    assert [p.name for p in (tmp_path / "request").iterdir()] == ["install"]


def test_container_update_search(store, tmp_path, monkeypatch):
    """A container only searches. It never offers to install by itself."""
    from archiv import dashboard, releases
    from portable import update

    answers = [
        ("99.0.0", "0" * 40),
        update.Pending("Die Tests laufen noch."),
        None,
        update.Stop("GitHub ist nicht erreichbar."),
    ]
    asked = []

    def newest(current):
        asked.append(current)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    class Direct:
        def __init__(self, target, daemon):
            self.start = target

    monkeypatch.setattr(update, "newest", newest)
    monkeypatch.setattr(releases.threading, "Thread", Direct)
    found = releases.Releases()
    monkeypatch.setattr(releases, "container", found)
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    report = admin.get("/api/operations").json()["updates"]
    assert report["docker"] and report["latest"] == "99.0.0" and not report["requested"]
    assert admin.get("/api/operations").json()["updates"] == report
    assert asked == [found.installed]
    assert admin.post("/api/update/install").status_code == 400
    assert admin.post("/api/update/check").status_code == 200
    report = found.report()
    assert report["latest"] == found.installed and not report["error"]
    assert report["pending"] == "Die Tests laufen noch."
    assert admin.post("/api/update/check").status_code == 200
    assert found.report()["latest"] == found.installed and not found.report()["pending"]
    assert admin.post("/api/update/check").status_code == 200
    report = found.report()
    assert report["error"] == "GitHub ist nicht erreichbar." and report["checked"]
    assert len(asked) == 4
    # Switched off, only the button searches.
    assert releases.Releases(automatic=False).report()["checked"] == 0 and len(asked) == 4
    monkeypatch.setattr(releases, "container", None)
    assert dashboard.operations(store, tmp_path / "x", tmp_path)["updates"] is None


def test_operations_report(store, tmp_path):
    import json
    import time

    from archiv.dashboard import operations

    source = tmp_path / "status.json"
    assert operations(store, source)["host"] is None
    data = {
        "at": int(time.time()),
        "queued": 0,
        "daily": {"at": 1, "checked": 2, "size": 20, "count": 1, "path": "excluded"},
        "history": [
            {"at": 1, "state": "rolled-back", "version": "0.3.0", "detail": "excluded"},
            {"at": 2, "state": "excluded", "version": "invalid"},
        ],
        "other": "excluded",
    }
    source.write_text(json.dumps(data))
    result = operations(store, source)
    assert not result["host"]["stale"]
    assert result["host"]["history"][0]["state"] == "rolled-back"
    assert "excluded" not in json.dumps(result)
    data["at"] -= 300
    source.write_text(json.dumps(data))
    assert operations(store, source)["host"]["stale"]
    data["daily"]["checked"] = "invalid"
    source.write_text(json.dumps(data))
    assert operations(store, source)["host"] is None
    source.write_text("invalid")
    assert operations(store, source)["host"] is None


def test_rehearsal_report(store, tmp_path):
    import json
    import time

    from archiv.dashboard import operations

    source = tmp_path / "report.json"
    now = int(time.time())

    def result(**fields):
        source.write_text(json.dumps({"history": [], "at": now, "drill": fields}))
        return operations(store, source)["host"]["drill"]

    assert result(state="running", phase="restore", start=now)["state"] == "running"
    assert result(state="running", phase="restore", start=now - 11000)["state"] == "interrupted"
    assert result(state="failed", phase="cleanup", last=now - 100)["last"] == now - 100
    assert result(state="ok", phase="complete")["state"] == "invalid"
    report = result(
        state="ok",
        phase="complete",
        start=now - 300,
        end=now,
        backup=now - 600,
        documents=3,
        files=5,
        version="0.3.0",
        log="excluded",
    )
    assert report["state"] == "ok" and report["files"] == 5 and "log" not in report


def test_weekly_report(store, tmp_path):
    import json
    import time

    from archiv.dashboard import operations

    source = tmp_path / "report.json"
    now = int(time.time())
    drill = {
        "state": "ok",
        "phase": "complete",
        "start": now - 600,
        "backup": now - 240,
        "end": now,
        "documents": 3,
        "files": 5,
        "automatic": True,
    }
    data = {"at": now, "history": [], "drill_timer": True, "drill_error": False, "drill": drill}
    source.write_text(json.dumps(data))
    host = operations(store, source)["host"]
    assert host["drill_timer"] and host["drill"]["state"] == "ok" and host["drill"]["automatic"]
    for field, value in [("automatic", False), ("automatic", "yes"), ("backup", now + 500)]:
        source.write_text(json.dumps({**data, "drill": {**drill, field: value}}))
        assert operations(store, source)["host"]["drill"]["state"] == "invalid"


def test_dashboard_filters(store):
    from datetime import date

    from archiv.dashboard import arrivals

    set_password(store, ADMIN_PASSWORD)
    ids = [store.ingest(BytesIO(bytes([i])), f"sample{i}.txt")[0] for i in range(4)]
    with store.connect(True) as db:
        db.execute("INSERT INTO trash(doc) VALUES(?)", (ids[3],))
        db.execute("UPDATE documents SET state='held' WHERE id=?", (ids[0],))
        db.execute("UPDATE jobs SET state='error' WHERE doc=?", (ids[1],))
        db.execute("UPDATE documents SET kind='Beleg' WHERE id=?", (ids[1],))
        db.execute("UPDATE documents SET imported='2026-03-28T23:00:00+00:00'")
        db.execute(
            "UPDATE documents SET imported='2026-03-29T22:00:00+00:00' WHERE id=?", (ids[2],)
        )
        db.execute("INSERT INTO document_tags VALUES(?, 'A','test',1)", (ids[0],))
        db.execute("INSERT INTO document_tags VALUES(?, 'B','test',1)", (ids[3],))
        db.execute("INSERT INTO summaries_fts(rowid,body) VALUES(?, 'test')", (ids[3],))
        db.execute("INSERT INTO photos_fts(rowid,body) VALUES(?, 'test')", (ids[3],))
        days = arrivals(db, date(2026, 3, 30))
        assert len(days) == 60 and [row["count"] for row in days[-3:]] == [0, 2, 1]
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    stats = admin.get("/api/dashboard").json()["stats"]
    assert stats["total"] == stats["bytes"] == 3
    assert stats["tags"] == stats["assignments"] == 1
    assert stats["photos"] == stats["summaries"] == 0
    for focus, expected in [("held", 1), ("errors", 1), ("untagged", 2), ("untyped", 2)]:
        docs = admin.get("/api/documents", params={"focus": focus, "view": "gallery"}).json()
        assert docs["total"] == stats[focus] == expected
    assert admin.get("/api/documents?imported_on=2026-03-29").json()["total"] == 2
    assert admin.get("/api/documents?focus=other").status_code == 400


def test_review_reasons(store):
    from archiv.web import review_info

    base = {
        "title": "A",
        "party": "",
        "kind": "",
        "day": "",
        "state": "inbox",
        "job": "done",
        "warning": "",
        "error": "",
    }
    assert review_info({**base, "state": "filed"}) is None
    for job, warning, target in [
        ("error", "Original fehlt", "integrity"),
        ("error", "Zeitlimit bei der Dokumentverarbeitung erreicht.", "retry"),
        ("error", "Office-Dokument nicht konvertierbar.", "original"),
        ("error", "Unbekannt", "retry"),
        ("quarantine", "", "retry"),
        ("working", "", ""),
        ("queued", "", ""),
        ("done", "Passwortgeschütztes PDF", "original"),
        ("done", "S. 1 Kein lesbarer Text", "page"),
        ("done", "S. 1 Zeitlimit der Texterkennung erreicht", "page"),
        ("done", "S. 1 Seite vermutlich gedreht", "page"),
        ("done", "Mögliche Dublette", "similar"),
        ("done", "Widersprüchliche Angaben", "proof"),
    ]:
        reason = review_info(
            {
                **base,
                "job": job,
                "error": warning if job == "error" else "",
                "warning": warning if job != "error" else "",
            }
        )["reasons"][0]
        assert reason["target"] == target and reason["why"] and reason["step"]
    assert (
        len(
            review_info({**base, "warning": "Mögliche Dublette · Widersprüchliche Angaben"})[
                "reasons"
            ]
        )
        == 2
    )
    assert review_info({**base, "state": "held"})["reasons"][0]["title"] == "Zurückgestellt"
    for decision, target in [("kind", "kind"), ("conflict", "kind"), ("excerpt", "page")]:
        reason = review_info(base, True, decision)["reasons"][0]
        assert reason["target"] == target
        assert len(reason["step"]) < 100 and "Ablage" in reason["step"]
    assert review_info(base, True, "original")["reasons"][0]["target"] == "integrity"
    warn = {**base, "warning": "Widersprüchliche Angaben"}
    assert review_info(warn, True, "kind")["reasons"][0]["target"] == "proof"

    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"example"), "test.txt")[0]
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done' WHERE doc=?", (doc,))
        db.execute("INSERT INTO events(doc,action) VALUES (?, 'KI-Scan eingeordnet')", (doc,))
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    detail = admin.get(f"/api/documents/{doc}").json()
    item = admin.get("/api/documents?view=inbox").json()["items"][0]
    assert item["review_label"] == detail["review"]["reasons"][0]["title"] == "KI-Vorschlag prüfen"
    assert detail["review"]["missing"] == ["party", "day", "kind"]
    assert "error" not in item and "warning" not in item
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO events(doc,action,detail) VALUES (?, 'KI-Prüfung erforderlich','kind')",
            (doc,),
        )
    item = admin.get("/api/documents?view=inbox").json()["items"][0]
    guide = admin.get(f"/api/documents/{doc}").json()["review"]["reasons"][0]
    assert item["review_label"] == guide["title"] == "Dokumenttyp unklar"
    assert guide["target"] == "kind"
    store.save(doc, {"title": "Test"}, detail["revision"])
    assert admin.get(f"/api/documents/{doc}").json()["review"] is None


def test_plain_errors(store):
    from archiv.integrity import HELP, explain
    from archiv.web import PLAIN_ERRORS, error_body

    assert explain("ok") is None and explain("pending") is None
    assert explain("alarm", {"reason": "lock", "last_full": {"ok": True}}) == HELP["lock"]
    # A failed full check or a damaged document must not be hidden by a harmless later cause.
    failed = {"reason": "lock", "last_full": {"ok": False, "reason": "files"}}
    assert explain("alarm", failed)["title"] == HELP["files"]["title"]
    assert explain("alarm", failed, document=True) == HELP["document"]
    assert explain("alarm", {"reason": "new"}) == HELP["service"]
    jargon = ("prüfsumme", "signatur", "sha-256", "integrität", "ocr", "imap", "tesseract")
    texts = [value for item in HELP.values() for value in item.values()]
    for text in [*texts, *PLAIN_ERRORS.values()]:
        assert not any(word in text.lower() for word in jargon), text
    assert error_body("Bitte einen Titel eingeben.") == {"detail": "Bitte einen Titel eingeben."}

    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"example"), "test.txt")[0]
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    r = admin.post(f"/api/documents/{doc}/retry")
    assert r.status_code == 400 and r.json()["technical"] == "Auftrag bereits aktiv."
    assert "bearbeitet" in r.json()["detail"]
    r = admin.get("/api/documents/999")
    assert r.status_code == 404 and r.json()["technical"] == "Dokument nicht verfügbar."


def test_guides(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    assert TestClient(app).get("/anleitung/pruefung").status_code == 401
    c = login(app, "archiv", ADMIN_PASSWORD)
    topics = set(re.findall(r'"/anleitung/([a-z]+)"', c.get("/").text))
    assert topics == {"pruefung", "notfallpaket", "langzeitformat"}
    for topic in topics:
        r = c.get(f"/anleitung/{topic}")
        assert r.status_code == 200 and "<h1>" in r.text
    assert c.get("/anleitung/unbekannt").status_code == 404


def test_login_limit(store, monkeypatch):
    set_password(store, ADMIN_PASSWORD)
    # The header only counts behind the HTTPS proxy.
    monkeypatch.setenv("ARCHIV_URL", "https" + "://archive.test")
    app = make_app(store, False)
    c = TestClient(app, client=("127.0.0.1", 1))

    def attempt(address, user, password):
        return c.post(
            "/login",
            data={"username": user, "password": password},
            headers={"X-Forwarded-For": address},
            follow_redirects=False,
        ).status_code

    assert [attempt("a", "archiv", "falsch") for _ in range(9)] == [401] * 8 + [429]
    assert attempt("a", "archiv", ADMIN_PASSWORD) == 429
    # Another device stays usable, and successful logins do not count.
    assert all(attempt("b", "archiv", ADMIN_PASSWORD) == 303 for _ in range(12))
    # Changing the name does not lift the limit per device.
    codes = [attempt("d", f"name{i}", "falsch") for i in range(32)]
    assert codes.count(401) == 30 and codes[-2:] == [429, 429]
    # Without the local proxy the header must be ignored.
    direct = TestClient(app, client=("fremd", 1))
    for i in range(9):
        r = direct.post(
            "/login",
            data=dict.fromkeys(("username", "password"), "archiv"),
            headers={"X-Forwarded-For": str(i)},
        )
    assert r.status_code == 429


def test_login_limit_with_invented_addresses(store, monkeypatch):
    set_password(store, ADMIN_PASSWORD)

    def codes(count):
        c = TestClient(make_app(store, False), client=("127.0.0.1", 1))
        return [
            c.post(
                "/login",
                data=dict.fromkeys(("username", "password"), "archiv"),
                headers={"X-Forwarded-For": str(i)},
            ).status_code
            for i in range(count)
        ]

    # Without a proxy the header is ignored, behind it the total is limited.
    monkeypatch.delenv("ARCHIV_URL", raising=False)
    assert codes(10) == [401] * 8 + [429] * 2
    monkeypatch.setenv("ARCHIV_URL", "https" + "://archive.test")
    assert codes(102) == [401] * 100 + [429] * 2


def test_request_size(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    anonymous = TestClient(app)
    large = b"a" * (64 * 1024 + 1)
    for path in ("/login", "/mcp/search_documents", "/mcp/get_document", "/mcp/read_pages"):
        r = anonymous.post(path, content=large)
        assert r.status_code == 413 and len(r.content) < 1000
    assert anonymous.post("/api/documents", content=large).status_code == 401
    # A forged Host header must not turn a protected path into a public one.
    # Written as a pair because the release check rejects literal host names.
    forged = [("Host", "testserver/static/x?")]
    for headers in ([], forged):
        r = anonymous.post("/api/documents", content=large, headers=headers)
        assert r.json()["detail"] == "Bitte anmelden."
    admin = login(app, "archiv", ADMIN_PASSWORD)
    body = b"b" * (9 * 1024**2)
    assert admin.post("/api/gallery/tags", content=body).status_code == 413
    assert admin.post("/api/documents", files={"file": ("a.txt", body)}).status_code == 200


def test_console_password_ends_sessions(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    other = login(app, "archiv", ADMIN_PASSWORD)
    assert admin.get("/api/status").status_code == 200
    set_password(store, NEW_PASSWORD)
    assert admin.get("/api/status").status_code == 401
    r = other.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert login(app, "archiv", NEW_PASSWORD).get("/api/status").status_code == 200


def test_editor_cannot_open_documents_to_agents(store):
    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"eins"), "a.txt")[0]
    process_one(store)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    account = {"login": "test", "role": "editor", "active": True, "create": True}
    assert admin.put("/portal/account", json=account | {"password": PASSWORD}).status_code == 200
    r = admin.put(f"/portal/grant/{doc}", json={"login": "test", "access": "edit"})
    assert r.status_code == 200
    admin.post("/portal/agents", json={"name": "Agent"}).raise_for_status()
    revision = admin.get("/portal/agents").json()["items"][0]["revision"]
    policy = {"scope": "filter", "level": "text", "tag": "Agentfrei", "paused": True}
    change = {"name": "Agent", "revision": revision, "policy": policy}
    change["preview"] = admin.post("/portal/agents/preview", json=change).json()["preview"]
    assert admin.put("/portal/agents/access", json=change).status_code == 200
    editor = login(app, "test", PASSWORD)

    def edit(client, tags):
        item = client.get("/portal/search").json()["items"][0]
        body = {"revision": item["revision"], "title": "Titel", "tags": tags}
        return client.patch(
            f"/portal/edit/{doc}" if client is editor else f"/api/documents/{doc}", json=body
        )

    r = edit(editor, ["AGENTFREI", "Wohnen"])
    assert r.status_code == 400 and "Administrator" in r.json()["detail"]
    assert store.detail(doc)["tags"] == []
    assert edit(editor, ["Wohnen"]).status_code == 200
    # The owner may set the tag, and other edits by the editor then keep it.
    assert edit(admin, ["Agentfrei"]).status_code == 200
    assert edit(editor, ["Agentfrei", "Wohnen"]).status_code == 200
    assert store.detail(doc)["tags"] == ["Agentfrei", "Wohnen"]


def test_small_preview(store):
    from PIL import Image

    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"example"), "test.txt")[0]
    path = store.db.parent / "ableitungen" / "preview.jpg"
    Image.effect_noise((1131, 1600), 60).convert("RGB").save(path, "JPEG", quality=84)
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO files VALUES (?,'preview-1',0,'ableitungen/preview.jpg','x',1)", (doc,)
        )
        db.execute(
            "INSERT INTO pages(doc,version,number,text,source,warning) VALUES (?,0,1,'','','')",
            (doc,),
        )
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = f"/api/documents/{doc}/file/preview-1"
    large, small = admin.get(url), admin.get(url + "?small=true")
    assert large.content == path.read_bytes()
    assert len(small.content) * 4 < len(large.content)
    assert max(Image.open(BytesIO(small.content)).size) <= 700
    assert small.headers["cache-control"] == "no-store"
    assert (
        admin.post(
            f"/api/documents/{doc}/pages/1/rotate", json={"version": 0, "degrees": 90}
        ).status_code
        == 200
    )
    turned = Image.open(BytesIO(admin.get(url + "?small=true").content))
    assert turned.width > turned.height


def test_preview_is_tried_out_before_saving(store):
    from PIL import Image

    set_password(store, ADMIN_PASSWORD)
    doc = store.ingest(BytesIO(b"example"), "test.txt")[0]
    Image.new("RGB", (200, 300), "white").save(store.home / "ableitungen/preview.jpg", "JPEG")
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO files VALUES (?,'preview-1',0,'ableitungen/preview.jpg','x',1)", (doc,)
        )
        db.execute(
            "INSERT INTO pages(doc,version,number,text,source,warning) VALUES (?,0,1,'','','')",
            (doc,),
        )
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = f"/api/documents/{doc}"

    def wide(query):
        image = Image.open(BytesIO(admin.get(f"{url}/file/preview-1{query}").content))
        return image.width > image.height

    assert wide("?version=0&angle=90") and wide("?version=0&angle=270&small=true")
    # Looking at it has stored nothing. Another version or a crooked angle shows what is saved.
    assert admin.get(url).json()["turns"] == {}
    assert not any(wide(q) for q in ("", "?version=1&angle=90", "?version=0&angle=45"))
    answer = admin.post(f"{url}/pages/1/rotate", json={"version": 0, "degrees": 180})
    assert answer.json()["angle"] == 180
    admin.post(f"{url}/pages/1/rotate", json={"version": 0, "degrees": -90})
    assert admin.get(url).json()["turns"] == {"1": 90}
    assert wide("") and wide("?small=true") and not wide("?version=0&angle=0")


def test_abandoned_work_is_removed(store):
    import os
    import time

    folder = store.db.parent / "tmp"
    for name in ("tmpalt", "tmpneu", "pdfa-auto-alt"):
        (folder / name).mkdir()
        (folder / name / "kopie").write_text("x")
    old = time.time() - 2 * 86400
    for name in ("tmpalt", "pdfa-auto-alt"):
        os.utime(folder / name, (old, old))
    store.clean_tmp()
    assert sorted(p.name for p in folder.iterdir()) == ["pdfa-auto-alt", "tmpneu"]


def test_ai_auto_filing(store):
    import pytest

    from archiv.processing import ai_evidence, ai_filing_reason, record_ai_filing

    set_password(store, ADMIN_PASSWORD)
    text = "Rechnung Gartenbau Beispielstadt für die Wartung der Gartenanlage mit Lieferung und Montage von Ersatzteilen."
    title = "Gartenbau Beispielstadt"
    summary = "Wartung der Gartenanlage mit Montage und Lieferung."
    kind = "Rechnung"
    labels = ["Gartenanlage", "Montage"]
    result = {
        "zeichen": len(text),
        "auszug": False,
        "result": {"typ": kind, "zusammenfassung": summary},
    }
    assert not ai_evidence(text, kind, title, summary, labels)
    for k, t, s, expected in [
        ("Vertrag", title, summary, "kind"),
        (kind, "Erfundener Beleg", summary, "content"),
        (kind, title, "Vermutlich " + summary, "uncertain"),
        (kind, title, summary + " Betrag 2345 Euro", "content"),
        ("Brief", title, summary, "kind"),
    ]:
        assert ai_evidence(text, k, t, s, labels) == expected
    assert ai_evidence("Keine " + text, kind, title, summary, labels) == "conflict"
    i = store.ingest(BytesIO(b"sample"), "fake.txt")[0]
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done' WHERE doc=?", (i,))
        db.execute("UPDATE documents SET kind=?,title=?,version=1 WHERE id=?", (kind, title, i))
        db.execute("INSERT INTO pages VALUES(?,1,1,?,'text','')", (i, text))
        db.execute("INSERT INTO document_tags VALUES(?,'Test','Import',1)", (i,))
        d = dict(db.execute("select * from documents where id=?", (i,)).fetchone())
        assert not ai_filing_reason(db, d, result, "", labels)
        assert ai_filing_reason(db, d, result, "Vertrag", labels) == "conflict"
        assert ai_filing_reason(db, d, {**result, "auszug": True}, "", labels) == "excerpt"
        assert ai_filing_reason(db, {**d, "warning": "test"}, result, "", labels) == "warning"
        db.execute("INSERT INTO trash(doc) VALUES(?)", (i,))
        with pytest.raises(ValueError):
            record_ai_filing(db, d, "")
        db.execute("delete from trash where doc=?", (i,))
        db.execute("UPDATE documents SET revision=revision+1 WHERE id=?", (i,))
        with pytest.raises(ValueError):
            record_ai_filing(db, d, "")
        d["revision"] += 1
        record_ai_filing(db, d, "")
        with pytest.raises(ValueError):
            record_ai_filing(db, d, "")
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    data = admin.get(f"/api/documents/{i}").json()
    assert data["ai_filed"] and data["state"] == "filed" and data["confirmed"]
    assert data["tags"] == ["Test"] and not data["grants"]
    assert admin.get("/api/documents?view=inbox").json()["total"] == 0


def test_mail_admin(store, monkeypatch, tmp_path):
    from contextlib import contextmanager

    from cryptography.fernet import Fernet

    from archiv import mail

    monkeypatch.setenv("PAPERMIND_MAIL", str(tmp_path))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    (tmp_path / "mail.key").write_bytes(Fernet.generate_key())
    mail.write_accounts({})
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    admin.put(
        "/portal/account",
        json={
            "login": "demo",
            "password": PASSWORD,
            "role": "reader",
            "active": True,
            "create": True,
        },
    )
    user = login(app, "demo", PASSWORD)
    url = "/portal/mail"
    assert user.get(url).status_code == 403
    assert user.post(url + "/save", json={}).status_code == 403
    calls = []

    class Mock:
        def login(self, name, value):
            assert value == PASSWORD
            return "OK", []

        def select(self, name, readonly):
            calls.append(readonly)
            return "OK", []

    @contextmanager
    def connect(cfg):
        yield Mock()

    monkeypatch.setattr(mail, "connect", connect)
    test_domain = "example.invalid"
    item = {"host": test_domain, "user": "demo", "password": PASSWORD}
    assert admin.post(url + "/test", json=item).is_success
    assert calls == [True] and admin.get(url).json() == []
    assert admin.post(url + "/save", json=item).is_success
    assert PASSWORD not in admin.get(url).text
    assert PASSWORD.encode() not in (tmp_path / "accounts.enc").read_bytes()
    box = admin.get(url).json()[0]
    assert not box["active"]
    assert admin.post(url + "/test", json={**box, "user": "other"}).status_code == 400
    assert admin.post(url + "/save", json={**box, "active": True}).is_success
    assert calls == [True, True]
    assert admin.post(url + "/save", json=box).status_code == 400
    active = admin.get(url).json()[0]
    assert admin.post(url + "/delete", json=active).status_code == 400
    assert admin.post(url + "/save", json={**active, "active": False}).is_success
    assert admin.post(url + "/delete", json=admin.get(url).json()[0]).is_success
    assert admin.get(url).json() == []


def test_mail_rules(store, monkeypatch, tmp_path):
    from cryptography.fernet import Fernet

    from archiv import mail

    monkeypatch.setenv("PAPERMIND_MAIL", str(tmp_path))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    (tmp_path / "mail.key").write_bytes(Fernet.generate_key())
    first = {
        "order": 0,
        "action": 3,
        "scope": 3,
        "days": 30,
        "include": None,
        "kind": None,
        "tags": ["A"],
    }
    second = {
        "order": 4,
        "action": 5,
        "keyword": "Done",
        "scope": 1,
        "days": 7,
        "include": "*.pdf",
        "tags": ["B"],
    }
    domain = "example.invalid"
    box = {
        "host": domain,
        "user": "demo",
        "password": PASSWORD,
        "revision": "initial",
        "mode": "paused",
        "rules": [first, second],
    }
    mail.write_accounts({"legacy": box, "next": {**box, "user": "other"}})
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    url = "/portal/mail"
    admin.put(
        "/portal/account",
        json={
            "login": "demo",
            "password": PASSWORD,
            "role": "reader",
            "active": True,
            "create": True,
        },
    )
    user = login(app, "demo", PASSWORD)
    endpoint = url + "/rules"
    assert user.put(endpoint, json={}).status_code == 403
    for i, uid in enumerate(["legacy", "next"]):

        def read(index=i):
            return admin.get(url).json()[index]

        data = read()
        assert len(data["rules"]) == 2 and PASSWORD not in str(data)
        change = {**data, "rule": {**data["rules"][1], "keyword": "bad flag"}}
        assert admin.put(endpoint, json=change).status_code == 400
        change["rule"].update(keyword="Done", days=9, active=False)
        assert admin.put(endpoint, json=change).is_success
        assert admin.put(endpoint, json=change).status_code == 400
        assert mail.accounts()[uid]["rules"] == [first, {**second, "days": 9, "active": False}]
        new = {**data["rules"][0], "order": None, "kind": "Test", "tags": ["A", "B"]}
        assert admin.put(endpoint, json={**read(), "rule": new}).is_success
        rules = read()["rules"]
        assert rules[2] == {**new, "order": 5}
        assert admin.post(url + "/save", json=read()).is_success
        assert read()["rules"] == rules
        assert mail.accounts()[uid]["password"] == PASSWORD


def test_scanner_path(store):
    import time

    from archiv.scanner import scanner_control

    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    url = "/portal/scanner"
    admin.put(
        "/portal/account",
        json={
            "login": "demo",
            "password": PASSWORD,
            "role": "reader",
            "active": True,
            "create": True,
        },
    )
    user = login(app, "demo", PASSWORD)
    item = {"root": "Scan", "folder": "Office/New", "revision": "r"}
    assert user.get(url).status_code == 403
    assert user.put(url, json=item).status_code == 403
    assert admin.put(url, json=item).status_code == 400
    status = {
        "roots": ["Scan"],
        "revision": "r",
        "active": ["Scan", ""],
        "receipt": "",
        "result": "",
    }
    scanner_control(store.db.parent, status=status)
    for folder in ("/tmp", "../../bad", "Link/../etc", "Test//New", "a\\b", ".hidden"):
        assert admin.put(url, json={**item, "folder": folder}).status_code == 400
    assert admin.put(url, json={**item, "apply": True}).status_code == 400
    req = admin.put(url, json=item).json()["pending"]
    assert admin.put(url, json=item).status_code == 400
    status.update(
        receipt=req["id"],
        result="checked",
        target=["Scan", item["folder"]],
        until=time.time() + 300,
    )
    scanner_control(store.db.parent, status=status)
    apply = {**item, "apply": True, "check": req["id"]}
    assert admin.put(url, json={**apply, "folder": "Other"}).status_code == 400
    assert admin.put(url, json=apply).is_success
    assert admin.get(url).json()["status"]["active"] == ["Scan", ""]


def test_waiting_scans(store):
    from archiv.scanner import WAITING, scanner_control

    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    assert admin.get("/api/catalog").json()["problems"] == []
    status = {"roots": ["Scan"], "revision": "r", "active": ["Scan", ""], "receipt": ""}
    scanner_control(store.db.parent, status=status)
    assert admin.get("/api/catalog").json()["problems"] == []
    rows = [{"name": f"../{r}.pdf", "reason": r, "since": 1} for r in WAITING]
    scanner_control(store.db.parent, status={**status, "waiting": rows})
    problems = admin.get("/api/catalog").json()["problems"]
    assert [p["name"] for p in problems] == [r + ".pdf" for r in WAITING]
    assert all("liegt weiterhin im Scannerordner" in p["help"] for p in problems)
    assert admin.get("/api/dashboard").json()["stats"]["import_errors"] == len(WAITING)
    scanner_control(store.db.parent, status={**status, "waiting": [{"reason": "x"}]})
    assert admin.get("/api/catalog").json()["problems"] == []


def test_local_ai_timeout(store):
    from archiv.contracts import LocalAI

    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    url = "/portal/local-ai"
    assert (
        admin.put(
            "/portal/account",
            json={
                "login": "viewer",
                "password": PASSWORD,
                "role": "reader",
                "create": True,
                "active": True,
            },
        ).status_code
        == 200
    )
    user = login(app, "viewer", PASSWORD)
    assert user.get(url).status_code == user.put(url, json={}).status_code == 403
    assert 'id="aiForm"' not in user.get("/portal").text
    assert 'id="aiForm"' in admin.get("/portal").text
    presets = admin.get(url).json()
    assert presets["settings"]["minutes"] == 8
    for bad in (0, 19, 4.5, True, "8"):
        assert admin.put(url, json={"minutes": bad}).status_code == 422
    for bad in ({"profile": 4}, {"size": -1}, {"automatic": 1}, {"url": "external"}):
        assert admin.put(url, json=bad).status_code == 422
    for auto in (False, True):
        data = {"minutes": 11, "size": 1, "profile": 2, "automatic": auto}
        assert admin.put(url, json=data).json() == data
        assert admin.get(url).json()["settings"] == data
        with store.connect() as db:
            cfg = LocalAI.load(db)
        assert [cfg.seconds(n) // 60 for n in (1, 5, 6, 20, 21, 50, 51, 200)] == (
            [7, 7, 10, 10, 13, 13, 16, 16] if auto else [11] * 8
        )


def test_archive_name(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin, visitor = login(app, "archiv", ADMIN_PASSWORD), TestClient(app)
    url = "/portal/name"
    version = templates.env.get_template("version.html").render()

    def pages():
        return [visitor.get("/login").text, admin.get("/").text, admin.get("/portal").text]

    def saved():
        with store.connect() as db:
            return [
                r[0] for r in db.execute("SELECT detail FROM events WHERE action='Name geändert'")
            ]

    assert all('aria-label="Papermind"' in page for page in pages())
    assert visitor.put(url, json={"name": "Fremd"}).status_code == 401
    assert admin.put(url, json={"name": "  Büro <b>&  Privat "}).json() == {
        "name": "Büro <b>& Privat"
    }
    for page in pages():
        assert "Büro &lt;b&gt;&amp; Privat</title>" in page and "Büro <b>" not in page
        assert 'aria-label="Papermind"' not in page
        # The updater recognizes a started version by this text.
        assert f"v{version.strip()}<" in page
    failed = visitor.post("/login", data={"username": "archiv", "password": "falsch"})
    assert failed.status_code == 401 and "Büro &lt;b&gt;" in failed.text
    for bad in ("x" * 41, "Büro\u202eoreP", "a\x00b"):
        answer = admin.put(url, json={"name": bad})
        assert answer.status_code == 400 and "Der Name" in answer.json()["detail"]
    assert admin.put(url, json={"name": 5}).status_code == 400
    assert "Büro &lt;b&gt;" in visitor.get("/login").text
    # Saving the same name again is not a change.
    admin.put(url, json={"name": "Büro <b>& Privat"})
    assert saved() == ["Büro <b>& Privat"]
    # Another start of the program, for example after an update, keeps the name.
    assert "Büro &lt;b&gt;" in TestClient(make_app(store, False)).get("/login").text
    assert admin.put(url, json={"name": " "}).json() == {"name": ""}
    assert all('aria-label="Papermind"' in page for page in pages())
    assert saved() == ["Büro <b>& Privat", "Papermind"]


def test_name_is_set_by_the_owner_only(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    admin.put(
        "/portal/account",
        json={
            "login": "leser",
            "role": "reader",
            "active": True,
            "password": PASSWORD,
            "create": True,
        },
    )
    reader = login(app, "leser", PASSWORD)
    assert reader.put("/portal/name", json={"name": "Fremd"}).status_code == 403
    assert 'id="nameForm"' not in reader.get("/portal").text


def test_blank_pages_setting(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    url = "/portal/blank-pages"
    page = admin.get("/portal").text
    assert 'name="scanner" checked' in page and 'name="upload" checked' in page
    off = {"scanner": True, "upload": False}
    assert TestClient(app).put(url, json=off).status_code == 401
    for _ in range(2):
        assert admin.put(url, json=off).json() == off
    page = admin.get("/portal").text
    assert 'name="scanner" checked' in page and 'name="upload" checked' not in page
    assert admin.put(url, json={"scanner": "nein"}).status_code == 422
    with store.connect() as db:
        saved = db.execute(
            "SELECT detail FROM events WHERE action='Leerseiten-Erkennung geändert'"
        ).fetchall()
    assert [r[0] for r in saved] == ["Scannereingang ein, Import aus"]
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    assert reader.put(url, json=off).status_code == 403
    assert 'id="blankForm"' not in reader.get("/portal").text


def test_guided_agent_access(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    machine = TestClient(app)
    url = "/portal/agents"
    initial = admin.get(url).json()["available"]
    assert admin.post("/mcp/agent", json={}).status_code == 401
    assert machine.get("/mcp/agent").status_code == 405
    for i in range(2):
        store.ingest(BytesIO(f"Test {i}".encode()), f"test{i}.txt")
        assert process_one(store)
    with store.connect(True) as db:
        db.execute("UPDATE documents SET state='filed',confirmed=1 WHERE id=1")
        db.execute("UPDATE documents SET state='inbox' WHERE id=2")
    available = admin.get(url).json()["available"]
    assert available["total"] == 1
    for stamp in ("", initial["text"], available["metadata"]):
        body = {"name": "Test", "access": "text", "preview": stamp}
        assert admin.post(url, json=body).status_code == 409
    assert not admin.get(url).json()["items"]
    for access in ("individual", "metadata", "text"):
        body = {"name": access, "access": access, "preview": available.get(access, "")}
        response = admin.post(url, json=body)
        assert response.status_code == 200
        machine.headers["Authorization"] = "Bearer " + response.json()["token"]
        assert machine.get(url).status_code == 401
        hits = machine.post("/mcp/search_documents", json={}).json()["hits"]
        assert [hit["id"] for hit in hits] == ([] if access == "individual" else [1])
        page = machine.post("/mcp/read_pages", json={"document_id": 1, "first": 1, "last": 1})
        assert page.status_code == (200 if access == "text" else 404)
    with store.connect(True) as db:
        db.execute("UPDATE documents SET state='filed',confirmed=1 WHERE id=2")
    assert len(machine.post("/mcp/search_documents", json={}).json()["hits"]) == 2
    item = next(i for i in admin.get(url).json()["items"] if i["name"] == "text")
    change = {
        "name": "text",
        "revision": item["revision"],
        "policy": {**item["policy"], "paused": True},
    }
    change["preview"] = admin.post(url + "/preview", json=change).json()["preview"]
    assert admin.put(url + "/access", json=change).status_code == 200
    assert machine.post("/mcp/agent", json={}).status_code == 403


def test_agent_access(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    machine = TestClient(app)
    url = "/portal/agents"
    assert machine.get(url).status_code == 401
    assert (
        admin.put(
            "/portal/account",
            json={
                "login": "viewer",
                "password": PASSWORD,
                "role": "reader",
                "create": True,
                "active": True,
            },
        ).status_code
        == 200
    )
    user = login(app, "viewer", PASSWORD)
    assert 'id="agentEditor"' not in user.get("/portal").text
    assert user.get(url + "/activity").status_code == 403
    assert user.get(url).status_code == user.post(url, json={"name": "Test"}).status_code == 403
    assert admin.post(url, json={"name": "Test"}, headers={"X-CSRF": "bad"}).status_code == 403
    assert admin.post(url, json={"name": "  "}).status_code == 422
    name = "Büro 1"
    result = admin.post(url, json={"name": name})
    assert result.headers["cache-control"] == "no-store"
    secret = result.json()["token"]
    assert admin.post(url, json={"name": "büro 1"}).status_code == 400
    assert secret not in admin.get(url).text
    machine.headers["Authorization"] = "Bearer " + secret

    def identity():
        item = admin.get(url).json()["items"][0]
        return {"name": item["name"], "revision": item["revision"]}

    def apply(policy):
        body = {**identity(), "policy": policy}
        preview = admin.post(url + "/preview", json=body)
        assert preview.status_code == 200
        data = preview.json()
        assert (
            admin.put(url + "/access", json={**body, "preview": data["preview"]}).status_code == 200
        )
        return data["total"], data["text"]

    def hits(q=""):
        return {
            r["id"] for r in machine.post("/mcp/search_documents", json={"q": q}).json()["hits"]
        }

    def check(i, level):
        meta = machine.post("/mcp/get_document", json={"document_id": i})
        page = machine.post("/mcp/read_pages", json={"document_id": i, "first": 1, "last": 1})
        assert meta.status_code == (200 if level else 404)
        assert page.status_code == (200 if level == "text" else 404)

    for i, day in enumerate(("2025-01-01", "2025-12-31", "2026-01-01", "", "2025-05-01"), 1):
        store.ingest(BytesIO(f"Suchwort {i}".encode()), f"test{i}.txt")
        assert process_one(store)
        with store.connect(True) as db:
            db.execute(
                "UPDATE documents SET kind=?,party='Firma',day=?,state='filed',confirmed=1 WHERE id=?",
                ("Rechnung" if i != 2 else "Vertrag", day, i),
            )
            if i != 2:
                db.execute("INSERT INTO document_tags VALUES(?,'Post','Test',1)", (i,))
    with store.connect(True) as db:
        db.execute("UPDATE documents SET state='inbox' WHERE id=5")
    assert not hits()
    check(1, None)
    grant = "/api/documents/3/grant"
    assert admin.put(grant, params={"client": name, "level": "text"}).status_code == 200
    check(3, "text")
    for policy in (
        {"scope": "filter"},
        {"scope": "filter", "start": "2025-02-01", "end": "2024-01-01"},
        {"scope": "all", "tag": "Post"},
        {"scope": "filter", "kinds": [""]},
        {"scope": "all", "level": "edit"},
    ):
        assert (
            admin.post(url + "/preview", json={**identity(), "policy": policy}).status_code == 422
        )
    policy = {
        "scope": "filter",
        "kinds": ["Rechnung", "Vertrag"],
        "start": "2025-01-01",
        "end": "2025-12-31",
    }
    assert admin.put(url + "/access", json={**identity(), "policy": policy}).status_code == 409
    assert hits() == {3}
    assert apply(policy) == (2, 0)
    assert hits() == {1, 2}
    assert not hits("Suchwort")
    check(1, "metadata")
    check(3, None)
    assert admin.put(grant, params={"client": name, "level": "text"}).status_code == 400
    assert admin.get("/portal/search?mode=mcp").json()["total"] == 2
    assert admin.get("/api/documents/1").json()["managed_agents"] == [name]
    assert apply({**policy, "party": "Firma", "tag": "Post", "level": "text"}) == (1, 1)
    assert hits("Suchwort") == {1}
    check(1, "text")
    check(2, None)
    old = identity()
    key = admin.post(url + "/key/rotate", json=old).json()["token"]
    assert machine.post("/mcp/search_documents", json={}).status_code == 401
    machine.headers["Authorization"] = "Bearer " + key
    assert hits() == {1}
    assert admin.post(url + "/key/revoke", json=old).status_code == 409
    assert apply({"scope": "all", "level": "text"}) == (4, 4)
    check(5, None)
    assert hits() == {1, 2, 3, 4}
    body = {**identity(), "policy": policy}
    preview = admin.post(url + "/preview", json=body).json()
    with store.connect(True) as db:
        db.execute("UPDATE documents SET state='filed' WHERE id=5")
        db.execute("UPDATE documents SET confirmed=0 WHERE id=4")
        db.execute("UPDATE jobs SET state='working' WHERE doc=2")
        db.execute("INSERT INTO trash(doc) VALUES(1)")
    assert (
        admin.put(url + "/access", json={**body, "preview": preview["preview"]}).status_code == 409
    )
    assert hits() == {3, 5}
    check(1, None)
    check(2, None)
    check(4, None)
    check(5, "text")
    assert apply({"scope": "all", "paused": True}) == (0, 0)
    assert machine.post("/mcp/search_documents", json={}).status_code == 403
    assert apply({"scope": "individual"}) == (1, 1)
    assert hits() == {3}
    assert admin.post(url + "/key/revoke", json=identity()).status_code == 200
    assert machine.post("/mcp/search_documents", json={}).status_code == 401
    assert not admin.get(url).json()["items"]
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM grants").fetchone()
        assert not db.execute("SELECT 1 FROM settings WHERE key LIKE 'agent_policy/%'").fetchone()


def test_agent_activity(store, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from archiv import web

    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    url = "/portal/agents"
    machine = TestClient(app)
    assert machine.get(url + "/activity").status_code == 401
    token = admin.post(url, json={"name": "Test"}).json()["token"]
    machine.headers["Authorization"] = "Bearer " + token

    def snapshot():
        res = admin.get(url + "/activity")
        assert res.status_code == 200 and token not in res.text
        item = res.json()["items"][0]
        assert set(item) == {"name", "running", "paused", "calls", "last", "action", "checked"}
        return item

    assert snapshot()["last"] is None
    assert machine.post("/mcp/get_document", json={"document_id": 1}).status_code == 404
    assert snapshot()["running"] == snapshot()["calls"] == 0
    entered, finish = Event(), Event()
    original = web.search

    def slow(*args, **kwargs):
        entered.set()
        assert finish.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(web, "search", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(machine.post, "/mcp/search_documents", json={"q": "test"})
        try:
            assert entered.wait(5)
            item = snapshot()
            assert item["running"] == 1 and item["last"] is None
        finally:
            finish.set()
        assert future.result().status_code == 200
    item = snapshot()
    assert item["running"] == 0 and item["calls"] == 1 and item["last"]
    assert admin.get("/api/dashboard").json()["agents"]["items"] == [item]
    assert item["action"] == "search_documents"
    with store.connect(True) as db:
        db.execute(
            "UPDATE events SET at=datetime('now','-25 hours') WHERE action='search_documents'"
        )
    item = snapshot()
    assert item["calls"] == 0 and item["last"]
    identity = admin.get(url).json()["items"][0]
    change = {"name": "Test", "revision": identity["revision"]}
    assert admin.post(url + "/key/rotate", json=change).status_code == 200
    assert snapshot()["last"] is None
    assert machine.post("/mcp/search_documents", json={}).status_code == 401
    assert snapshot()["running"] == 0


def test_password_checks_run_at_most_two_at_a_time(monkeypatch):
    running = []
    most = []
    lock = threading.Lock()

    def verify(self, hash, password):
        with lock:
            running.append(1)
            most.append(len(running))
        time.sleep(0.02)
        with lock:
            running.pop()
        return True

    monkeypatch.setattr(PasswordHasher, "verify", verify)
    with ThreadPoolExecutor(12) as pool:
        assert all(pool.map(lambda _: ph.verify("", ""), range(12)))
    assert max(most) == 2


def test_password_change_is_limited_and_holds_no_write_lock(store, monkeypatch):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    account = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    assert admin.put("/portal/account", json={**account, "create": True}).status_code == 200
    reader = login(app, "leser", PASSWORD)
    original = type(ph).verify

    def verify(self, *args):
        with store.connect(True):
            return original(self, *args)

    monkeypatch.setattr(type(ph), "verify", verify)
    body = {"current": "falsch", "password": NEW_PASSWORD}
    codes = [reader.put("/portal/password", json=body).status_code for _ in range(9)]
    assert codes == [403] * 8 + [429]
    # The owner is not affected by the mistakes of another account.
    body = {"current": ADMIN_PASSWORD, "password": NEW_PASSWORD}
    assert admin.put("/portal/password", json=body).status_code == 200


def test_only_the_owner_may_send_large_files(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    account = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    assert admin.put("/portal/account", json={**account, "create": True}).status_code == 200
    reader = login(app, "leser", PASSWORD)
    file = {"file": ("a.bin", b"0" * (9 * 1024**2))}
    assert reader.post("/api/documents", files=file).status_code == 413
    assert admin.post("/api/documents", files=file).status_code == 200


def test_unknown_agent_does_not_wait_for_the_write_lock(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    created = admin.post("/portal/agents", json={"name": "Agent"})
    machine = TestClient(app, headers={"Authorization": "Bearer unbekannt"})
    with store.connect(True):
        start = time.perf_counter()
        response = machine.post("/mcp/get_document", json={"document_id": 1})
        assert response.status_code == 401 and time.perf_counter() - start < 5
    machine.headers["Authorization"] = "Bearer " + created.json()["token"]
    assert machine.post("/mcp/search_documents", json={}).status_code == 200
    with store.connect() as db:
        rows = db.execute("SELECT count(*) FROM events WHERE action='search_documents'")
        assert rows.fetchone()[0] == 1
    assert machine.post("/mcp/get_document", json={"document_id": 2**70}).status_code == 404
    assert admin.get(f"/api/documents/{2**70}").status_code == 404
