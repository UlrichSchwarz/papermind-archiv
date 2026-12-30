from io import BytesIO

from test_checks import client, scan
from test_refile import waiting, work

from archiv import causes, edits, local_ai, sheets, stains
from archiv.core import event
from archiv.local_ai import Assistant, Service
from archiv.processing import CONFLICT, process_one
from archiv.web import ai_reviews

OFFICE = "Muster Amt\nHinweis zur Gebühr, Stundenlohn und Auszahlungsbetrag für August beachten. "


def test_inbox_by_cause(store):
    docs = [waiting(store, OFFICE + f"Blatt {n}", "Bescheid", "Hinweis") for n in range(6)]
    work(store)
    with store.connect(True) as db:
        both = stains.TURNED + " · " + CONFLICT
        db.execute("UPDATE documents SET warning=? WHERE id=?", ("S. 1 " + both, docs[0]))
        db.execute("UPDATE documents SET warning=? WHERE id=?", (sheets.SEVERAL, docs[1]))
        event(db, docs[2], "KI-Prüfung erforderlich", "excerpt")
        event(db, docs[3], "KI-Prüfung erforderlich", "content")
        db.execute("UPDATE jobs SET state='queued' WHERE doc=?", (docs[4],))
        db.execute("UPDATE jobs SET state='error' WHERE doc=?", (docs[5],))
        # Only the notice counts here, not the verdict that was there before.
        db.execute("DELETE FROM events WHERE doc IN (?,?) AND detail='kind'", docs[:2])
    with store.connect() as db:
        found, busy = causes.groups(db, ai_reviews)
    assert found == {
        "failed": [docs[5]],
        "conflict": [docs[0]],
        "turned": [docs[0]],
        "several": [docs[1]],
        "doubt": [docs[3]],
        "long": [docs[2]],
    }
    assert busy == 1
    web = client(store)
    answer = web.get("/api/inbox/reasons").json()
    assert answer["busy"] == 1 and {"key": "turned", "count": 1} in answer["causes"]
    listed = web.get("/api/documents", params={"view": "inbox", "cause": "turned"}).json()
    assert [d["id"] for d in listed["items"]] == [docs[0]]
    assert web.get("/api/documents", params={"cause": "quatsch"}).status_code == 400
    # Filing and reading again concern only the chosen cause.
    ready = web.get("/api/inbox/ready", params={"cause": "long"}).json()
    assert [d["id"] for d in ready["items"]] == [docs[2]] and ready["left"] == 0
    assert web.post("/api/inbox/retry?cause=failed").json() == {"count": 1}
    assert store.detail(docs[5])["job"] == "queued" and store.detail(docs[3])["job"] == "done"


def test_ai_is_asked_again_for_one_cause(store):
    doubt = waiting(store, OFFICE, "Bescheid", "Hinweis", "content")
    other = waiting(store, OFFICE + "zwei", "Bescheid", "Hinweis", "kind")
    with store.connect(True) as db:
        db.execute("INSERT INTO filing_checks SELECT id,version,3 FROM documents")
        service = Service(active=True, address="http://127.0.0.1:1", model="m")
        service.save(db)
    web = client(store)
    body = {"origin": service.origin, "cause": "doubt"}
    assert web.post("/api/inbox/ask", json=body).json() == {"count": 1}
    with store.connect() as db:
        assert [r[0] for r in db.execute("SELECT doc FROM ai_requests")] == [doubt] != [other]


def test_correcting_a_page_is_no_decision(store, monkeypatch):
    """After the correction, the document goes on like any other."""
    doc, _ = store.ingest(BytesIO(scan(0, None)), "leer.pdf", "Import", trusted=True)
    process_one(store)
    with store.connect(True) as db:
        Service(active=True, address="http://127.0.0.1:1", model="m").save(db)
        event(db, doc, "KI-Scan eingeordnet", "Alt")
        db.execute(
            "INSERT INTO check_finds(doc,page,kind,detail,turn,sure,version) VALUES (?,2,'blank','',0,1,1)",
            (doc,),
        )
    chosen = {"items": [{"doc": doc, "page": 2, "kind": "blank"}]}
    assert client(store).post("/api/checks/fix", json=chosen).json()["count"] == 1
    process_one(store)
    assert stains.NO_TEXT not in store.detail(doc)["warning"]
    with store.connect() as db:
        version = store.detail(doc)["version"]
        text = " ".join(p["text"] for p in edits.pages(db, doc, version))
    words = [w for w in text.split() if len(w) > 4 and w.isalpha()][:4]
    answer = {
        "title": " ".join(words),
        "summary": "Inhalt: " + " ".join(words),
        "kind": "Brief",
        "tags": [words[0]],
        "fields": {},
    }
    asked = []
    monkeypatch.setattr(local_ai, "ask", lambda *a, **k: asked.append(1) or answer)
    assert Assistant(store).step() and asked
    with store.connect(True) as db:
        assert db.execute(
            "SELECT 1 FROM events WHERE doc=? AND action=?", (doc, edits.HIDDEN)
        ).fetchone()
    work(store)
    with store.connect() as db:
        # It was judged. An own entry of the owner would have stopped that.
        assert db.execute("SELECT 1 FROM filing_checks WHERE doc=?", (doc,)).fetchone()
