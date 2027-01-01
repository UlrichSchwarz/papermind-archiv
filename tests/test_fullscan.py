import json
import time
from io import BytesIO

import pytest
from test_local_ai import ANSWER, LETTER, add, ai, switch  # noqa: F401
from test_portal import ADMIN_PASSWORD, PASSWORD, login
from test_refile import work

from archiv import copies, fullscan, history, processing, summaries
from archiv.local_ai import Assistant, Service, Unavailable
from archiv.portal import AgentPolicy
from archiv.processing import process_one
from archiv.web import make_app, set_password

INVOICE = """Muster Handel GmbH
Rechnung
Rechnungsnummer: RE-4711
Rechnungsdatum: 03.05.2026
Lieferung von Büromaterial und Papier an den Verein
Gesamtbetrag: 119,00 EUR
"""


@pytest.fixture
def scan(store):
    assistant = Assistant(store)
    return fullscan.Scan(store, assistant, summaries.Writer(store, assistant))


@pytest.fixture
def both(ai):  # noqa: F811
    """Answers for the metadata and for the summary, by what is asked."""
    handler = ai.RequestHandlerClass
    ai.details, ai.digest = ANSWER, "Kurz: Sommerfest"
    reply = handler.do_POST

    def do_POST(self):
        read = self.rfile.read
        raw = read(int(self.headers["Content-Length"]))
        ai.answer = ai.details if "katalogisierst" in raw.decode() else ai.digest
        self.rfile = BytesIO(raw)
        reply(self)

    handler.do_POST = do_POST
    return ai


def start(store, *kinds, **more):
    with store.connect(True) as db:
        origin = Service.load(db).origin
        fullscan.start(db, fullscan.Wish(kinds=kinds, origin=origin, **more))


def finish(store, scan):
    for _ in range(200):
        if not (process_one(store) or fullscan.read_step(store) or scan.step()):
            break
    return report(store)


def report(store):
    with store.connect() as db:
        return fullscan.report(db, store.pace)


def entries(store, doc):
    with store.connect() as db:
        found = history.show(db, doc)["events"]
    return [e for e in found if e["action"].startswith("Komplettscan")]


def file(store, doc, **values):
    d = store.detail(doc)
    meta = {k: d[k] for k in ("title", "party", "kind", "day", "reference", "amount", "tags")}
    store.save(doc, meta | {"currency": d["currency"], "due": d["due"]} | values, d["revision"])


def test_everything_and_one_entry_in_the_history(store, both, scan):
    docs = [add(store), add(store, INVOICE)]
    for doc in docs:
        file(store, doc)
    with pytest.raises(ValueError, match="keine KI"):
        start(store, "metadata")
    switch(store, both, model="modell-neu")
    before = [store.detail(doc) for doc in docs]
    start(store, "summary", "ocr", "metadata", which="all")
    with pytest.raises(ValueError, match="schon ein"):
        start(store, "ocr", which="all")
    r = finish(store, scan)
    assert (r["state"], r["left"], r["total"], r["failures"]) == ("done", 0, 2, 0), r
    assert r["counts"] == {"ocr": 2, "metadata": 2, "summary": 2}
    for doc, old in zip(docs, before):
        d = store.detail(doc)
        assert (d["state"], d["title"]) == ("filed", old["title"])
        assert d["version"] == old["version"] + 1 and d["job"] == "done"
        [entry] = entries(store, doc)
        assert entry["action"] == "Komplettscan" and entry["at"] and not entry["owner"]
        for text in ("Text neu erkannt (OCR)", "Metadaten neu gelesen", "KI-Modell: modell-neu"):
            assert text in entry["detail"]
        assert "Zusammenfassung neu geschrieben" in entry["detail"]
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM digests WHERE state='done'").fetchone()[0] == 2
    with pytest.raises(ValueError, match="kein passendes"):
        start(store, "metadata", "summary", "ocr")
    # Another AI has not read anything yet.
    switch(store, both, model="modell-b")
    with store.connect() as db:
        wish = fullscan.Wish(kinds=["ocr", "metadata", "summary"])
        assert fullscan.count(db, wish) == {"documents": 2, "texts": 2}
        assert fullscan.count(db, fullscan.Wish(kinds=["ocr"]))["documents"] == 0


def test_only_what_was_chosen(store, both, scan):
    doc = add(store)
    file(store, doc)
    start(store, "ocr", which="all")
    finish(store, scan)
    assert not both.seen
    assert entries(store, doc)[0]["detail"] == "Text neu erkannt (OCR) · Ohne KI"
    switch(store, both)
    start(store, "summary", scope="filed")
    finish(store, scan)
    assert len(both.seen) == 1 and "Metadaten" not in entries(store, doc)[0]["detail"]
    with pytest.raises(ValueError, match="kein passendes"):
        start(store, "summary", scope="inbox", which="all")


