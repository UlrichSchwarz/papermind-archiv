import json
import re

import pytest
from starlette.testclient import TestClient
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import copies, i18n
from archiv.core import Archive
from archiv.web import BASE, make_app, set_password

CODES = [code for code in i18n.LANGUAGES if code != i18n.BEFORE]
NAMES = re.compile(r"{\d}")
MARKUP = re.compile(r"</?\w+>|&\w+;")


@pytest.fixture
def app(store):
    set_password(store, ADMIN_PASSWORD)
    return make_app(store, False)


def choose(store, code):
    with store.connect(True) as db:
        i18n.save(db, code)


def test_new_archive_is_english_and_an_older_one_stays_german(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "FIRST", "en")
    folder = tmp_path / "data"
    store = Archive(folder)
    with store.connect(True) as db:
        assert i18n.load(db) == "en"
        # This is how an archive from before the languages looks.
        db.execute("DELETE FROM settings WHERE key=?", (i18n.KEY,))
    with Archive(folder).connect() as db:
        assert i18n.load(db) == "de"


def test_language_applies_to_everyone(store, app):
    admin, visitor = login(app, "archiv", ADMIN_PASSWORD), TestClient(app)
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    assert 'lang="de"' in visitor.get("/login").text
    assert 'LANGUAGE = "de", CATALOG = {}' in reader.get("/language.js").text

    assert reader.put("/portal/language", json={"language": "fr"}).status_code == 403
    assert visitor.put("/portal/language", json={"language": "fr"}).status_code == 401
    assert admin.put("/portal/language", json={"language": "xx"}).status_code == 400
    for _ in range(2):
        assert admin.put("/portal/language", json={"language": "fr"}).status_code == 200

    page = visitor.get("/login").text
    assert 'lang="fr"' in page and "Mot de passe" in page and "Passwort" not in page
    failed = visitor.post("/login", data={"username": "archiv", "password": "falsch"})
    assert failed.status_code == 401 and "Benutzername" not in failed.text
    for client, url in ((admin, "/"), (admin, "/portal"), (admin, "/anleitung/pruefung")):
        assert 'lang="fr"' in client.get(url).text
    assert "Paramètres" in reader.get("/portal").text
    assert 'id="languageForm"' not in reader.get("/portal").text
    script = reader.get("/language.js")
    assert script.headers["content-type"].startswith("text/javascript")
    assert '"Einstellungen":"Paramètres"' in script.text
    with store.connect() as db:
        rows = db.execute("SELECT detail FROM events WHERE action='Sprache geändert'").fetchall()
    assert [r[0] for r in rows] == ["Français"]


def test_copy_of_the_settings(store):
    choose(store, "it")
    with store.connect(True) as db:
        saved = copies.collect(db)
        i18n.save(db, "es")
        old = json.loads(saved.model_dump_json())
        del old["language"]
        copies.restore(db, copies.parse(json.dumps(old)), "alt")
        assert i18n.load(db) == "es"
        copies.restore(db, saved, "neu")
        assert i18n.load(db) == "it"


def test_values_are_escaped():
    template = i18n_env().from_string("<p title='x'>Seite {{ name }} fehlt</p>")
    assert template.render(name="<b>") == "<p title='x'>Seite &lt;b&gt; fehlt</p>"


def i18n_env():
    from archiv.web import templates

    return templates.env.overlay(autoescape=True)


def used():
    """Every text of the interface: from templates, from tr("…") and from refusals of the server."""
    texts = {}
    for path in sorted((BASE / "templates").glob("*.html")):
        source = path.read_text()
        for key in i18n.keys(source):
            texts.setdefault(key, path.name)
        # Lists of a value and its label, shown with _(label).
        for loop in re.findall(r"{%[^%]*\[\(.*?%}", source):
            for label in re.findall(r"\('[^']*','([^']+)'\)", loop):
                texts.setdefault(label, path.name)
    for path in sorted((BASE / "static").glob("*.js")):
        for key in re.findall(r'\btr\(("(?:[^"\\]|\\.)*")', path.read_text()):
            texts.setdefault(json.loads(key), path.name)
    for path in sorted(BASE.glob("*.py")):
        for key in re.findall(
            r'raise (?:ValueError|HTTPException)\((?:\d+, )?"([^"\\]+)"', path.read_text()
        ):
            # A text with a space at the end is only the start of a message.
            if path.name not in INTERNAL and key == key.rstrip():
                texts.setdefault(key, path.name)
    return texts


# Shown in a terminal or to another program, not in a browser.
INTERNAL = {"__main__.py", "demo.py", "hybrid.py", "isolation.py", "mcp.py", "transfer.py"}


@pytest.mark.parametrize("code", CODES)
def test_catalog_is_complete(code):
    texts = i18n.catalog(code)
    missing = {key: file for key, file in used().items() if key not in texts}
    assert not missing, f"Fehlt in archiv/locales/{code}.json"
    for key, text in texts.items():
        assert text.strip(), key
        assert sorted(NAMES.findall(key)) == sorted(NAMES.findall(text)), key
        assert sorted(MARKUP.findall(key)) == sorted(MARKUP.findall(text)), key
        # Scripts put these texts into HTML.
        assert not re.search("[\"'<>&]", MARKUP.sub("", text)), text


def test_catalogs_have_the_same_texts():
    first = set(i18n.catalog(CODES[0]))
    for code in CODES:
        assert set(i18n.catalog(code)) == first, code
    script = (BASE / "static/i18n.js").read_text()
    portal = (BASE / "templates/portal.html").read_text()
    for code in i18n.LANGUAGES:
        assert re.search(rf"\b{code}: \"{code}-", script), code
    assert "languageForm" in portal
