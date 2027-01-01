import base64
import os
import secrets
import shutil
import sqlite3
import time
from io import BytesIO

import pymupdf
import pytest
from starlette.testclient import TestClient
from test_backup import keys as age_keys  # noqa: F401
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import checks, history, twins, vault
from archiv.core import Archive, change_description, change_summary, event, label, update_meta
from archiv.processing import process_one
from archiv.transfer import backup, restore, verify
from archiv.web import make_app, set_password

WORD = "Geheimniskrämerei"
OTHER = "Nachbarschaftshilfe"


def b64(size):
    return base64.b64encode(secrets.token_bytes(size)).decode()


def lock(revision=0):
    keys = {"format": 1, "rounds": 1_000_000, "salt": b64(16)}
    return {"revision": revision, "keys": keys | {"password": b64(60), "recovery": b64(60)}}


@pytest.fixture
def admin(store):
    set_password(store, ADMIN_PASSWORD)
    c = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    c.store = store
    return c


@pytest.fixture
def ready(admin):
    assert admin.put("/api/vault", json=lock()).status_code == 200
    return admin


def put(c, entry, *sizes, revision=0, keep=None):
    files = dict(keep or {})
    for size in sizes:
        name = secrets.token_hex(16)
        data = secrets.token_bytes(size)
        for at in range(0, size, vault.PIECE):
            r = c.put(f"/api/vault/files/{name}?offset={at}", content=data[at : at + vault.PIECE])
            assert r.status_code == 200, r.text
        files[name] = size
        c.last = data
    r = c.put(
        f"/api/vault/entries/{entry}", json={"revision": revision, "body": b64(50), "files": files}
    )
    return r, files


def pdf(text):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), text)
        return doc.tobytes()


def add(store, text, name="brief.pdf"):
    doc, _ = store.ingest(BytesIO(pdf(text)), name)
    while process_one(store):
        pass
    return doc


def test_only_the_owner_reaches_the_vault(store, admin):
    app = admin.app
    data = {"login": "leser", "role": "editor", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    for url in ("/tresor", "/api/vault", "/api/vault/files/" + "a" * 32):
        assert reader.get(url).status_code == 403
        assert TestClient(app).get(url, follow_redirects=False).status_code in (303, 401)
    assert reader.put("/api/vault", json=lock()).status_code == 403
    assert reader.post("/api/vault/erase", json={}).status_code == 403
    page = admin.get("/tresor")
    assert page.status_code == 200
    assert "img-src 'self' blob:" in page.headers["content-security-policy"]
    assert "blob:" not in admin.get("/").headers["content-security-policy"]


def test_keys(admin):
    assert admin.get("/api/vault").json()["keys"] is None
    assert put(admin, "a" * 32)[0].status_code == 400
    weak = lock()
    weak["keys"]["rounds"] = 1000
    assert admin.put("/api/vault", json=weak).status_code == 422
    first = lock()
    assert admin.put("/api/vault", json=first).json() == {"revision": 1}
    # A second window must not replace the key, or everything inside is lost.
    assert admin.put("/api/vault", json=lock()).status_code == 400
    assert admin.get("/api/vault").json()["keys"] == first["keys"]
    assert admin.put("/api/vault", json=lock(1)).json() == {"revision": 2}


def test_entries(ready):
    store, entry = ready.store, secrets.token_hex(16)
    size = vault.PIECE + 100
    r, files = put(ready, entry, size, 40)
    assert r.json() == {"revision": 1}
    big, small = files
    got = ready.get(f"/api/vault/files/{small}")
    assert got.content == ready.last
    paths = sorted((store.home / "tresor").iterdir())
    assert [p.suffix for p in paths] == [".bin", ".bin"]
    assert all(p.stat().st_mode & 0o077 == 0 for p in paths)

    # An outdated window changes nothing.
    assert put(ready, entry, keep=files)[0].status_code == 400
    r, _ = put(ready, entry, revision=1, keep={small: 40})
    assert r.json() == {"revision": 2}
    assert ready.get(f"/api/vault/files/{big}").status_code == 404
    assert [p.stem for p in (store.home / "tresor").iterdir()] == [small]

    url = f"/api/vault/entries/{entry}?revision="
    assert ready.delete(url + "1").status_code == 400
    assert ready.delete(url + "2").status_code == 200
    assert not list((store.home / "tresor").iterdir())
    assert ready.get("/api/vault").json()["entries"] == []


def test_broken_uploads(ready):
    name, entry = secrets.token_hex(16), secrets.token_hex(16)
    url = f"/api/vault/files/{name}?offset="
    piece = secrets.token_bytes(vault.PIECE)
    assert ready.put(url + str(vault.PIECE), content=piece).status_code == 400
    for _ in range(2):
        # Sent again after a lost answer
        assert ready.put(url + "0", content=piece).status_code == 200
    assert ready.put(url + str(vault.PIECE), content=b"end").status_code == 200
    body = {"revision": 0, "body": b64(50), "files": {name: 5}}
    assert ready.put(f"/api/vault/entries/{entry}", json=body).status_code == 400
    assert ready.get("/api/vault").json()["entries"] == []
    for bad in ("../../archiv", "x" * 32, "A" * 32, "a" * 31):
        assert ready.put(f"/api/vault/files/{bad}?offset=0", content=b"x").status_code == 404
    assert ready.put(url + "0", content=piece + b"x").status_code == 400

    store = ready.store
    left = store.home / "tresor" / f"{name}.part"
    vault.sweep(store)
    assert left.exists()
    os.utime(left, (time.time() - 2 * vault.DAY,) * 2)
    vault.sweep(store)
    assert not left.exists()


def fill(store, doc):
    """Something about this document in every place that can hold it."""
    with store.connect(True) as db:
        meta = {"title": WORD, "party": WORD + " GmbH", "kind": "Vertrag", "tags": [WORD]}
        before = history.state(db, doc)
        update_meta(db, doc, meta, "Manuell")
        history.note(db, doc, event(db, doc, "Bearbeitet", "filed", "Nutzer"), before)
        change_summary(db, doc, WORD, "Manuell")
        change_description(db, doc, WORD, "Manuell")
        db.execute("INSERT INTO legacy_text VALUES (?,?)", (doc, WORD))
        db.execute("INSERT INTO settings VALUES (?,?)", (f"rotation:{doc}:1:preview-1", "90"))
        db.execute("INSERT INTO trash(doc) VALUES (?)", (doc,))
        db.execute("INSERT INTO digests(doc,state,asked,body) VALUES (?,'done',1,?)", (doc, WORD))
        db.execute("INSERT INTO ai_requests VALUES (?)", (doc,))
        db.execute("INSERT INTO scan_docs(doc,todo) VALUES (?,'[]')", (doc,))


def move(c, docs, entry=None):
    if not entry:
        entry = secrets.token_hex(16)
        assert put(c, entry, 40)[0].status_code == 200
    items = c.post("/api/vault/documents", json={"ids": docs}).json()["items"]
    revisions = {i["id"]: i["revision"] for i in items}
    return c.post("/api/vault/erase", json={"entry": entry, "revisions": revisions})


def rows(db, doc):
    """Every table with a column for the document, also one that is added later."""
    found = set()
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        if "_fts_" in table:
            continue
        names = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        column = "doc" if "doc" in names else "id" if table == "documents" else None
        if table in ("summaries_fts", "photos_fts"):
            column = "rowid"
        if column and db.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (doc,)).fetchone():
            found.add(table)
    return found