def test_own_values_stay_and_gaps_are_filled(store, both, scan):
    doc = add(store, INVOICE)
    file(store, doc, title="Mein Titel", kind="Beleg", amount="", reference="Eigene 12")
    switch(store, both)
    both.details = ANSWER | {
        "titel": "Rechnung Muster Handel Büromaterial",
        "zusammenfassung": "Rechnung über die Lieferung von Büromaterial und Papier.",
        "typ": "Rechnung",
        "tags": ["Büromaterial"],
        "absender": "Muster Handel GmbH",
        "referenz": "RE-4711",
        "betrag": "119,00",
        "waehrung": "EUR",
    }
    with store.connect(True) as db:
        db.execute("UPDATE documents SET party='' WHERE id=?", (doc,))
    before = store.detail(doc)
    start(store, "metadata")
    finish(store, scan)
    d = store.detail(doc)
    for key in ("title", "kind", "reference", "amount", "tags", "state", "confirmed"):
        assert d[key] == before[key], key
    assert d["party"] == "Muster Handel GmbH" and "Lieferung" in d["summary"]
    changes = {c["field"]: c for c in entries(store, doc)[0]["changes"]}
    assert changes["party"] == {"field": "party", "old": "", "new": "Muster Handel GmbH"}
    assert set(changes) == {"party", "summary"}


def automatic(store, both):
    doc = add(store)
    switch(store, both, model="modell-alt")
    assert Assistant(store).step()
    work(store)
    assert store.detail(doc)["state"] == "filed"
    switch(store, both, model="modell-neu")
    return doc


def test_new_ai_improves_what_papermind_filed_alone(store, both, scan):
    doc = automatic(store, both)
    both.details = ANSWER | {"titel": "Sommerfest am Vereinsheim Muster", "tags": ["Kuchen"]}
    start(store, "metadata")
    finish(store, scan)
    d = store.detail(doc)
    assert (d["state"], d["title"]) == ("filed", "Sommerfest am Vereinsheim Muster")
    assert d["tags"] == ["Kuchen"]
    [entry] = entries(store, doc)
    assert {"title", "tags"} <= {c["field"] for c in entry["changes"]}
    # What the text does not support changes nothing.
    switch(store, both, model="modell-schlecht")
    both.details = ANSWER | {"titel": "Vertrag über eine Waschmaschine", "typ": "Vertrag"}
    start(store, "metadata")
    finish(store, scan)
    assert store.detail(doc)["title"] == d["title"] and store.detail(doc)["kind"] == "Brief"
    assert "Nichts Neues belegt" in entries(store, doc)[0]["detail"]


def test_no_agent_gains_access(store, both, scan):
    doc = automatic(store, both)
    with store.connect(True) as db:
        for name, policy in (("a", {"tag": "Kuchen"}), ("b", {"party": "Muster Verein"})):
            db.execute("INSERT INTO clients VALUES (?,?)", (name, name))
            db.execute(
                "INSERT INTO settings VALUES (?,?)",
                (
                    f"agent_policy/{name}",
                    AgentPolicy(scope="filter", level="text", **policy).model_dump_json(),
                ),
            )
        db.execute("UPDATE documents SET party='' WHERE id=?", (doc,))
    both.details = ANSWER | {"tags": ["Kuchen", "Verein"]}
    start(store, "metadata")
    finish(store, scan)
    assert "Kuchen" not in store.detail(doc)["tags"]
    both.details = ANSWER | {"absender": "Muster Verein"}
    start(store, "metadata", which="all")
    r = finish(store, scan)
    assert store.detail(doc)["party"] == "" and "Agenten" in r["failed"][0]["reason"]


def test_undecided_document_goes_the_usual_way(store, both, scan):
    doc = add(store)
    switch(store, both)
    start(store, "metadata")
    finish(store, scan)
    assert store.detail(doc)["title"] == ANSWER["titel"]
    work(store)
    assert store.detail(doc)["state"] == "filed"


def test_failed_recognition_keeps_the_earlier_text(store, scan, monkeypatch):
    doc = add(store)
    file(store, doc)
    monkeypatch.setattr(processing, "sandbox", lambda *a, **k: 1 / 0)
    start(store, "ocr", which="all")
    r = finish(store, scan)
    d = store.detail(doc)
    assert (d["job"], d["state"], d["version"]) == ("done", "filed", 1)
    assert r["state"] == "done" and r["failed"][0]["step"] == "ocr"
    assert entries(store, doc)[0]["action"] == "Komplettscan ohne Ergebnis"


