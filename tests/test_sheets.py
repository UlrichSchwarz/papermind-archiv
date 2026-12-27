from io import BytesIO

import pymupdf as pdf
import pytest
from fastapi.testclient import TestClient
from test_archive import document

from archiv import sheets
from archiv.core import checksum
from archiv.processing import process_one
from archiv.web import make_app, set_password

OWN = "Erika Mustermann, Lindenweg 14, 24103 Kiel"
POWER = [
    (
        f"Stadtwerke Nord GmbH\n{OWN}\nRechnungsnummer: SW-2026-0314\nRechnungsdatum: 14.03.2026\n"
        "Sehr geehrte Frau Mustermann,\nwir berechnen die Stromlieferung.\nSeite 1 von 2"
    ),
    "Rechnungsnummer: SW-2026-0314\nVerbrauch 2318 kWh\nArbeitspreis und Netzentgelt\nSeite 2 von 2",
]
DOCTOR = [
    (
        f"Praxis Petersen\n{OWN}\nRechnungsnummer: 2026/0457\nRechnungsdatum: 21.05.2026\n"
        "Privatrechnung\nSonographie Kniegelenk 28,14"
    )
]
LETTER = [
    (
        f"Falken Versicherung AG\n{OWN}\nKöln, den 26.02.2026\nSehr geehrte Frau Mustermann,\n"
        "der Beitrag für die Teilkasko ändert sich, weil Ihr Fahrzeug in eine andere\n"
        "Typklasse eingestuft wurde. Verkaufen Sie das Fahrzeug, melden Sie es, damit wir den"
    ),
    (
        "Vertrag für das Fahrzeug beenden können. Die Teilkasko und der Beitrag enden dann.\n"
        "Mit freundlichen Grüßen\nFalken Versicherung AG"
    ),
]


def scan(texts):
    doc = pdf.open()
    for text in texts:
        page = doc.new_page()
        if text:
            page.insert_text((55, 90), text, fontsize=11)
    return doc.tobytes()


def stack(store, texts, name="Stapel.pdf"):
    doc, status = store.ingest(BytesIO(scan(texts)), name, "Scanner-TrueNAS")
    assert status == "Gespeichert"
    assert process_one(store)
    detail = store.detail(doc)
    assert detail["job"] == "done", detail
    return detail


def together(proposal):
    return sorted(sorted(map(tuple, g["pages"])) for g in proposal["groups"])


def apply(store, proposal):
    docs = proposal["documents"]
    return sheets.rearrange(
        store,
        sheets.Arrangement(
            revisions={d: v["revision"] for d, v in docs.items()},
            groups=[g["pages"] for g in proposal["groups"]],
        ),
    )


def test_facts():
    fact = sheets.facts(POWER[0])
    assert (fact["number"], fact["total"], fact["day"]) == (1, 2, "2026-03-14")
    assert fact["ids"]["Rechnungsnummer"] == {"sw20260314"} and fact["start"]
    assert sheets.facts("Text\n- 2 -")["number"] == 2
    assert sheets.facts("Kiel, den 3. März 2026")["day"] == "2026-03-03"
    assert sheets.facts("Seite 7 von 3\nam 31.02.2026")["number"] is None
    # Quoted page numbers inside a sentence say nothing about this sheet.
    assert sheets.facts("Mehr dazu auf Seite 3 der Broschüre")["number"] is None


def test_hostile_text_is_capped():
    import time

    start = time.monotonic()
    for text in (
        " " * 300_000,
        "1.1." * 75_000,
        "a-" * 150_000,
        "§ 1\n" * 75_000,
        "rechnung " * 9999,
    ):
        sheets.facts(text)
    assert time.monotonic() - start < 3


def test_mixed_stack_becomes_documents(store):
    texts = [POWER[1], LETTER[0], DOCTOR[0], POWER[0], LETTER[1]]
    d = stack(store, texts)
    assert sheets.SEVERAL in d["warning"] and d["state"] == "inbox"
    with store.connect() as db:
        path = store.original(db, d["id"])
    before = checksum(path)
    proposal = sheets.propose(store)
    i = d["id"]
    groups = [g["pages"] for g in proposal["groups"]]
    assert [[i, 4], [i, 1]] in groups and [[i, 2], [i, 5]] in groups and [[i, 3]] in groups
    store.edit_gallery(i, d["revision"], "Montag", ["Haushalt"])
    with pytest.raises(ValueError, match="geändert"):
        apply(store, proposal)
    result = apply(store, sheets.propose(store))
    assert len(result["created"]) == 3 and result["replaced"] == [i]
    while process_one(store):
        pass
    found = {}
    for doc in result["created"]:
        new = store.detail(doc)
        assert new["job"] == "done" and sheets.SEVERAL not in new["warning"], new
        assert new["tags"].count("Haushalt") == 1 and "Montag" not in new["title"]
        with store.connect() as db, pdf.open(store.original(db, doc)) as copy:
            found[new["reference"]] = [page.get_text().splitlines()[-1] for page in copy]
    assert found["SW-2026-0314"] == ["Seite 1 von 2", "Seite 2 von 2"]
    # The former scan stays complete in the trash.
    assert checksum(path) == before
    with store.connect() as db:
        assert [r[0] for r in db.execute("SELECT doc FROM trash")] == [i]
    assert all(g["unchanged"] for g in sheets.propose(store)["groups"])


