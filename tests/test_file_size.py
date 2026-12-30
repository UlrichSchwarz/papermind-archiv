import io
import json
import os
import unicodedata

import pytest
from test_archive import add, document
from test_inbox import STATUS, clock  # noqa: F401
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import copies, scanner
from archiv.contracts import FileSize
from archiv.inbox import Inbox
from archiv.scanner import PROBLEMS, scanner_bridge, scanner_control
from archiv.web import make_app, set_password


def owner(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    return app, login(app, "archiv", ADMIN_PASSWORD)


def allow(store, megabytes):
    with store.connect(True) as db:
        copies.put(db, "file_size", FileSize(megabytes=megabytes).model_dump_json())


def test_setting(store):
    app, admin = owner(store)
    url = "/portal/file-size"
    assert 'name="megabytes" min="50" max="500" step="1" required value="100"' in (
        admin.get("/portal").text
    )
    for bad in (49, 501, "200", 120.5, True, None):
        assert admin.put(url, json={"megabytes": bad}).status_code == 422
    for _ in range(2):
        assert admin.put(url, json={"megabytes": 400}).json() == {"megabytes": 400}
    assert store.limit().bytes == 400 * 1024**2
    assert admin.get("/api/catalog").json()["file_limit"] == 400
    with store.connect() as db:
        rows = db.execute("SELECT detail FROM events WHERE action='Größenlimit geändert'")
        assert [r[0] for r in rows] == ["400 MB"]
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    assert reader.put(url, json={"megabytes": 200}).status_code == 403
    assert 'id="sizeForm"' not in reader.get("/portal").text


def test_copy_of_the_settings(store):
    allow(store, 300)
    with store.connect(True) as db:
        saved = copies.collect(db)
        copies.put(db, "file_size", '{"megabytes":200}')
        # A copy from an earlier version says nothing about the limit.
        old = json.loads(saved.model_dump_json())
        del old["file_size"]
        copies.restore(db, copies.parse(json.dumps(old)), "alt")
        assert FileSize.load(db).megabytes == 200
        copies.restore(db, saved, "neu")
        assert FileSize.load(db).megabytes == 300


def test_empty_and_large_are_told_apart(store):
    _, admin = owner(store)
    allow(store, 50)
    url = "/api/documents"
    empty = admin.post(url, files={"file": ("a.pdf", b"")})
    assert empty.status_code == 400 and "keinen Inhalt" in empty.json()["detail"]
    for size in (50 * 1024**2 + 1, 53 * 1024**2):
        large = admin.post(url, files={"file": ("a.txt", b"x" * size)})
        assert large.status_code in (400, 413)
        assert "größer als 50 MB" in large.json()["detail"]
    assert admin.post(url, files={"file": ("a.txt", b"x" * (50 * 1024**2))}).is_success


def test_waiting_file_is_taken_after_the_limit_was_raised(store, clock, monkeypatch):  # noqa: F811
    allow(store, 50)
    inbox = Inbox(store)
    inbox.poll()
    folder = store.home / "scannereingang"
    data = document()
    # Whatever follows the end of a PDF is ignored.
    (folder / "gross.pdf").write_bytes(data + b"\n" * (51 * 1024**2))
    (folder / "leer.pdf").touch()
    inbox.poll()
    clock[0] += 120
    assert len(inbox.poll()) == 2
    _, admin = owner(store)
    problems = {p["name"]: p for p in admin.get("/api/catalog").json()["problems"]}
    assert "größer als 50 MB" in problems["gross.pdf"]["help"]
    assert "keinen Inhalt" in problems["leer.pdf"]["help"]
    assert all("liegt weiterhin" in p["help"] for p in problems.values())
    assert inbox.poll() == []
    monkeypatch.setattr(scanner, "sandbox", lambda *a, **k: None)
    allow(store, 60)
    inbox.limit_changed()
    assert inbox.wake.is_set()
    assert [doc for doc, _ in inbox.poll()] == [1]
    assert [p["name"] for p in PROBLEMS[store.home.resolve()]] == ["leer.pdf"]


def test_distributor(store, monkeypatch, capsys):
    allow(store, 250)
    monkeypatch.setenv("ARCHIV_HOME", str(store.home))

    def exchange(**more):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(STATUS | more)))
        scanner_bridge()
        return json.loads(capsys.readouterr().out)

    assert exchange() is None
    assert exchange(limits=True) == {"pending": None, "limit": 250 * 1024**2}
    rows = [{"name": r + ".pdf", "reason": r} for r in ("empty", "large", "size", "neu")]
    scanner_control(store.home, status=STATUS | {"waiting": rows})
    found = {p["name"]: p for p in scanner.waiting_scans(store.home, store.limit())}
    assert "keinen Inhalt" in found["empty.pdf"]["help"]
    assert "bis 250 MB" in found["large.pdf"]["help"]
    assert "Leer oder größer" in found["size.pdf"]["reason"]
    # An unknown reason must not hide the other files.
    assert "nicht übernehmen" in found["neu.pdf"]["help"]


def test_file_names_of_a_folder(store):
    app, admin = owner(store)
    data = document()
    doc = add(store, data, "Prüfung Mai.pdf")["id"]
    url = "/api/documents/names"
    names = [unicodedata.normalize("NFD", "prüfung mai.PDF"), "anders.pdf"]
    same, other = admin.post(url, json={"names": names}).json()["matches"]
    assert other == [] and [d["id"] for d in same] == [doc]
    assert same[0]["size"] == len(data) and not same[0]["trash"] and same[0]["preview"]
    with store.connect(True) as db:
        db.execute("INSERT INTO trash(doc) VALUES (?)", (doc,))
    assert admin.post(url, json={"names": names}).json()["matches"][0][0]["trash"]
    assert admin.post(url, json={"names": []}).status_code == 422
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    assert login(app, "leser", PASSWORD).post(url, json={"names": names}).status_code == 403


@pytest.mark.parametrize("size", [0, 101])
def test_command_line_scan_names_the_reason(store, size):
    folder = store.home / "testeingang"
    folder.mkdir()
    path = folder / "a.pdf"
    with path.open("wb") as f:
        f.truncate(size * 1024**2)
    os.utime(path, (1, 1))
    [(doc, message)] = scanner.scan(store, folder, test_directory=True)
    assert doc is None and message == ("Datei größer als 100 MB." if size else "Leere Datei.")
