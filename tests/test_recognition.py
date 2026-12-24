"""Search results and suggested metadata, including what the user already decided."""

from pathlib import Path

import pytest
from test_archive import add, document
from test_portal import ADMIN_PASSWORD, login

from archiv import dashboard
from archiv.processing import process_one, suggestions
from archiv.search import search
from archiv.web import make_app, set_password


@pytest.fixture
def admin(store):
    set_password(store, ADMIN_PASSWORD)
    return login(make_app(store, False), "archiv", ADMIN_PASSWORD)


def found(store, *lines):
    with store.connect() as db:
        rows = suggestions(db, [{"number": 1, "text": "\n".join(lines)}])
    return {(field, value) for field, value, *_ in rows}


def again(store, doc):
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued' WHERE doc=?", (doc,))
    assert process_one(store)
    return store.detail(doc)


def test_new_recognition_keeps_title_and_tags_of_the_user(store):
    d = add(store)
    assert d["title"] == "Stadtwerke Nord · Rechnung" and not d["confirmed"]
    assert again(store, d["id"])["title"] == "Stadtwerke Nord · Rechnung"
    d = store.detail(d["id"])
    store.edit_gallery(d["id"], d["revision"], "Strom Ferienhaus", [*d["tags"], "Ferienhaus"])
    d = again(store, d["id"])
    assert d["title"] == "Strom Ferienhaus" and set(d["tags"]) == {"Wohnen", "Ferienhaus"}
    assert set(again(store, d["id"])["tags"]) == {"Wohnen", "Ferienhaus"}


def test_reference_needs_a_digit(store):
    assert found(store, "Rechnung", "Rechnungsnummer Datum Kunde") == {("kind", "Rechnung")}
    assert ("reference", "A-17") in found(store, "Rechnungsnummer: A-17")


@pytest.mark.parametrize(
    ("line", "amount"),
    [("84,20 EUR", "84,20"), ("1.084,20", "1.084,20"), ("1,234.56 USD", None), ("1,234", None)],
)
def test_amount_is_never_cut_off(store, line, amount):
    values = [v for field, v in found(store, "Gesamtbetrag: " + line) if field == "amount"]
    assert values == ([amount] if amount else [])


def test_automatic_rule_files_what_was_also_recognised(store):
    with store.connect(True) as db:
        db.execute(
            """INSERT INTO rules(phrase,field,value,auto,active)
            VALUES ('Stadtwerke Nord','party','Stadtwerke Nord',1,1)"""
        )
    assert add(store)["state"] == "filed"


def test_search_without_letters_or_digits_finds_nothing(store):
    add(store)
    with store.connect() as db:
        assert search(db, "€ – ?")["total"] == 0
        assert search(db, "  ")["total"] == 1


def test_search_for_a_capital_letter_with_a_dot(store):
    add(store, "Mietvertrag İzmir".encode(), "a.txt")
    with store.connect() as db:
        assert search(db, "İzmir")["total"] == 1


def test_filters_ignore_case_beyond_ascii(store, admin):
    d = add(store)
    store.save(
        d["id"], {**d, "party": "Ärzte Süd", "kind": "Überweisung", "tags": ["Öl"]}, d["revision"]
    )
    assert admin.put("/api/alias?alias=Praxis&party=Ärzte Süd").status_code == 200
    with store.connect() as db:
        for query in ({"party": "ärzte süd"}, {"party": "Praxis"}, {"kind": "überweisung"}):
            assert search(db, **query)["total"] == 1, query
        assert search(db, tag=["öl"])["total"] == 1
        assert search(db, party="Unbekannt")["total"] == 0


def test_document_in_the_trash_is_no_duplicate(store):
    first = add(store)
    with store.connect(True) as db:
        db.execute("INSERT INTO trash(doc) VALUES (?)", (first["id"],))
    second = add(store, document(more="Gesamtbetrag 99,00 EUR"))
    assert not second["warning"] and not second["similar"]
    with store.connect(True) as db:
        db.execute("DELETE FROM trash")
    third = add(store, document(more="Gesamtbetrag 98,00 EUR"))
    assert third["warning"] == "Mögliche Dublette" and len(third["similar"]) == 2


def test_restored_version_keeps_its_warnings(store, admin):
    add(store)
    d = add(store, document(more="Rechnungsdatum: 01.02.2025"))
    assert "Widersprüchliche Angaben" in d["warning"] and "Dublette" in d["warning"]
    again(store, d["id"])
    restored = admin.post(f"/api/documents/{d['id']}/version/1").json()
    assert restored["version"] == 1 and restored["warning"] == d["warning"]


def test_confirmed_source_releases_a_waiting_document(store, admin):
    def upload(trusted):
        files = {"file": ("a.txt", b"Text")}
        return admin.post("/api/documents", files=files, data={"trusted": trusted}).json()["id"]

    doc = upload("false")
    assert store.detail(doc)["job"] == "quarantine"
    assert upload("false") == doc and store.detail(doc)["job"] == "quarantine"
    assert upload("true") == doc and store.detail(doc)["job"] == "queued"
    process_one(store)
    assert upload("true") == doc and store.detail(doc)["job"] == "done"


def test_memory_without_the_file_cache(monkeypatch):
    files = {
        "/sys/fs/cgroup/cpu.stat": "usage_usec 1",
        "/sys/fs/cgroup/cpu.max": "max 100000",
        "/sys/fs/cgroup/memory.max": "max",
        "/sys/fs/cgroup/memory.current": "1000",
        "/sys/fs/cgroup/memory.stat": "anon 300\ninactive_file 600",
        "/proc/meminfo": "MemTotal: 100 kB",
    }
    monkeypatch.setattr(Path, "read_text", lambda self: files[str(self)])
    assert dashboard.load("/")["used"] == 400