def test_single_files_are_joined(store):
    second = stack(store, [POWER[1]], "a.pdf")["id"]
    other = stack(store, DOCTOR, "b.pdf")["id"]
    first = stack(store, [POWER[0]], "c.pdf")["id"]
    proposal = sheets.propose(store)
    assert together(proposal) == [[(second, 1), (first, 1)], [(other, 1)]]
    result = apply(store, proposal)
    assert result["replaced"] == [second, first] and len(result["created"]) == 1


def test_same_sender_but_different_letters(store):
    for number, day in (("SW-1111", "01.02.2026"), ("SW-2222", "01.03.2026")):
        text = POWER[0].replace("SW-2026-0314", number).replace("14.03.2026", day)
        stack(store, [text.replace("Seite 1 von 2", "")], number + ".pdf")
    assert len(sheets.propose(store)["groups"]) == 2


def test_missing_page_is_named(store):
    stack(store, [POWER[0].replace("von 2", "von 3")], "a.pdf")
    stack(store, [POWER[1].replace("von 2", "von 3")], "b.pdf")
    (group,) = sheets.propose(store)["groups"]
    assert group["missing"] == [3] and "gleiche Rechnungsnummer" in group["reasons"]


def test_duplex_keeps_front_and_back(store):
    # The blank back is missing in the working copy, so its page numbers are shifted.
    d = stack(store, [DOCTOR[0], "", LETTER[0], "Zahlungsbedingungen ohne jeden Bezug"])
    assert len(d["pages"]) == 3
    proposal = sheets.propose(store)
    i = d["id"]
    assert proposal["duplex"] and together(proposal) == [[(i, 1)], [(i, 2), (i, 3)]]
    assert not sheets.propose(store, duplex=False)["duplex"]
    apply(store, proposal)
    with store.connect() as db:
        ids = [r[0] for r in db.execute("SELECT id FROM documents WHERE id>? ORDER BY id", (i,))]
        texts = []
        for doc in ids:
            with pdf.open(store.original(db, doc)) as copy:
                texts.append([page.get_text().split()[0] for page in copy])
    assert texts == [["Praxis"], ["Falken", "Zahlungsbedingungen"]]


def test_ordinary_documents_are_left_alone(store):
    assert "mehrere" not in stack(store, POWER)["warning"]
    assert "mehrere" not in stack(store, LETTER, "Brief.pdf")["warning"]
    digital, _ = store.ingest(BytesIO(document()), "Digital.pdf")
    process_one(store)
    assert digital not in sheets.propose(store)["documents"]


def test_no_sheet_gets_lost(store):
    d = stack(store, [POWER[0], DOCTOR[0]])
    i = d["id"]
    for groups in ([[[i, 1]]], [[[i, 1]], [[i, 1], [i, 2]]], [[[i, 1], [i, 2], [i, 3]]]):
        with pytest.raises(ValueError, match="genau einem"):
            sheets.rearrange(store, sheets.Arrangement(revisions={i: d["revision"]}, groups=groups))
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM trash").fetchone()


def test_owner_only(store, monkeypatch):
    monkeypatch.delenv("ARCHIV_USERNAME", raising=False)
    set_password(store, "nur-fuer-diesen-test")
    d = stack(store, [POWER[0], DOCTOR[0]])
    with TestClient(make_app(store, start=False)) as web:
        assert web.get("/api/sheets").status_code == 401
        web.post("/login", data={"username": "archiv", "password": "nur-fuer-diesen-test"})
        proposal = web.get("/api/sheets").json()
        assert len(proposal["groups"]) == 2
        review = web.get(f"/api/documents/{d['id']}").json()["review"]
        assert review["reasons"][0]["target"] == "sheets"
        body = {"revisions": {d["id"]: d["revision"]}, "groups": [[[d["id"], 1]], [[d["id"], 2]]]}
        assert web.post("/api/sheets", json=body).status_code == 403
        csrf = web.get("/").text.split('name="csrf" content="')[1].split('"')[0]
        done = web.post("/api/sheets", json=body, headers={"X-CSRF": csrf})
        assert done.status_code == 200 and len(done.json()["created"]) == 2, done.text
