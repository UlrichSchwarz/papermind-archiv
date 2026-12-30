import json
from io import BytesIO

import pymupdf as pdf
from fastapi.testclient import TestClient
from PIL import Image

from archiv import checks, edits
from archiv.core import Archive
from archiv.processing import process_one
from archiv.web import make_app, set_password

TEXT = "Rechnung Nummer {} zur Lieferung der bestellten Waren im Dezember an das Lager."


def picture(first=1):
    with pdf.open() as source:
        page = source.new_page()
        page.draw_rect((20, 20, 90, 75), fill=(0, 0, 0))
        for n in range(24):
            page.insert_text((50, 115 + n * 25), TEXT.format(first + n), fontsize=12)
        return page.get_pixmap(dpi=150).tobytes()


def scan(*angles):
    """One page for each angle, None for a blank one."""
    with pdf.open() as made:
        for n, angle in enumerate(angles):
            page = made.new_page()
            if angle is not None:
                page.insert_image(page.rect, stream=picture(1 + n * 40))
                page.set_rotation(angle)
        return made.tobytes()


def upright(store, doc, number):
    """The black mark belongs to the top left corner."""
    d = store.detail(doc)
    with store.connect() as db:
        path = db.execute(
            "SELECT path FROM files WHERE doc=? AND version=? AND role=?",
            (doc, d["version"], f"preview-{number}"),
        ).fetchone()[0]
    with Image.open(store.home / path) as image:
        spot = int(image.width * 0.08), int(image.height * 0.05)
        return image.width < image.height and image.convert("L").getpixel(spot) < 80


def client(store):
    set_password(store, "ein-langes-passwort")
    web = TestClient(make_app(store, False))
    web.post("/login", data={"username": "archiv", "password": "ein-langes-passwort"})
    page = web.get("/").text
    web.headers["X-CSRF"] = page.split('name="csrf" content="')[1].split('"')[0]
    return web


def again(store, doc):
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued' WHERE doc=?", (doc,))
    process_one(store)
    detail = store.detail(doc)
    assert detail["job"] == "done", detail["error"]
    with store.connect() as db:
        detail["pages"] = [dict(p) for p in edits.pages(db, doc, detail["version"])]
    return detail


def run(store, *kinds, scope="all"):
    with store.connect(True) as db:
        checks.start(db, checks.Run(kinds=kinds, scope=scope))
    while checks.check_next(store):
        pass
    with store.connect() as db:
        result = checks.report(db)
    assert result["state"] == "done"
    return result


def test_turn_outlives_a_new_recognition(store):
    data = scan(0, 0)
    doc, _ = store.ingest(BytesIO(data), "scan.pdf", trusted=True)
    process_one(store)
    web = client(store)
    url = f"/api/documents/{doc}/pages/1/rotate"
    for expected in (90, 180):
        answer = web.post(url, json={"version": 1, "degrees": 90})
        assert answer.json() == {"angle": expected, "outdated": True}, answer.text
    # Turned on purpose the wrong way: the recognition must not know better.
    d = again(store, doc)
    assert d["version"] == 2 and "von Hand um 180° gedreht" in d["pages"][0]["source"]
    assert not upright(store, doc, 1) and upright(store, doc, 2)
    with store.connect() as db:
        assert not edits.outdated(db, doc, 2)
        assert store.original(db, doc).read_bytes() == data
    # Back again, counted from what is shown now.
    for _ in range(2):
        answer = web.post(url, json={"version": 2, "degrees": 90})
    assert answer.json() == {"angle": 180, "outdated": True}
    d = again(store, doc)
    assert upright(store, doc, 1) and "gedreht" not in d["pages"][0]["source"]
    assert "Lieferung" in d["pages"][0]["text"]
    # An older version is shown as the owner wants the page today.
    web.post(f"/api/documents/{doc}/version/2")
    with store.connect() as db:
        assert edits.outdated(db, doc, 2)


def test_digital_page_can_be_turned(store):
    with pdf.open() as made:
        made.new_page().insert_text((50, 100), "Digitaler Brief ohne Scan")
        made.new_page().insert_text((50, 100), "Zweite Seite")
        doc, _ = store.ingest(BytesIO(made.tobytes()), "digital.pdf", trusted=True)
    process_one(store)
    with store.connect(True) as db:
        assert edits.turn(db, doc, 1, 2, -90) == 270
    d = again(store, doc)
    assert d["pages"][1]["source"].endswith("von Hand um 270° gedreht")
    assert "Zweite Seite" in d["pages"][1]["text"]


def test_turns_of_earlier_releases_are_adopted(store):
    doc, _ = store.ingest(BytesIO(scan(0)), "alt.pdf", trusted=True)
    process_one(store)
    with store.connect(True) as db:
        db.execute("UPDATE pages SET source='OCR · automatisch um 90° gedreht'")
        db.execute("INSERT INTO settings VALUES (?,'270')", (f"rotation:{doc}:1:preview-1",))
    Archive(store.home)
    with store.connect() as db:
        assert edits.plan(db, doc)["turns"] == {"1": 0}