def test_moved_document_leaves_nothing_behind(ready):
    store = ready.store
    kept = add(store, OTHER * 3)
    doc = add(store, f"{WORD} {WORD}", WORD + ".pdf")
    fill(store, doc)
    with store.connect() as db:
        assert len(rows(db, doc)) > 12
    item = ready.post("/api/vault/documents", json={"ids": [doc]}).json()["items"][0]
    assert item["previews"] == ["preview-1"] and item["summary"] == WORD and not item["busy"]

    assert move(ready, [doc]).json() == {"erased": 1}
    with store.connect() as db:
        # The events are a signed chain and name no content.
        assert rows(db, doc) == {"events", "erased"}
        assert not db.execute("SELECT 1 FROM labels WHERE name LIKE ?", (WORD + "%",)).fetchone()
        assert db.execute("SELECT 1 FROM labels WHERE name='Vertrag'").fetchone()
    for path in store.home.rglob("*"):
        assert WORD not in path.name
        if path.is_file():
            data = path.read_bytes()
            for word in (WORD, WORD.casefold(), "geheimniskramerei"):
                assert word.encode() not in data, path
    assert not (store.home / "ableitungen" / str(doc)).exists()
    assert ready.get(f"/api/documents/{doc}").status_code == 404
    found = ready.get("/api/documents", params={"q": OTHER * 3}).json()["items"]
    assert [d["id"] for d in found] == [kept]
    assert ready.get("/api/dashboard").status_code == 200
    assert ready.get("/api/twins").status_code == 200
    assert verify(store.home) == 1

    # The number stays taken, so that no old link or right opens another document.
    store.reconcile()
    assert add(store, "Neu") == doc + 1


def test_nothing_is_deleted_if_something_does_not_fit(ready):
    store = ready.store
    a, b = add(store, "Erstes"), add(store, "Zweites")
    assert move(ready, [a], "b" * 32).status_code == 400
    entry = secrets.token_hex(16)
    put(ready, entry, 40)
    revisions = {a: 999, b: 999}
    r = ready.post("/api/vault/erase", json={"entry": entry, "revisions": revisions})
    assert r.status_code == 400
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued' WHERE doc=?", (b,))
    assert move(ready, [a, b], entry).status_code == 400
    assert verify(store.home) == 2


