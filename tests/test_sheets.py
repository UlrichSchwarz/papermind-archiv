from io import BytesIO

import pymupdf as pdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from test_archive import document

from archiv import sheets
from archiv.contracts import BlankPages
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


def test_headline():
    assert sheets.headline(POWER[0]) == "Stadtwerke Nord GmbH – Rechnung"
    letter = (
        "Nordlicht Krankenkasse\nErika Mustermann\nLindenweg 14\n24103 Kiel\nKiel, den 04.02.2026\n"
    )
    letter += (
        "Ihr Antrag auf Haushaltshilfe\nZweite Zeile\nSehr geehrte Frau Mustermann,\nwir haben"
    )
    assert sheets.headline(letter) == "Nordlicht Krankenkasse – Ihr Antrag auf Haushaltshilfe"
    assert sheets.headline("Mietvertrag über Wohnraum\n§ 1 Miete") == "Mietvertrag über Wohnraum"
    # The recipient and bare numbers are no description.
    assert sheets.headline("Erika Mustermann\nLindenweg 14\n24103 Kiel\nMahnung") == "Mahnung"
    assert sheets.headline("- 2 -\n12,40\nRechnungsnummer: 5") == sheets.headline("") == ""
    assert len(sheets.headline("Wort " * 9999)) < 60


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
        sheets.headline(text)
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


def test_blank_and_deleted_sheets(store):
    doc, _ = store.ingest(BytesIO(scan([*POWER[:1], "", DOCTOR[0], ""])), "Stapel.pdf")
    empty, _ = store.ingest(BytesIO(scan([""])), "Leer.pdf")
    while process_one(store):
        pass
    with store.connect(True) as db:
        # An uploaded scan keeps its blank pages, unlike one from the scanner inbox.
        db.execute("UPDATE pages SET source='OCR'")
    d = store.detail(doc)
    assert len(d["pages"]) == 4
    proposal = sheets.propose(store)
    assert proposal["removed"] == [[doc, 2], [doc, 4], [empty, 1]] and proposal["duplex"]
    assert together(proposal) == [[(doc, 1)], [(doc, 3)]]
    revisions = {k: v["revision"] for k, v in proposal["documents"].items()}
    with store.connect() as db:
        path = store.original(db, doc)
    before = checksum(path)
    with pytest.raises(ValueError, match="genau einmal"):
        sheets.rearrange(store, sheets.Arrangement(revisions=revisions, groups=[[[doc, 1]]]))
    plan = sheets.Arrangement(
        revisions=revisions,
        groups=[[[doc, 1], [doc, 4]]],
        removed=[[doc, 3], [doc, 2], [empty, 1]],
    )
    result = sheets.rearrange(store, plan)
    assert result["replaced"] == [doc, empty] and len(result["created"]) == 1
    with store.connect() as db:
        with pdf.open(store.original(db, result["created"][0])) as copy:
            assert len(copy) == 2 and "Stadtwerke" in copy[0].get_text()
        assert {r[0] for r in db.execute("SELECT doc FROM trash")} == {doc, empty}
        details = " ".join(r[0] for r in db.execute("SELECT detail FROM events WHERE detail!=''"))
    assert "gelöscht: S. 2, 3" in details and checksum(path) == before


