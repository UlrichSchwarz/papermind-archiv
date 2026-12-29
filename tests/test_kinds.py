from io import BytesIO

from test_archive import add
from test_portal import ADMIN_PASSWORD, login

from archiv import intake, kinds
from archiv.processing import CONFLICT, process_one
from archiv.web import ai_reviews, make_app, set_password

FORM = """Muster Personal GmbH
Vertrag Zeitarbeit
Abrechnung der Bezüge für {month}
Personalnummer Steuerklasse Konfession Krankenkasse Kinderfreibetrag
Lohnart Bezeichnung Einheit Menge Faktor Prozentsatz Betrag
Stundenlohn {hours} Überstundenzuschlag {extra}
Gesamtbrutto Lohnsteuer Solidaritätszuschlag Rentenversicherung
Pflegeversicherung Arbeitslosenversicherung Auszahlungsbetrag {amount}"""
CONTRACT = """Muster Personal GmbH
Vertrag
Zwischen den Parteien wird folgendes Arbeitsverhältnis vereinbart.
Die Probezeit beträgt sechs Monate. Der Urlaub richtet sich nach dem Tarif.
Die Kündigung bedarf der Schriftform. Der Stundenlohn wird monatlich gezahlt.
Nebenabreden bestehen keine. Änderungen gelten nur schriftlich."""


def slip(month, number, extra=""):
    text = FORM.format(month=month, hours=100 + number, extra=number, amount=2000 + 7 * number)
    return (text + extra).encode()


def fill(store):
    ids = [
        add(store, slip(month, i), month + ".txt")["id"]
        for i, month in enumerate(("Januar", "Februar", "März", "April"), 1)
    ]
    return ids, add(store, CONTRACT.encode(), "Arbeitsvertrag.txt")["id"]


def apply(store, items, kind="Lohnabrechnung"):
    with store.connect(True) as db:
        return kinds.assign(db, {i["id"]: i["revision"] for i in items}, kind)


def alike(store, doc, kind="Lohnabrechnung"):
    with store.connect() as db:
        return kinds.similar(db, doc, kind)


def test_type_for_similar_documents_only(store):
    ids, contract = fill(store)
    assert {store.detail(i)["kind"] for i in [*ids, contract]} == {"Vertrag"}
    items = alike(store, ids[0])
    assert {i["id"] for i in items} == set(ids[1:])
    assert apply(store, items) == {"changed": 3, "kind": "Lohnabrechnung"}
    for doc in ids[1:]:
        d = store.detail(doc)
        assert d["kind"] == "Lohnabrechnung" and d["state"] == "inbox" and not d["confirmed"]
        assert d["title"] == "Muster Personal GmbH · Lohnabrechnung"
    assert store.detail(contract)["kind"] == "Vertrag"
    assert not alike(store, ids[0], "lohnabrechnung")


def test_confirmed_and_deleted_documents(store):
    ids, _ = fill(store)
    d = store.detail(ids[1])
    store.save(ids[1], d, d["revision"])
    with store.connect(True) as db:
        db.execute("INSERT INTO trash(doc) VALUES (?)", (ids[2],))
    assert {i["id"]: i["chosen"] for i in alike(store, ids[0])} == {ids[1]: 1, ids[3]: 0}


def test_own_type_survives_a_new_recognition(store):
    ids, _ = fill(store)
    twofold = add(store, slip("Mai", 5, "\nBescheid"), "Mai.txt")
    assert CONFLICT in twofold["warning"]
    apply(store, alike(store, ids[0]))
    assert not store.detail(twofold["id"])["warning"]
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued' WHERE doc=?", (twofold["id"],))
    assert process_one(store)
    d = store.detail(twofold["id"])
    assert d["version"] == 2 and d["kind"] == "Lohnabrechnung" and not d["warning"]
    assert d["title"] == "Muster Personal GmbH · Lohnabrechnung"


def test_own_type_answers_the_question_of_the_ai(store):
    ids, _ = fill(store)
    with store.connect(True) as db:
        for doc, reason in ((ids[1], "conflict"), (ids[2], "content")):
            db.execute(
                "INSERT INTO events(doc,action,detail) VALUES (?,'KI-Prüfung erforderlich',?)",
                (doc, reason),
            )
    apply(store, alike(store, ids[0]))
    with store.connect() as db:
        assert ai_reviews(db, ids) == {ids[1]: "", ids[2]: "content"}


