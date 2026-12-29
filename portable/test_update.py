import base64
import io
import json
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from portable import update

SHA = "a" * 40


@pytest.fixture
def github(monkeypatch):
    """Answers of a finished release 0.18.0."""
    run = {"app": {"id": update.ACTIONS}, "conclusion": "success"}
    answers = {
        "": {"id": update.REPO_ID, "default_branch": "main"},
        "/contents/archiv/templates/version.html?ref=main": {
            "content": base64.b64encode(b"0.18.0\n").decode()
        },
        "/releases/latest": {"tag_name": "v0.18.0"},
        "/git/matching-refs/tags/v0.18.0": [{"ref": "refs/tags/v0.18.0"}],
        "/commits/tags/v0.18.0": {"sha": SHA},
        f"/compare/{SHA}...main?per_page=1": {"status": "identical"},
        f"/contents/archiv/templates/version.html?ref={SHA}": {
            "content": base64.b64encode(b"0.18.0\n").decode()
        },
        f"/commits/{SHA}/check-runs?per_page=100": {
            "check_runs": [run | {"name": name} for name in update.CHECKS]
        },
    }
    monkeypatch.setattr(update, "api", answers.__getitem__)
    return answers


def test_only_finished_releases(github):
    assert update.newest("0.17.9") == ("0.18.0", SHA)
    assert update.newest("0.18.0") is None
    assert update.newest("0.19.0") is None
    github["/releases/latest"] = {"tag_name": "v0.19.0"}
    with pytest.raises(update.Pending, match=r"0\.19\.0 .* enthält aber noch Version 0\.18\.0"):
        update.newest("0.18.0")
    runs = github[f"/commits/{SHA}/check-runs?per_page=100"]["check_runs"]
    for change, reason in (
        ({"conclusion": "failure"}, "fehlgeschlagen"),
        ({"conclusion": None}, "laufen"),
        ({"conclusion": "success", "app": {"id": 1}}, "laufen"),
    ):
        runs[0].update(change)
        with pytest.raises(update.Pending, match=reason):
            update.newest("0.17.0")


@pytest.mark.parametrize(
    ("path", "answer", "reason"),
    [
        (
            "/git/matching-refs/tags/v0.18.0",
            [{"ref": "refs/tags/v0.18.01"}],
            "noch nicht veröffentlicht",
        ),
        (f"/compare/{SHA}...main?per_page=1", {"status": "diverged"}, "Hauptzweig"),
        (
            f"/contents/archiv/templates/version.html?ref={SHA}",
            {"content": base64.b64encode(b"0.17.5\n").decode()},
            "andere Version",
        ),
    ],
)
def test_reason_for_waiting(github, monkeypatch, server, path, answer, reason):
    github[path] = answer
    with pytest.raises(update.Pending, match=reason):
        update.newest("0.17.0")
    assert update.search()[1] is None
    assert reason in update.load()["pending"] and update.load()["latest"] == "0.17.0"
    github[path] = {}
    monkeypatch.setattr(update, "newest", lambda _: None)
    update.search()
    assert update.load()["pending"] == ""


def test_other_repository(github):
    github[""] = {"id": 1, "default_branch": "main"}
    with pytest.raises(update.Stop):
        update.newest("0.17.0")


def package(*entries):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, kind in entries:
            info = tarfile.TarInfo("oben/" + name)
            info.type = kind
            info.linkname = "/etc/passwd"
            info.size = 4 if kind == tarfile.REGTYPE else 0
            tar.addfile(info, io.BytesIO(b"text"))
    return buffer.getvalue()


def test_download(monkeypatch, tmp_path):
    data = package(("archiv/a.py", tarfile.REGTYPE), ("bilder/b.png", tarfile.REGTYPE))
    monkeypatch.setattr(update, "fetch", lambda *_: data)
    source = update.download(SHA, tmp_path)
    assert [p.name for p in source.rglob("*") if p.is_file()] == ["a.py"]


