from io import BytesIO

from fastapi.testclient import TestClient

from archiv import isolation, processing, twins
from archiv.processing import process_one
from archiv.progress import recognition
from archiv.web import make_app, set_password


def report(store):
    with store.connect() as db:
        return store.progress.report(db)


def test_steps_and_counts(store, monkeypatch):
    assert report(store) == {"kind": None}
    docs = [store.ingest(BytesIO(b"Beleg Nummer %d" % n), f"{n}.txt")[0] for n in range(4)]
    waiting = report(store)
    assert (waiting["kind"], waiting["done"], waiting["total"]) == ("read", 0, 4)
    assert waiting["current"] is None and waiting["remaining"] is None

    seen = []
    sandbox, search = processing.sandbox, twins.search

    def during_sandbox(work, *args, **kwargs):
        seen.append(report(store))
        sandbox(work, *args, **kwargs)
        seen.append(report(store))

    def during_search(*args):
        seen.append(report(store))
        return search(*args)

    monkeypatch.setattr(processing, "sandbox", during_sandbox)
    monkeypatch.setattr(twins, "search", during_search)
    assert process_one(store)
    assert [r["current"]["step"] for r in seen] == ["prepare", "pictures", "compare"]
    assert all(r["current"]["doc"] == docs[0] and r["total"] == 4 for r in seen)
    assert seen[0]["current"]["title"] == "0"

    # A document that cannot be read counts as well, otherwise the bar would never end.
    monkeypatch.setattr(processing, "sandbox", lambda *args, **kwargs: 1 / 0)
    assert process_one(store) and process_one(store)
    assert store.detail(docs[2])["job"] == "error"
    after = report(store)
    assert (after["done"], after["total"], after["current"]) == (3, 4, None)
    assert after["remaining"] is not None
    assert process_one(store) and not process_one(store)
    assert report(store) == {"kind": None}


def test_later_work(store):
    doc = store.ingest(BytesIO(b"Ein Beleg"), "a.txt")[0]
    process_one(store)
    store.ingest(BytesIO(b"Noch ein Beleg"), "b.txt")
    with store.connect(True) as db:
        db.execute("DELETE FROM twin_checks")
    found = report(store)
    assert found["kind"] == "read" and found["later"] == {"twins": 1}
    assert (found["done"], found["total"]) == (1, 2)
    assert process_one(store) and not process_one(store)
    assert report(store)["kind"] == "twins"
    assert twins.check_next(store) and not twins.check_next(store)
    assert report(store) == {"kind": None} and store.detail(doc)["job"] == "done"


def test_recognised_page(tmp_path):
    assert recognition(tmp_path / "missing") == ("text", 0)
    assert recognition(tmp_path) == ("prepare", 0)
    (tmp_path / "page-count").write_text("3")
    assert recognition(tmp_path) == ("text", 0) and isolation.page_count(tmp_path) == 3
    folder = tmp_path / "ocrmypdf.io.abc"
    folder.mkdir()
    for number in (1, 2):
        (folder / f"00000{number}_rasterize.png").touch()
    assert recognition(tmp_path) == ("text", 2)
    (tmp_path / "1.jpg").touch()
    assert recognition(tmp_path) == ("pictures", 0)


def test_only_for_the_owner(store):
    password = "nur-fuer-diesen-test"
    set_password(store, password)
    with TestClient(make_app(store, False), base_url="http://127.0.0.1:8741") as client:
        assert client.get("/api/progress").status_code == 401
        client.post("/login", data={"username": "archiv", "password": password})
        assert client.get("/api/progress").json() == {"kind": None}