def test_interrupted_deletion_is_finished(ready, monkeypatch):
    store = ready.store
    doc, entry = add(store, WORD), "e" * 32
    put(ready, entry, 40)
    with monkeypatch.context() as m:
        m.setattr(vault, "unlink", lambda *a: (_ for _ in ()).throw(OSError("Abbruch")))
        with pytest.raises(OSError):
            move(ready, [doc], entry)
    assert list((store.home / "originale").iterdir())
    store.reconcile()
    assert not list((store.home / "originale").iterdir())
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM documents").fetchone()


def test_running_work_does_not_bring_it_back(ready, monkeypatch):
    store = ready.store
    doc = add(store, WORD)
    with store.connect(True) as db:
        db.execute("DELETE FROM file_dates")
    real = history.sandbox

    def slow(*args, **options):
        real(*args, **options)
        assert move(ready, [doc]).status_code == 200

    monkeypatch.setattr(history, "sandbox", slow)
    assert history.check_next(store)
    with store.connect() as db:
        assert rows(db, doc) == {"events", "erased"}

    doc = add(store, WORD + " zwei")
    with store.connect(True) as db:
        checks.start(db, checks.Run(kinds=["damaged"]))

    def examine(*args):
        assert move(ready, [doc]).status_code == 200
        return [(0, "damaged", WORD, 0, 0)]

    monkeypatch.setattr(checks, "examine", examine)
    checks.check_next(store)
    with store.connect() as db:
        assert rows(db, doc) == {"events", "erased"}


def test_copies_are_named(ready):
    store = ready.store
    scan, new, twin = add(store, "Stapel"), add(store, "Teil"), add(store, "Kopie")
    with store.connect(True) as db:
        event(db, new, "Aus Blättern zusammengestellt", f"D-{scan} S. 1, D-{scan} S. 2")
        db.execute("INSERT INTO trash(doc) VALUES (?)", (scan,))
        db.execute("INSERT INTO twins(a,b) VALUES (?,?)", (new, twin))
        assert vault.related(db, new) == [scan, twin]
        assert vault.related(db, scan) == [new]
    items = ready.post("/api/vault/documents", json={"ids": [new]}).json()["items"]
    assert [(r["id"], r["trash"]) for r in items[0]["related"]] == [(scan, 1), (twin, 0)]
    assert move(ready, [new]).status_code == 200
    with store.connect() as db:
        assert twins.partners(db, twin, trash=True) == []


def test_same_file_returns_only_on_purpose(ready, tmp_path):
    store = ready.store
    data = pdf(WORD)
    doc, _ = store.ingest(BytesIO(data), "a.pdf")
    process_one(store)
    move(ready, [doc])
    with store.connect() as db:
        assert vault.erased(db, vault.checksum(_file(tmp_path, data)))
    again, status = store.ingest(BytesIO(data), "a.pdf")
    assert (again, status) == (doc + 1, "Gespeichert")
    vault.sweep(store)
    assert verify(store.home) == 1


def _file(folder, data):
    path = folder / "x"
    path.write_bytes(data)
    return path


def test_backup_contains_the_vault(ready, tmp_path, age_keys):  # noqa: F811
    store = ready.store
    r, files = put(ready, "c" * 32, 5000)
    assert r.status_code == 200
    recipient, keyfile = age_keys
    backup(store, tmp_path / "b.age", recipient)
    restore(tmp_path / "b.age", tmp_path / "neu", keyfile)
    copy = Archive(tmp_path / "neu")
    with copy.connect() as db:
        path = vault.stored(copy, db, next(iter(files)))
        assert vault.report(copy, db)["keys"]
    assert path.read_bytes() == ready.last
    path.chmod(0o600)
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="tresor"):
        verify(copy.home)


def test_archive_from_before_the_vault(tmp_path):
    store = Archive(tmp_path / "alt")
    add(store, "Alt")
    db = sqlite3.connect(store.db)
    for table in ("vault_files", "vault_entries", "vault", "erased"):
        db.execute(f"DROP TABLE {table}")
    db.commit()
    db.close()
    shutil.rmtree(store.home / "tresor")
    assert verify(store.home) == 1
    Archive(store.home).reconcile()


def test_reset(ready):
    put(ready, "d" * 32, 40)
    assert vault.reset(ready.store) == 1
    assert not list((ready.store.home / "tresor").iterdir())
    assert ready.get("/api/vault").json()["keys"] is None
    assert ready.put("/api/vault", json=lock()).status_code == 200


def test_unused_labels_stay_if_the_owner_needs_them(ready):
    store = ready.store
    doc = add(store, WORD)
    with store.connect(True) as db:
        update_meta(db, doc, {"title": "x", "party": "Notar", "tags": ["Erbe", "Haus"]}, "Manuell")
        label(db, "tag", "Haus")
        db.execute("UPDATE labels SET favorite=1 WHERE name='Haus'")
        db.execute("INSERT INTO aliases VALUES ('party','notariat','notar')")
    move(ready, [doc])
    with store.connect() as db:
        names = {r[0] for r in db.execute("SELECT name FROM labels")}
    assert {"Notar", "Haus"} <= names and "Erbe" not in names