@pytest.mark.parametrize(
    "entry", [("archiv/a.py", tarfile.SYMTYPE), ("archiv/../../a.py", tarfile.REGTYPE)]
)
def test_download_stays_inside(monkeypatch, tmp_path, entry):
    monkeypatch.setattr(update, "fetch", lambda *_: package(entry))
    with pytest.raises(update.Stop):
        update.download(SHA, tmp_path)
    assert not (tmp_path / "a.py").exists()


def release(folder, v):
    (folder / "archiv/templates").mkdir(parents=True)
    (folder / "portable").mkdir()
    (folder / "archiv/templates/version.html").write_text(v + "\n")
    (folder / "pyproject.toml").write_text(f'[project]\nversion = "{v}"\n')
    for name in (update.SERVICE, "papermind-mail.service"):
        (folder / "portable" / name).write_text(f"{name} {v}")
    return folder


@pytest.fixture
def server(monkeypatch, tmp_path):
    """An installed 0.17.0 without systemd and without other users."""
    for name in ("APP", "OLD", "UNITS", "STATE"):
        monkeypatch.setattr(update, name, tmp_path / name.lower())
    monkeypatch.setattr(update, "KEEP", update.STATE / "vorher")
    monkeypatch.setattr(update, "MARK", update.KEEP / "transaction")
    monkeypatch.setattr(update, "DB", tmp_path / "archiv.sqlite")
    update.STATE.mkdir()
    update.UNITS.mkdir()
    release(update.APP, "0.17.0")
    update.DB.write_bytes(b"0.17.0")
    (update.UNITS / update.SERVICE).write_text(update.SERVICE + " 0.17.0")
    (update.UNITS / "papermind-mail.service").write_text("von Hand")
    calls = []
    monkeypatch.setattr(update, "call", lambda *args, **_: calls.append(args) or b"")
    monkeypatch.setattr(update, "active", lambda unit: unit == update.MAIL)
    monkeypatch.setattr(update.signal, "signal", lambda *_: None)
    monkeypatch.setattr(update.time, "sleep", lambda _: None)

    def database(action, source=None, target=None):
        if action == "read":
            target.write(update.DB.read_bytes())
        elif action == "write":
            update.DB.write_bytes(source.read())
            return update.digest(update.DB).encode()
        return b"0"

    monkeypatch.setattr(update, "database", database)
    return calls


def test_switch(server, monkeypatch, tmp_path):
    monkeypatch.setattr(update, "healthy", lambda _: True)
    assert update.switch(release(tmp_path / "neu", "0.18.0"), "0.18.0") == [
        "papermind-mail.service"
    ]
    assert update.version(update.APP) == "0.18.0"
    assert update.version(update.OLD) == "0.17.0"
    assert (update.UNITS / update.SERVICE).read_text().endswith("0.18.0")
    assert (update.UNITS / "papermind-mail.service").read_text() == "von Hand"
    assert (update.KEEP / "archiv.sqlite").read_bytes() == b"0.17.0"
    assert not update.MARK.exists()
    assert server[-1] == ("systemctl", "start", update.SERVICE, update.MAIL)


def broken(v):
    """The new version changes the database and then fails. The former one works."""
    if update.version(update.APP) == "0.18.0":
        update.DB.write_bytes(b"umgebaut")
        (update.UNITS / "papermind-neu.timer").write_text("neu")
    return v == "0.17.0"


def test_rollback(server, monkeypatch, tmp_path):
    monkeypatch.setattr(update, "healthy", broken)
    with pytest.raises(update.RolledBack) as stopped:
        update.switch(release(tmp_path / "neu", "0.18.0"), "0.18.0")
    assert stopped.value.args == (True,)
    assert_former()
    assert server[-1] == ("systemctl", "start", update.SERVICE, update.MAIL)