def test_search_and_correct(store):
    doc, _ = store.ingest(BytesIO(scan(0, None, 0)), "gemischt.pdf", trusted=True)
    twin, _ = store.ingest(BytesIO(scan(0, 0)), "zweite.pdf", trusted=True)
    while process_one(store):
        pass
    # As if the recognition had left the last page upside down.
    with store.connect(True) as db:
        path = db.execute(
            "SELECT path FROM files WHERE doc=? AND role='preview-2'", (twin,)
        ).fetchone()[0]
    with Image.open(store.home / path) as image:
        image.rotate(180).save(store.home / path, "JPEG")
    found = run(store, "blank", "turned", "damaged")
    assert [(f["doc"], f["page"], f["kind"], f["turn"]) for f in found["items"]] == [
        (doc, 2, "blank", 0),
        (twin, 2, "turned", 180),
    ]
    assert found["counts"]["blank"] == found["counts"]["turned"] == 1
    web = client(store)
    items = [{"doc": doc, "page": 2, "kind": "blank"}]
    assert web.post("/api/checks/fix", json={"items": items}).json() == {"count": 1, "left": []}
    process_one(store)
    d = store.detail(doc)
    assert d["job"] == "done", d["error"]
    assert ["Originalseite 1 von 3" in d["pages"][0]["source"], len(d["pages"])] == [True, 2]
    report = web.get("/api/checks").json()
    assert report["hidden"] == [{"doc": doc, "title": "gemischt", "pages": [2]}]
    # The page numbers of the copy differ now. The correction still hits the right page.
    assert web.post(
        f"/api/documents/{doc}/pages/2/rotate", json={"version": 2, "degrees": 90}
    ).is_success
    with store.connect() as db:
        assert edits.plan(db, doc)["turns"] == {"3": 90}
    # And it can be undone.
    assert web.post(f"/api/documents/{doc}/pages/restore").is_success
    process_one(store)
    d = store.detail(doc)
    assert len(d["pages"]) == 3 and "von Hand um 90°" in d["pages"][2]["source"]
    assert web.post(f"/api/documents/{doc}/pages/restore").status_code == 404


def test_old_version_brings_its_pages_back(store):
    doc, _ = store.ingest(BytesIO(scan(0, None)), "leer.pdf", trusted=True)
    process_one(store)
    with store.connect(True) as db:
        edits.hide(db, doc, [2])
    assert len(again(store, doc)["pages"]) == 1
    client(store).post(f"/api/documents/{doc}/version/1")
    assert len(again(store, doc)["pages"]) == 2


def test_ignore_scope_and_damage(store):
    doc, _ = store.ingest(BytesIO(scan(None, None)), "leer.pdf", trusted=True)
    process_one(store)
    assert run(store, "blank", scope="filed")["items"] == []
    (find,) = run(store, "blank")["items"]
    assert find["page"] == 0 and not find["fixable"]
    web = client(store)
    chosen = {"items": [{"doc": doc, "page": 0, "kind": "blank"}]}
    assert web.post("/api/checks/fix", json=chosen).json()["count"] == 0
    assert web.post("/api/checks/ignore", json=chosen).is_success
    assert run(store, "blank")["items"] == []
    web.delete("/api/checks/ignore")
    assert len(web.get("/api/checks").json()["items"]) == 1
    with store.connect(True) as db:
        path = store.original(db, doc)
    path.chmod(0o600)
    path.write_bytes(b"kaputt")
    (damage,) = [f for f in run(store, "damaged")["items"] if f["kind"] == "damaged"]
    assert "verändert" in damage["detail"] and not damage["fixable"]
    # Stopping keeps what was found. A new request replaces the running one.
    assert web.post("/api/checks", json={"kinds": ["twins"]}).json()["left"] == 1
    assert web.delete("/api/checks").json()["state"] == "stopped"
    assert not checks.check_next(store)
    assert web.post("/api/checks", json={"kinds": ["alles"]}).status_code == 422
    with store.connect() as db:
        assert json.loads(
            db.execute("SELECT value FROM settings WHERE key='check_run'").fetchone()[0]
        )["kinds"] == ["twins"]


def test_black_areas_do_not_hide_duplicates(store):
    data = scan(0)
    first, _ = store.ingest(BytesIO(data), "eins.pdf", trusted=True)
    second, _ = store.ingest(BytesIO(data + b"\n%zweite Datei"), "zwei.pdf", trusted=True)
    while process_one(store):
        pass
    assert run(store, "twins")["counts"]["twins"] == 1
    assert store.detail(second)["similar"] == [first]
