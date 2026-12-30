import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from test_archive import add, document

from archiv import inbox as module
from archiv.inbox import DENIED, MISSING, Inbox
from archiv.scanner import PROBLEMS, scanner_control
from archiv.web import make_app, set_password

STATUS = {"roots": ["Scan"], "revision": "r", "active": ["Scan", ""], "receipt": "", "result": ""}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    yield now
    PROBLEMS.clear()


def test_standard_folder_collects_finished_files(store, clock):
    inbox = Inbox(store)
    assert inbox.poll() == []
    folder = store.home / "scannereingang"
    assert folder.stat().st_mode & 0o777 == 0o700 and inbox.report()["available"]
    scan = folder / "Scan.PDF"
    scan.write_bytes(document())
    # The clock of the storage does not matter, neither slow nor fast.
    os.utime(scan, (time.time() - 9999,) * 2)
    (folder / "foto.jpg").write_bytes(b"x")
    (folder / "alt").mkdir()
    (folder / "alt/tief.pdf").write_bytes(document())
    assert inbox.poll() == []
    clock[0] += 60
    scan.write_bytes(document("Noch eine Seite"))
    os.utime(scan, (time.time() + 9999,) * 2)
    assert inbox.poll() == []
    clock[0] += 119
    assert inbox.poll() == [] and scan.exists()
    clock[0] += 1
    assert [doc for doc, _ in inbox.poll()] == [1]
    assert sorted(p.name for p in folder.iterdir()) == ["alt", "foto.jpg"]
    with store.connect() as db:
        source = db.execute("SELECT source FROM imports").fetchone()[0]
    assert source == str(scan)
    assert inbox.report()["count"] == 0


def test_bad_file_stays_and_is_reported_until_removed(store, clock):
    inbox = Inbox(store)
    inbox.poll()
    bad = store.home / "scannereingang/kaputt.pdf"
    bad.write_bytes(b"defekt")
    inbox.poll()
    clock[0] += 120
    assert inbox.poll()[0][0] is None and bad.exists()
    assert [p["name"] for p in PROBLEMS[store.home.resolve()]] == ["kaputt.pdf"]
    clock[0] += 60
    assert inbox.poll() == [] and PROBLEMS[store.home.resolve()]
    clock[0] += 900
    assert len(inbox.poll()) == 1
    clock[0] += 900
    assert inbox.poll() == []  # The pause grows.
    bad.unlink()
    inbox.poll()
    assert PROBLEMS[store.home.resolve()] == []
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM imports").fetchone()


def test_own_folder(store, clock, tmp_path):
    inbox = Inbox(store)
    folder = tmp_path / "scans"
    for value, reason in (
        ("scans", "ganzen Pfad"),
        (str(folder), MISSING),
        ("/", "Archiv selbst"),
        (str(store.home / "originale"), "Archiv selbst"),
        (str(store.home.parent), "Archiv selbst"),
        (str(store.db), "kein Ordner"),
    ):
        with pytest.raises(ValueError, match=reason):
            inbox.choose(value, True)
    assert not inbox.report()["custom"]
    folder.mkdir()
    (folder / "a.pdf").write_bytes(document())
    link = tmp_path / "link"
    link.symlink_to(folder)
    assert inbox.choose(str(link), False) == {"path": str(folder), "count": 1}
    assert not inbox.report()["custom"] and os.listdir(folder) == ["a.pdf"]
    inbox.choose(str(link), True)
    # A new start reads the choice again.
    inbox = Inbox(store)
    assert inbox.report()["path"] == str(folder)
    inbox.poll()
    clock[0] += 120
    assert inbox.poll()[0][0] == 1 and os.listdir(folder) == []
    # The storage is gone: say so, and never fall back to another folder.
    folder.rename(tmp_path / "weg")
    assert inbox.poll() == [] and not inbox.report()["available"]
    assert "nicht abgeholt" in PROBLEMS[store.home.resolve()][0]["help"]
    inbox.choose("", True)
    assert not inbox.report()["custom"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf alles")
def test_folder_without_write_access(store, tmp_path):
    folder = tmp_path / "scans"
    folder.mkdir(mode=0o500)
    with pytest.raises(ValueError, match=DENIED[:30]):
        Inbox(store).choose(str(folder), True)


def test_distributor_keeps_control(store, clock, tmp_path):
    add(store)
    scanner_control(store.home, status=STATUS)
    before = (store.home / "scanner-control.json").read_bytes()
    folder = store.home / "scannereingang"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(document("Anderer Beleg"))
    inbox = Inbox(store)
    for _ in range(3):
        assert inbox.poll() == []
        clock[0] += 200
    assert (folder / "a.pdf").exists() and not PROBLEMS
    with pytest.raises(ValueError, match="Scannerverteiler"):
        inbox.choose(str(tmp_path), True)
    assert (store.home / "scanner-control.json").read_bytes() == before
    assert not (store.home / "scanner-inbox.json").exists()


def test_settings(store, clock, tmp_path):
    password = "nur-fuer-diesen-test"
    set_password(store, password)
    with TestClient(make_app(store, False), base_url="http://127.0.0.1:8741") as client:
        url = "/portal/scanner/folder"
        assert client.put(url, json={}).status_code == 401
        page = client.post("/login", data={"username": "archiv", "password": password}).text
        client.headers["X-CSRF"] = page.split('name="csrf" content="')[1].split('"')[0]
        state = client.get("/portal/scanner").json()["inbox"]
        assert state["path"] == state["standard"] and not state["custom"]
        assert client.put(url, json={"path": "/gibt/es/nicht"}).json()["detail"] == MISSING
        assert client.put(url, json={"path": str(tmp_path), "apply": True}).status_code == 400
        folder = tmp_path / "scans"
        folder.mkdir()
        found = client.put(url, json={"path": f" {folder} ", "apply": True}).json()
        assert found == {"path": str(folder), "count": 0}
        assert client.get("/portal/scanner").json()["inbox"]["custom"]
        assert "Scanner verbinden" in client.get("/anleitung/scanner").text
        PROBLEMS[store.home.resolve()] = [{"name": "a.pdf", "reason": "Datei größer als 100 MB."}]
        problem = client.get("/api/catalog").json()["problems"][0]
        assert "100 MB" in problem["help"] and "liegt weiterhin" in problem["help"]
        assert client.get("/api/dashboard").json()["stats"]["import_errors"] == 1
        scanner_control(store.home, status=STATUS)
        assert "inbox" not in client.get("/portal/scanner").json()
        assert client.put(url, json={}).status_code == 400
    assert json.loads((store.home / "scanner-inbox.json").read_bytes()) == {"path": str(folder)}