def test_pause_stop_and_other_ai(store, both, scan):
    docs = [add(store, LETTER + str(n)) for n in range(3)]
    for doc in docs:
        file(store, doc)
    switch(store, both)
    start(store, "summary", "metadata")
    assert scan.step()
    with store.connect(True) as db:
        fullscan.pause(db)
    assert not scan.step() and report(store)["state"] == "paused"
    switch(store, both, model="modell-b")
    with store.connect(True) as db:
        with pytest.raises(ValueError, match="geändert"):
            fullscan.resume(db, "KI-Vorschlag · modell-a")
        fullscan.resume(db, "KI-Vorschlag · modell-b")
    assert scan.step()
    switch(store, both, model="modell-c")
    assert not scan.step()
    r = report(store)
    assert r["state"] == "paused" and "geändert" in r["error"]
    with store.connect(True) as db:
        fullscan.resume(db, "KI-Vorschlag · modell-c")
    assert scan.step()
    with store.connect(True) as db:
        fullscan.stop(db)
    # The newest is complete, the next one half, the last untouched.
    assert [len(entries(store, doc)) for doc in docs] == [0, 1, 1]
    detail = entries(store, docs[2])[0]["detail"]
    assert "modell-a" in detail and "modell-b" in detail
    assert not scan.step() and report(store)["state"] == "stopped"


def test_stop_while_a_document_is_read(store, scan):
    doc = add(store)
    file(store, doc)
    start(store, "ocr", which="all")
    assert fullscan.read_step(store) and store.detail(doc)["job"] == "queued"
    with store.connect(True) as db:
        fullscan.stop(db)
    assert process_one(store) and fullscan.read_step(store) and not fullscan.read_step(store)
    assert store.detail(doc)["job"] == "done" and len(entries(store, doc)) == 1


def test_new_documents_come_first(store, scan):
    old = add(store)
    file(store, old)
    start(store, "ocr", which="all")
    new = store.ingest(BytesIO(INVOICE.encode()), "neu.txt")[0]
    assert process_one(store) and store.detail(new)["job"] == "done"
    assert store.detail(old)["version"] == 1


def test_ai_that_is_away_or_refuses(store, both, scan):
    docs = [add(store, LETTER + str(n)) for n in range(4)]
    for doc in docs:
        file(store, doc)
    switch(store, both)
    start(store, "summary")
    address = both.url
    with store.connect(True) as db:
        Service(active=True, address="http://127.0.0.1:9", model="modell-a").save(db)
    for _ in range(3):
        with pytest.raises(Unavailable):
            scan.step()
    r = report(store)
    assert (r["left"], r["failures"], r["state"]) == (4, 0, "running") and r["waiting"]
    with store.connect(True) as db:
        Service(active=True, address=address, model="modell-a").save(db)
    both.status = 500
    for _ in range(3):
        with pytest.raises(Unavailable):
            scan.step()
        assert scan.step()
    r = report(store)
    assert (r["state"], r["left"], r["failures"]) == ("paused", 1, 3) and "ausgelastet" in r[
        "error"
    ]
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM digests").fetchone()


def test_too_little_text(store, both, scan):
    doc = add(store, "Kurz")
    file(store, doc)
    switch(store, both)
    start(store, "metadata", "summary")
    r = finish(store, scan)
    assert r["state"] == "done" and r["failures"] == 2 and not both.seen
    with pytest.raises(ValueError, match="kein passendes"):
        start(store, "metadata", "summary")


def configure(store, agreed="", **more):
    with store.connect(True) as db:
        fullscan.configure(db, fullscan.Background(active=True, **more), agreed)
    store.pace.rests.clear()


def test_service_works_alone_and_rests(store, both, scan):
    first, second = add(store), add(store, INVOICE)
    file(store, first)
    file(store, second)
    assert not fullscan.service_step(store)
    with pytest.raises(ValueError, match="keine KI"):
        configure(store)
    switch(store, both)
    configure(store, share=25, kinds=["summary"])
    assert fullscan.service_step(store) and report(store)["auto"]
    begun = time.monotonic()
    assert scan.step()
    # A quarter of the time means resting three times as long as working.
    rest, worked = store.pace.rests["ai"] - time.monotonic(), time.monotonic() - begun
    assert 0 < rest < 3 * worked and not scan.step() and len(both.seen) == 1
    store.pace.rests.clear()
    assert scan.step() and report(store)["state"] == "done"
    assert not fullscan.service_step(store)
    store.pace.rests.clear()
    # Everything is up to date, until the owner takes another AI.
    assert not fullscan.service_step(store)
    switch(store, both, model="modell-b")
    store.pace.rests.clear()
    assert fullscan.service_step(store)
    # A scan of the owner replaces it.
    start(store, "ocr", which="all")
    assert not report(store)["auto"]


