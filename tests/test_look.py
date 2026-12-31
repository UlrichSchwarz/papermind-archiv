import json
import re

import pytest
from starlette.testclient import TestClient
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import copies, layout
from archiv.look import KEY, Look
from archiv.web import BASE, make_app, set_password

OWN = {"theme": "ocean", "accent": "#12ab9f", "backdrop": "soft"}


@pytest.fixture
def app(store):
    set_password(store, ADMIN_PASSWORD)
    return make_app(store, False)


def test_every_page_follows(store, app):
    admin, visitor = login(app, "archiv", ADMIN_PASSWORD), TestClient(app)

    def pages():
        urls = ("/", "/portal", "/anleitung/pruefung")
        return [admin.get(url).text for url in urls] + [visitor.get("/login").text]

    assert all('data-theme="ember" data-backdrop="full">' in page for page in pages())
    assert visitor.get("/theme.css").text == ""
    assert visitor.put("/portal/look", json=OWN).status_code == 401
    for _ in range(2):
        assert admin.put("/portal/look", json=OWN).json() == OWN
    for page in pages():
        assert 'data-theme="ocean" data-backdrop="soft" data-accent="#12ab9f">' in page
        assert 'href="/theme.css"' in page
    css = visitor.get("/theme.css")
    assert "--accent: #12ab9f" in css.text and css.headers["content-type"].startswith("text/css")
    failed = visitor.post("/login", data={"username": "archiv", "password": "falsch"})
    assert failed.status_code == 401 and 'data-theme="ocean"' in failed.text
    with store.connect() as db:
        rows = db.execute("SELECT detail FROM events WHERE action='Aussehen geändert'").fetchall()
    assert [r[0] for r in rows] == ["ocean"]


def test_only_known_values(store, app):
    admin = login(app, "archiv", ADMIN_PASSWORD)
    for bad in (
        {"theme": "pink"},
        {"accent": "red"},
        {"accent": "#12ab9f\n"},
        {"accent": "#fff}body{display:none"},
        {"backdrop": "x"},
        {"font": "x"},
    ):
        assert admin.put("/portal/look", json=OWN | bad).status_code == 422, bad
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    assert reader.put("/portal/look", json=OWN).status_code == 403
    assert 'id="lookForm"' not in reader.get("/portal").text
    # A theme from another version must not lock anybody out.
    with store.connect(True) as db:
        copies.put(db, KEY, '{"theme":"gibt-es-nicht"}')
    assert 'data-theme="ember"' in TestClient(app).get("/login").text


def test_copy_of_the_settings(store):
    with store.connect(True) as db:
        old = json.loads(copies.collect(db).model_dump_json())
        copies.put(db, KEY, Look(**OWN).model_dump_json())
        saved = copies.collect(db)
        del old["look"]
        copies.restore(db, copies.parse(json.dumps(old)), "alt")
        assert Look.load(db) == Look(**OWN)
        copies.put(db, KEY, Look().model_dump_json())
        copies.restore(db, saved, "neu")
        assert Look.load(db) == Look(**OWN)


def test_strip_joins_an_older_arrangement_once(store):
    with store.connect(True) as db:
        copies.put(db, layout.KEY, '{"tiles":[{"key":"log","size":"wide"}],"done":["check"]}')
        shown = layout.load(db)
        assert [t.key for t in shown.tiles] == ["mix", "service", "log"] and shown.done == ["check"]
        layout.arrange(db, shown.tiles[2:])
        assert [t.key for t in layout.load(db).tiles] == ["log"]


def test_themes_are_complete():
    css = (BASE / "static/themes.css").read_text() + (BASE / "static/style.css").read_text()
    form = (BASE / "templates/portal.html").read_text()
    for theme in Look.model_fields["theme"].annotation.__args__:
        assert f'[data-theme="{theme}"]' in css and f"('{theme}'," in form
    used = set(re.findall(r"var\((--[a-z-]+)\)", css))
    assert used <= set(re.findall(r"(--[a-z-]+):", css)) | {"--branch"}