def assert_former():
    assert update.version(update.APP) == "0.17.0"
    assert update.DB.read_bytes() == b"0.17.0"
    assert sorted(p.name for p in update.UNITS.iterdir()) == [
        "papermind-mail.service",
        "papermind.service",
    ]
    assert (update.UNITS / update.SERVICE).read_text().endswith("0.17.0")
    assert not update.MARK.exists()


def test_recovery_after_power_failure(server, monkeypatch, tmp_path):
    restore = update.restore

    def fail():
        raise OSError

    monkeypatch.setattr(update, "healthy", broken)
    monkeypatch.setattr(update, "restore", fail)
    with pytest.raises(OSError):
        update.switch(release(tmp_path / "neu", "0.18.0"), "0.18.0")
    assert update.MARK.exists()
    # Without a complete reset nothing may start on the changed database.
    assert server[-1] != ("systemctl", "start", update.SERVICE, update.MAIL)
    monkeypatch.setattr(update, "restore", restore)
    update.recover()
    assert_former()
    assert update.load()["history"][0]["state"] == "rolled-back"
    update.recover()
    assert_former()


def test_damaged_database_stops_before_the_switch(server, monkeypatch, tmp_path):
    def database(action, **_):
        if action == "read":
            raise subprocess.CalledProcessError(1, "")
        return b"0"

    monkeypatch.setattr(update, "database", database)
    with pytest.raises(update.Stop):
        update.switch(release(tmp_path / "neu", "0.18.0"), "0.18.0")
    assert_former()
    assert server[-1] == ("systemctl", "start", update.SERVICE, update.MAIL)


def test_request_is_only_a_wish(server):
    folder = update.STATE / "request"
    folder.mkdir()
    victim = update.STATE / "wichtig"
    victim.write_text("bleibt")
    (folder / "install").symlink_to(victim)
    (folder / "check").mkdir()
    (folder / "fremd").touch()
    assert update.requested() == {"install", "check"}
    assert [p.name for p in folder.iterdir()] == ["fremd"]
    assert victim.read_text() == "bleibt"


def test_waiting_for_documents_is_visible(server, monkeypatch):
    left = [b"1", b"1", b"0"]
    states = []
    monkeypatch.setattr(update, "active", lambda unit: unit == update.SERVICE)
    monkeypatch.setattr(update, "database", lambda action, **_: left.pop(0))
    monkeypatch.setattr(update, "progress", lambda v, state: states.append((v, state)))
    update.quiet("0.18.0")
    assert states == [("0.18.0", "waiting-idle")] and not left


@pytest.mark.parametrize("state", ["preflight", "waiting-idle"])
def test_unfinished_preparation_is_reported(server, state):
    update.progress("0.18.0", state)
    update.recover()
    assert update.load()["history"][0]["state"] == "stopped"


def test_dashboard(monkeypatch, tmp_path):
    from archiv import dashboard

    assert dashboard.updates(tmp_path) is None
    with pytest.raises(ValueError):
        dashboard.request_update("install", tmp_path)
    (tmp_path / "request").mkdir()
    status = {"installed": "0.17.0", "latest": "0.18.0", "checked": 5, "history": [], "x": "y"}
    (tmp_path / "status.json").write_text(json.dumps(status))
    assert not dashboard.updates(tmp_path)["requested"]
    for age, busy in ((0, True), (400, False)):
        searching = int(time.time()) - age
        (tmp_path / "status.json").write_text(json.dumps(status | {"searching": searching}))
        assert dashboard.updates(tmp_path)["requested"] is busy
    dashboard.request_update("install", tmp_path)
    report = dashboard.updates(tmp_path)
    assert report["requested"] and report["latest"] == "0.18.0" and "x" not in report
    (tmp_path / "status.json").write_text(json.dumps(status | {"latest": "<b>"}))
    assert dashboard.updates(tmp_path) is None


def test_every_unit_is_part_of_the_release():
    folder = Path(update.__file__).parent
    for name in (*update.OWN, update.SERVICE, update.MAIL, "papermind-update.service"):
        assert (folder / name).is_file()