def test_service_and_online_ai(store):
    doc = add(store)
    file(store, doc)
    with store.connect(True) as db:
        service = Service(
            active=True, online=True, agreed=True, address="https://ki.example", model="m"
        )
        service.save(db)
    with pytest.raises(ValueError, match="stimme"):
        configure(store)
    configure(store, agreed=service.origin)
    with store.connect(True) as db:
        assert fullscan.Background.load(db).allowed(service) == ["ocr", "metadata", "summary"]
        other = service.model_copy(update={"model": "anderes"})
        other.save(db)
        assert fullscan.Background.load(db).allowed(other) == ["ocr"]
        saved = copies.collect(db)
        assert saved.scan_service.agreed == "" and saved.scan_service.active
        old = json.loads(saved.model_dump_json())
        del old["scan_service"]
        copies.restore(db, copies.parse(json.dumps(old)), "alt")
        assert fullscan.Background.load(db).active


def test_pages(store, both):
    doc = add(store)
    file(store, doc)
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    admin = login(app, "archiv", ADMIN_PASSWORD)
    assert admin.get("/api/scan").json()["state"] == "never"
    switch(store, both)
    wish = {"kinds": ["summary"], "origin": "KI-Vorschlag · modell-a"}
    assert admin.post("/api/scan/count", json=wish).json() == {"documents": 1, "texts": 1}
    assert admin.post("/api/scan", json=wish | {"origin": "x"}).status_code == 400
    assert admin.post("/api/scan", json=wish).json()["state"] == "running"
    progress = admin.get("/api/progress").json()
    if progress["kind"] == "twins":
        work(store)
        progress = admin.get("/api/progress").json()
    assert (progress["kind"], progress["total"]) == ("scan", 1)
    assert admin.post("/api/scan/pause", json={}).json()["state"] == "paused"
    origin = {"origin": wish["origin"]}
    assert admin.post("/api/scan/resume", json=origin).json()["state"] == "running"
    assert admin.delete("/api/scan").json()["state"] == "stopped"
    service = {"active": True, "kinds": ["summary"], "share": 50}
    saved = admin.put("/portal/scan-service", json=service)
    assert saved.json()["service"]["share"] == 50, saved.text
    assert admin.put("/portal/scan-service", json=service | {"share": 5}).status_code == 422
    data = {"login": "leser", "role": "reader", "active": True, "password": PASSWORD}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", PASSWORD)
    for path in ("/api/scan", "/portal/scan-service"):
        assert reader.get(path).status_code == 403
    assert reader.post("/api/scan", json=wish).status_code == 403
    assert reader.put("/portal/scan-service", json=service).status_code == 403


def test_owner_empties_a_field(store):
    doc = add(store, INVOICE)
    file(store, doc)
    file(store, doc, amount="")
    with store.connect(True) as db:
        assert fullscan.emptied(db, doc) == {"amount"}


def test_tile_on_the_dashboard(store, both, scan):
    def tile():
        with store.connect() as db:
            return fullscan.overview(db, store.pace)

    docs = [add(store), add(store, INVOICE)]
    for doc in docs:
        file(store, doc)
    assert tile()["state"] == "off" and tile()["last"] is None
    switch(store, both)
    configure(store, share=25, kinds=["summary"])
    assert tile()["state"] == "looking"
    assert fullscan.service_step(store)
    assert (tile()["state"], tile()["left"], tile()["model"]) == ("working", 2, "modell-a")
    assert (tile()["done"], tile()["documents"]) == (0, 2)
    assert scan.step()
    store.pace.rest("ai", 90)
    now = tile()
    assert (now["state"], now["left"], now["day"], now["month"]) == ("resting", 1, 1, 1)
    assert 80 < now["rest"] <= 90 and now["last"] and now["done"] == 1
    # A new run begins with what is left. What is done stays done.
    with store.connect(True) as db:
        fullscan.stop(db)
    store.pace.rests.clear()
    assert fullscan.service_step(store)
    assert (tile()["total"], tile()["done"], tile()["documents"]) == (1, 1, 2)
    store.pace.rests.clear()
    assert scan.step() and tile()["state"] == "idle"
    assert not fullscan.service_step(store) and tile()["state"] == "idle"
    store.pace.rest("service", fullscan.LATER)
    assert tile()["state"] == "later"
    # What the owner starts is not counted.
    start(store, "summary", which="all")
    assert tile()["state"] == "scan" and tile()["now"] is None
    finish(store, scan)
    assert tile()["day"] == 2 and not tile()["running"]
    with store.connect(True) as db:
        db.execute("UPDATE scan_served SET at=at-2*? WHERE doc=?", (fullscan.DAY, docs[0]))
        service = Service.load(db)
        service.model_copy(update={"active": False}).save(db)
    assert (tile()["state"], tile()["day"], tile()["month"]) == ("no_ai", 1, 2)
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    assert admin.get("/api/dashboard").json()["service"]["month"] == 2