def test_blank_detection_is_switched_per_source(store):
    def switch(**setting):
        with store.connect(True) as db:
            value = BlankPages(**setting).model_dump_json()
            db.execute("INSERT OR REPLACE INTO settings VALUES ('blank_pages',?)", (value,))

    switch(scanner=False)
    # Without the detection, the scanner inbox keeps the blank page.
    first = stack(store, [DOCTOR[0], ""], "a.pdf")["id"]
    second, _ = store.ingest(BytesIO(scan([LETTER[0], ""])), "b.pdf")
    process_one(store)
    with store.connect(True) as db:
        db.execute("UPDATE pages SET source='OCR'")
    assert sheets.propose(store)["removed"] == [[second, 2]]
    switch(upload=False)
    assert sheets.propose(store)["removed"] == [[first, 2]]
    switch(scanner=False, upload=False)
    proposal = sheets.propose(store)
    assert proposal["removed"] == [] and len(proposal["groups"]) == 4
    switch()
    assert sheets.propose(store)["removed"] == [[first, 2], [second, 2]]
    # A blank sheet that the owner has kept is not questioned again.
    plan = sheets.Arrangement(
        revisions={k: v["revision"] for k, v in proposal["documents"].items() if k == first},
        groups=[[[first, 2], [first, 1]]],
    )
    (new,) = sheets.rearrange(store, plan)["created"]
    process_one(store)
    proposal = sheets.propose(store)
    assert new in proposal["documents"] and proposal["removed"] == [[second, 2]]


def test_only_deleting_creates_nothing(store):
    d = stack(store, DOCTOR)
    plan = sheets.Arrangement(revisions={d["id"]: d["revision"]}, groups=[], removed=[[d["id"], 1]])
    assert sheets.rearrange(store, plan) == {"created": [], "replaced": [d["id"]]}


def test_looks_blank(tmp_path):
    def blank(name, paper, ink=None):
        image = Image.effect_noise((1131, 1600), 4).point([paper + v - 128 for v in range(256)])
        if ink:
            ImageDraw.Draw(image).line([(500, 700), (540, 760), (600, 690)], fill=ink, width=4)
        image.save(tmp_path / name, quality=84)
        return sheets.looks_blank(tmp_path / name)

    # Noise, paper that is not quite white, and a thin pencil mark on it.
    assert blank("a.jpg", 245) and blank("b.jpg", 222)
    assert not blank("c.jpg", 245, 190) and not blank("d.jpg", 222, 175)
    assert not blank("dark.jpg", 120)


def test_duplex_counts_for_its_own_stack_only(store):
    duplex = stack(store, [DOCTOR[0], "", LETTER[0], LETTER[1]], "a.pdf")["id"]
    single = stack(store, [POWER[0], DOCTOR[0].replace("0457", "0999")], "b.pdf")["id"]
    proposal = sheets.propose(store)
    assert proposal["duplex"]
    assert together(proposal) == [
        [(duplex, 1)],
        [(duplex, 2), (duplex, 3)],
        [(single, 1)],
        [(single, 2)],
    ]


def test_arranged_sheets_stay_together(store):
    d = stack(store, [DOCTOR[0], POWER[0]])
    i = d["id"]
    # The owner knows better than the clues, also about the order.
    plan = sheets.Arrangement(revisions={i: d["revision"]}, groups=[[[i, 2], [i, 1]]])
    (new,) = sheets.rearrange(store, plan)["created"]
    process_one(store)
    with store.connect(True) as db:
        db.execute("UPDATE pages SET source='OCR'")
    proposal = sheets.propose(store)
    (group,) = proposal["groups"]
    assert group["unchanged"] and group["pages"] == [[new, 1], [new, 2]]
    shown = proposal["documents"][new]
    assert shown["labels"][0] == "Stadtwerke Nord GmbH – Rechnung" and shown["name"] == ""
    store.edit_gallery(new, store.detail(new)["revision"], "Mein Titel", [])
    assert sheets.propose(store)["documents"][new]["name"] == "Mein Titel"


def test_turned_sheets_stay_turned(store):
    first, second = (
        stack(store, [text], f"{n}.pdf") for n, text in enumerate((DOCTOR[0], POWER[0]))
    )
    with store.connect(True) as db:
        # As if the recognition had turned the second sheet the wrong way before.
        db.execute(
            "UPDATE pages SET source='OCR · automatisch um 180° gedreht' WHERE doc=?",
            (second["id"],),
        )
        for d, angle in ((first, 90), (second, 270)):
            key = f"rotation:{d['id']}:{d['version']}:preview-1"
            db.execute("INSERT INTO settings VALUES (?,?)", (key, str(angle)))
    plan = sheets.Arrangement(
        revisions={d["id"]: d["revision"] for d in (first, second)},
        groups=[[(first["id"], 1), (second["id"], 1)]],
    )
    (new,) = sheets.rearrange(store, plan)["created"]
    with store.connect() as db, pdf.open(store.original(db, new)) as made:
        assert [page.rotation for page in made] == [90, 90]
        assert made.metadata["keywords"].endswith(": 1,2")
    assert process_one(store)
    assert store.detail(new)["job"] == "done" and len(store.detail(new)["pages"]) == 2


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
        with pytest.raises(ValueError, match="genau einmal"):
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


