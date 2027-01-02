import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import i18n
from archiv import update_review as u
from archiv.web import make_app, set_password

URL = "/api/security/update-review"
SCHEDULE = {"profile": "lxc", "zone": "Europe/Paris", "clock": "08:40"}
PUBLISHER = Path(__file__).resolve().parents[1] / "scripts" / "update_evidence.py"


@pytest.fixture
def source(tmp_path, monkeypatch):
    folder = tmp_path / "evidence"
    folder.mkdir()
    monkeypatch.setenv("PAPERMIND_REVIEW_DIR", str(folder))
    return folder


def publish(folder, target, outcome="checked", *flags):
    args = [sys.executable, str(PUBLISHER), str(folder), target, outcome]
    if outcome == "checked":
        args += ["--security", "0", "--other", "0"]
    subprocess.run(args + list(flags), check=True)
    assert (folder / (target + ".json")).stat().st_mode & 0o777 == 0o640


def sample(at):
    return {"at": at, "state": "ok", "security": 0, "other": 0, "installed": 0, "codes": []}


def once(home):
    stop = Mock()
    stop.is_set.side_effect = [False, True]
    u.run(home, stop)
    stop.wait.assert_called_once()


@pytest.mark.parametrize("profile", ["lxc", "pi", "docker"])
def test_full_path(profile, store, source, monkeypatch):
    if profile == "docker":
        monkeypatch.setenv("PAPERMIND_DOCKER", "1")
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)

    def report():
        response = admin.get("/sicherheit")
        assert response.status_code == 200
        data = response.context
        assert sum(data["counts"].values()) == 12
        assert dict(data["manual"])["patches"] == ""
        assert data["daily_patches"]["state"] == dict(data["rows"])["daily_patches"]
        assert response.text.count('id="daily-patches"') == 1
        assert str(source) not in response.text
        return data["daily_patches"]

    assert admin.put(URL, json=SCHEDULE | {"profile": profile}).status_code == 200
    assert report()["state"] == "unknown"
    keys = u.PROFILES[profile]
    for key in keys:
        assert report()["state"] != "ok"
        publish(source, key)
    assert report()["state"] == "unknown"
    once(store.home)
    result = report()
    assert len(result["parts"]) == len(keys)
    assert result["state"] == "ok" and result["checked"]
    assert u.review(store.home, int(time.time())) == result
    publish(source, keys[-1], "checked", "--security", "3", "--reboot")
    assert report()["state"] == "review"
    once(store.home)
    assert report()["parts"][-1]["security"] == 3
    publish(source, keys[0], "blocked")
    once(store.home)
    assert report()["state"] == "action"
    assert admin.put(URL, json={"profile": "off"}).status_code == 200
    once(store.home)
    assert not (store.home / u.LAST).exists()
    assert "daily_patches" not in dict(admin.get("/sicherheit").context["rows"])


def test_permissions_and_settings(store, source):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    assert TestClient(app).put(URL, json=SCHEDULE).status_code == 401
    admin = login(app, "archiv", ADMIN_PASSWORD)
    assert admin.put(URL, json=SCHEDULE, headers={"X-CSRF": "bad"}).status_code == 403
    for role in ("reader", "editor"):
        user = {"role": role, "login": role, "password": PASSWORD, "active": True, "create": True}
        assert admin.put("/portal/account", json=user).status_code == 200
        assert login(app, role, PASSWORD).put(URL, json=SCHEDULE).status_code == 403
    for invalid in [
        {"profile": "bad"},
        {"clock": "25:00"},
        {"zone": "XX/Bad"},
        {"zone": "../UTC"},
        {"path": "/tmp"},
    ]:
        assert admin.put(URL, json=SCHEDULE | invalid).status_code == 422
    assert not (store.home / u.CONFIG).exists()
    assert admin.put(URL, json=SCHEDULE).status_code == 200
    fresh = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    for lang in i18n.LANGUAGES:
        assert fresh.put("/portal/language", json={"language": lang}).status_code == 200
        page = fresh.get("/sicherheit")
        assert page.context["daily_patches"]["schedule"].model_dump() == SCHEDULE
        if lang != "de":
            assert set(u.MESSAGES.values()) <= set(i18n.catalog(lang))
            assert "Nachweis fehlt" not in page.text


