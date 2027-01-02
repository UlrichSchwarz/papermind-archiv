import html
import json
import threading
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import dashboard, integrity, releases
from archiv import security_report as s
from archiv.web import make_app, set_password


def test_permissions(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    path = "/api/security/checklist/firewall?checked=true"
    assert TestClient(app).get("/sicherheit").status_code == 401
    assert TestClient(app).put(path).status_code == 401
    for role in ["reader", "editor"]:
        data = {"login": role, "role": role, "active": True, "password": PASSWORD, "create": True}
        assert admin.put("/portal/account", json=data).status_code == 200
        other = login(app, role, PASSWORD)
        assert other.get("/sicherheit").status_code == 403
        assert other.put(path).status_code == 403
    assert admin.put(path, headers={"X-CSRF": "bad"}).status_code == 403
    assert admin.put(path, headers={"Origin": "https://other.invalid"}).status_code == 403
    assert admin.put(path.replace("firewall", "integrity")).status_code == 404
    assert admin.put(path).json()["at"]
    assert s.report(store, True)["remaining"] == len(s.MANUAL) - 1
    assert not s.confirmed(store.home, "firewall", time.time() + 31 * s.DAY)
    assert admin.put(path.replace("true", "false")).json()["at"] == ""
    assert s.report(store, True)["remaining"] == len(s.MANUAL)


def test_report(store, monkeypatch):
    set_password(store, ADMIN_PASSWORD)
    c = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    monkeypatch.setattr(
        integrity, "status", lambda store: {"state": "alarm", "detail": "NEVER-RENDER"}
    )
    monkeypatch.setattr(dashboard, "host_status", lambda: None)
    monkeypatch.setattr(releases, "container", SimpleNamespace(lock=threading.Lock(), checked=0))
    monkeypatch.setattr(dashboard, "operations", lambda *_: 1 / 0)
    response = c.get("/sicherheit")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.context["rows"][0] == ("integrity", "action")
    assert "NEVER-RENDER" not in response.text and str(store.home) not in response.text
    assert response.text.count('type="checkbox"') == len(s.MANUAL) + 1
    assert "Sicherheitsbericht" in response.text and "Firewall" in response.text
    assert "/sicherheit" in c.get("/").text


def test_backups():
    now = 2000000000
    host = {
        "stale": False,
        "daily_timer": True,
        "drill_timer": True,
        "keys_timer": True,
        "keycheck": now,
        "daily": {"at": now - 20, "checked": now, "size": 5},
        "drill": {"state": "ok", "end": now},
    }
    assert set(s.backup_status(host, now).values()) == {"ok"}
    assert set(s.backup_status(dict(host, stale=True), now).values()) == {"unknown"}
    assert set(s.backup_status(host, now + 9 * s.DAY).values()) == {"review"}
    assert set(
        s.backup_status(
            dict(host, daily_timer=False, keys_error=True, drill_error=True), now
        ).values()
    ) == {"action"}
    assert s.backup_status(dict(host, keycheck=now + 3600), now)["key"] == "review"
    assert (
        s.backup_status(dict(host, drill={"state": "failed", "last": now}), now)["restore"]
        == "action"
    )


def test_mcp_scope_and_invalid_policy(store):
    with store.connect(True) as db:
        db.execute("INSERT INTO clients VALUES ('example','test')")
        db.execute("""INSERT INTO settings VALUES ('agent_policy/test','{"scope":"all"}')""")
    assert s.unrestricted(store) == "review"
    with store.connect(True) as db:
        db.execute(
            """UPDATE settings SET value='{"scope":"all","paused":true}' WHERE key='agent_policy/test'"""
        )
    assert s.unrestricted(store) == "ok"
    with store.connect(True) as db:
        db.execute("UPDATE settings SET value='invalid' WHERE key='agent_policy/test'")
    assert dict(s.report(store, True)["rows"])["mcp"] == "unknown"


def test_evidence(store, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(integrity, "status", lambda _: {"state": "ok", "last_full": {"end": now}})
    monkeypatch.setattr(
        releases,
        "container",
        SimpleNamespace(lock=threading.Lock(), checked=now, installed="1.0.0", latest="1.0.0"),
    )
    monkeypatch.setattr(dashboard, "host_status", lambda: {"stale": True, "keycheck": now - 70})
    report = s.report(store, True)
    assert report["observed"] == {
        "key": s.stamp(now - 70),
        "integrity": s.stamp(now),
        "update": s.stamp(now),
    }
    assert dict(report["rows"])["key"] == "unknown"
    assert dict(report["rows"])["update"] == "ok"
    assert sum(report["counts"].values()) == 11
    assert len(report["manual"]) == 9


def test_translations():
    from archiv import i18n

    for lang in ("en", "fr", "es", "it"):
        texts = i18n.catalog(lang)
        for msg in [
            *s.TITLES.values(),
            *s.STEPS.values(),
            *(text for item in s.REASONS.values() for text in item.values()),
        ]:
            assert msg in texts


def test_prompts(store):
    from archiv import i18n

    ignored = (i18n.BASE.parent / ".dockerignore").read_text().split()
    assert "!archiv/prompts/*.json" in ignored
    shape = None
    for lang in i18n.LANGUAGES:
        texts = s.prompts(lang)
        assert list(texts) == list(s.MANUAL) and len(set(texts.values())) == len(s.MANUAL)
        for name, text in texts.items():
            title = i18n.catalog(lang).get(s.TITLES[name], s.TITLES[name])
            assert title in text and "papermind.service" in text
        source = json.loads((i18n.BASE / f"prompts/{lang}.json").read_text())
        count = [len(source[k]) for k in ("rule_list", "fact_list", "report_list")]
        count += [len(p["steps"]) for p in source["points"].values()]
        shape = shape or count
        assert count == shape, lang

    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    for lang in ("de", "it"):
        admin.put("/portal/language", json={"language": lang})
        page = html.unescape(admin.get("/sicherheit").text)
        assert all(text in page for text in s.prompts(lang).values())