def test_a_refused_proposal_does_not_come_back(store):
    a, b = (stack(store, [text], f"{n}.pdf")["id"] for n, text in enumerate(LETTER))
    assert together(sheets.propose(store)) == [[(a, 1), (b, 1)]]
    with store.connect(True) as db:
        sheets.keep(db, sheets.Kept(documents=[a, b]))
        assert not db.execute("SELECT 1 FROM trash").fetchone()
        assert not db.execute("SELECT 1 FROM events WHERE actor='Nutzer'").fetchone()
    proposal = sheets.propose(store)
    assert together(proposal) == [[(a, 1)], [(b, 1)]]
    assert all(g["unchanged"] for g in proposal["groups"])
    # The owner may still join them by hand.
    proposal["groups"] = [{"pages": [[a, 1], [b, 1]]}]
    assert len(apply(store, proposal)["created"]) == 1


def test_a_sheet_taken_out_stays_apart_from_the_new_document(store):
    a, b, c = (stack(store, [t], f"{n}.pdf")["id"] for n, t in enumerate([*LETTER, POWER[0]]))
    with store.connect(True) as db:
        sheets.keep(db, sheets.Kept(documents=[a, b], out=c))
        assert sheets.parted(db) == {(a, c), (c, a), (b, c), (c, b)}
        with pytest.raises(ValueError):
            sheets.keep(db, sheets.Kept(documents=[a, 999]))
    proposal = sheets.propose(store)
    proposal["groups"] = [{"pages": [[a, 1], [b, 1]]}, {"pages": [[c, 1]]}]
    (new,) = apply(store, proposal)["created"]
    with store.connect() as db:
        assert (c, new) in sheets.parted(db)


def test_a_stack_can_stay_as_it_is(store):
    d = stack(store, [DOCTOR[0], POWER[0]])["id"]
    assert len(sheets.propose(store)["groups"]) == 2
    with store.connect(True) as db:
        db.execute("UPDATE documents SET warning=? WHERE id=?", ("A · " + sheets.SEVERAL, d))
        sheets.keep(db, sheets.Kept(documents=[d]))
        assert db.execute("SELECT warning FROM documents WHERE id=?", (d,)).fetchone()[0] == "A"
        pages = db.execute("SELECT * FROM pages WHERE doc=?", (d,)).fetchall()
        assert sheets.several_warning(db, d, pages) == ""
    assert sheets.propose(store)["groups"][0]["unchanged"]


def test_the_same_form_filled_in_twice_is_two_documents():
    form = (
        "Praxis Beispiel\nPrivatliquidation und Einverständniserklärung\nDiagnose {}\n"
        "Die Durchführung obiger Leistung erfolgt auf meinen eigenen Wunsch nach eingehender "
        "Aufklärung, auch darüber, dass diese Rechnung nicht von der Krankenkasse erstattet "
        "werden kann, weil sie keine vertragliche Leistung entsprechend Gesetzbuch darstellt.\n"
        "Kosten für oben aufgeführte Leistung trage ich selbst, Unterschrift, Datum\n"
    )
    pages = [
        sheets.facts(form.format(x)) | {"doc": n, "original": 1, "style": None, "shape": 1.4}
        for n, x in enumerate(("Ultraschall Brust", "Ultraschall Organe"))
    ]
    groups, _ = sheets.cluster(pages, sheets.rarity(pages))
    assert len(groups) == 2