def test_all_or_nothing_over_the_web(store):
    ids, _ = fill(store)
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = f"/api/documents/{ids[0]}/alike"
    items = admin.get(url, params={"kind": "Lohnabrechnung"}).json()["items"]
    revisions = {i["id"]: i["revision"] for i in items}
    stale = {**revisions, ids[3]: revisions[ids[3]] - 1}
    body = {"kind": "Lohnabrechnung", "revisions": stale}
    assert admin.post("/api/kinds", json=body).status_code == 400
    assert {store.detail(i)["kind"] for i in ids} == {"Vertrag"}
    assert admin.post("/api/kinds", json=body | {"revisions": revisions}).json()["changed"] == 3
    assert admin.get("/api/documents/999/alike?kind=x").status_code == 404


def test_repeat_the_recognition_of_the_inbox(store):
    ids, contract = fill(store)
    held = store.detail(ids[0])
    own = {"party": "Eigener Absender", "kind": "Lohnabrechnung", "day": "2016-09-13"}
    store.save(ids[0], held | own, held["revision"], "held", "Später")
    filed = store.detail(ids[1])
    store.save(ids[1], filed, filed["revision"])
    locked, _ = store.ingest(BytesIO(b"Unbekannt"), "fremd.txt", trusted=False)
    with store.connect(True) as db:
        db.execute("UPDATE documents SET kind='Vorschlag',day='2020-01-01' WHERE id=?", (ids[2],))
        db.execute("INSERT INTO trash(doc) VALUES (?)", (ids[3],))
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    assert admin.get("/api/catalog").json()["repeatable"] == 3
    assert admin.post("/api/inbox/retry").json() == {"count": 3}
    assert admin.post("/api/inbox/retry").json() == {"count": 0}
    while process_one(store):
        pass
    versions = [store.detail(i)["version"] for i in (*ids, contract, locked)]
    assert versions == [2, 1, 2, 1, 2, 0]
    d = store.detail(ids[0])
    assert {k: d[k] for k in own} == own and d["state"] == "held" and d["note"] == "Später"
    # The text names a type but no date.
    d = store.detail(ids[2])
    assert (d["kind"], d["day"]) == ("Vertrag", "2020-01-01")


def test_file_the_whole_inbox_unseen(store):
    ids, contract = fill(store)
    for doc, action, note in ((ids[1], "held", "Später"), (ids[2], "filed", "")):
        d = store.detail(doc)
        store.save(doc, d, d["revision"], action, note)
    twofold = add(store, slip("Mai", 5, "\nBescheid"), "Mai.txt")["id"]
    store.ingest(BytesIO(b"Unbekannt"), "fremd.txt", trusted=False)
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    found = admin.get("/api/inbox/ready").json()
    assert found["left"] == 2 and admin.get("/api/catalog").json()["ready"] == 4
    noted = {i["id"]: i["noted"] for i in found["items"]}
    assert noted == {ids[0]: 0, ids[3]: 0, contract: 0, twofold: 1}
    revisions = {i["id"]: i["revision"] for i in found["items"]}
    d = store.detail(contract)
    store.edit_gallery(contract, d["revision"], "Eigener Titel", [])
    body = {"revisions": revisions | {ids[1]: 1}}
    assert admin.post("/api/inbox/file", json=body).json() == {"count": 3}
    states = [store.detail(i)["state"] for i in (*ids, contract, twofold)]
    assert states == ["filed", "held", "filed", "filed", "inbox", "filed"]
    d = store.detail(twofold)
    assert d["confirmed"] and d["kind"] in ("Vertrag", "Bescheid")
    assert {s["decision"] for s in d["suggestions"]} == {"accepted", "rejected"}
    # Nobody looked at these types, so a correction still includes them.
    chosen = {i["id"]: i["chosen"] for i in alike(store, twofold)}
    assert chosen[ids[2]] == 1 and chosen[ids[0]] == chosen[ids[3]] == 0
    with store.connect() as db:
        assert (
            db.execute("SELECT count(*) FROM events WHERE action=?", (intake.UNSEEN,)).fetchone()[0]
            == 3
        )