def test_cutoff_and_restart(tmp_path, source):
    tz = ZoneInfo("Europe/Paris")
    now = int(datetime(2027, 1, 3, 8, 40, tzinfo=tz).timestamp())
    u.save(tmp_path, u.Schedule(**SCHEDULE))
    file = source / "status.json"

    def put(at):
        file.write_text(json.dumps({"at": at, "host": sample(at), "guest": sample(at)}))

    put(now - 86400)
    assert u.review(tmp_path, now - 1, automatic=True)["state"] == "ok"
    assert u.review(tmp_path, now)["state"] == "unknown"
    put(now)
    assert u.review(tmp_path, now, automatic=True)["state"] == "ok"
    last = (tmp_path / u.LAST).read_bytes()
    assert u.review(tmp_path, now + 180, automatic=True)["state"] == "ok"
    assert (tmp_path / u.LAST).read_bytes() == last
    put(now + 3600)
    assert u.review(tmp_path, now)["state"] == "unknown"
    assert u.review(tmp_path, now + 3 * 86400, automatic=True)["state"] == "unknown"
    file.write_text(json.dumps({"at": now, "host": sample(now)}))
    assert u.review(tmp_path, now, automatic=True)["state"] == "unknown"


@pytest.mark.parametrize("date", [(2027, 3, 28), (2027, 10, 31)])
def test_dst(tmp_path, source, date):
    tz = ZoneInfo("Europe/Paris")
    start = int(datetime(*date, 2, 30, tzinfo=tz, fold=0).timestamp())
    u.save(tmp_path, u.Schedule(profile="pi", zone=tz.key, clock="02:30"))
    (source / "host.json").write_text(json.dumps(sample(start - 86400)))
    assert u.review(tmp_path, start - 1, automatic=True)["state"] == "ok"
    assert u.review(tmp_path, start, automatic=True)["state"] == "unknown"
    (source / "host.json").write_text(json.dumps(sample(start)))
    assert u.review(tmp_path, start, automatic=True)["state"] == "ok"
    assert (
        u.review(tmp_path, start + 3600, automatic=True)["checked"]
        == u.review(tmp_path, start)["checked"]
    )


def test_invalid_reports(source, tmp_path):
    now = int(time.time())
    u.save(tmp_path, u.Schedule(profile="pi"))
    f = source / "host.json"

    def invalid():
        data = u.review(tmp_path, now, automatic=True)
        assert data["state"] == "unknown" and "NEVER-RENDER" not in str(data)

    for changes in [
        {"other": 1},
        {"at": False},
        {"at": 0},
        {"at": now + 1},
        {"codes": ["unknown"]},
        {"state": "unknown", "codes": ["NEVER-RENDER"]},
        {"security": -1},
        {"x": "NEVER-RENDER"},
    ]:
        f.write_text(json.dumps(sample(now) | changes))
        invalid()
    for raw in [b"{}", b"[]", b"{", b'{"a":1,"a":2}', b"[" * 1500, b"x" * 8193, b"\xff"]:
        f.write_bytes(raw)
        invalid()
    f.write_text(json.dumps(sample(now)))
    f.chmod(0o666)
    invalid()
    f.rename(source / "other")
    f.symlink_to(source / "other")
    invalid()
    f.unlink()
    os.mkfifo(f)
    invalid()
    (tmp_path / u.CONFIG).write_text("{}invalid")
    assert u.review(tmp_path, now)["message"] == u.MESSAGES["config"]


def test_untrusted_directory(tmp_path, source, monkeypatch):
    u.save(tmp_path, u.Schedule(profile="pi"))
    now = int(time.time())
    (source / "host.json").write_text(json.dumps(sample(now)))
    assert u.review(tmp_path, now, automatic=True)["state"] == "ok"
    link = tmp_path / "link"
    link.symlink_to(source, target_is_directory=True)
    monkeypatch.setenv("PAPERMIND_REVIEW_DIR", str(link))
    assert u.review(tmp_path, now, automatic=True)["state"] == "unknown"
    monkeypatch.setenv("PAPERMIND_REVIEW_DIR", str(source))
    source.chmod(0o777)
    assert u.review(tmp_path, now, automatic=True)["state"] == "unknown"


def test_invalid_combined_report_cannot_fall_back(tmp_path, source):
    u.save(tmp_path, u.Schedule(**SCHEDULE))
    now = int(time.time())
    for key in ("host", "guest"):
        (source / (key + ".json")).write_text(json.dumps(sample(now)))
    assert u.review(tmp_path, now, automatic=True)["state"] == "ok"
    (source / "status.json").write_text("invalid")
    assert u.review(tmp_path, now, automatic=True)["state"] == "unknown"


def test_lifespan_starts_review(store, source, monkeypatch):
    import threading

    from archiv import web

    monkeypatch.setattr(web, "worker", Mock())
    monkeypatch.setattr(web.Inbox, "run", Mock())
    monkeypatch.setattr(web.Assistant, "run", Mock())
    started = threading.Event()
    real = u.review

    def track(*args, **kwargs):
        result = real(*args, **kwargs)
        if kwargs.get("automatic"):
            started.set()
        return result

    monkeypatch.setattr(u, "review", track)
    u.save(store.home, u.Schedule(profile="pi"))
    publish(source, "host")
    with TestClient(make_app(store)):
        assert started.wait(3)
        assert json.loads((store.home / u.LAST).read_text())["state"] == "ok"
