"""What made Papermind slow with a large archive must not come back."""

from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from archiv import fullscan, refile, sheets, stains, web
from archiv.core import change_summary
from archiv.local_ai import CANDIDATES
from archiv.search import search

BIG = {"events", "imports", "suggestions", "grants"}


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT d.id {refile.WAITING}",
        CANDIDATES,
        "SELECT source FROM imports WHERE doc=1 ORDER BY id",
        "SELECT * FROM suggestions WHERE doc=1 AND version=1",
    ],
)
def test_no_question_about_one_document_reads_a_whole_table(store, sql):
    """The background work asks the first two about once a second."""
    with store.connect() as db:
        plan = [r["detail"] for r in db.execute("EXPLAIN QUERY PLAN " + sql)]
    assert any("SEARCH" in step for step in plan)
    assert not [step for step in plan if step.startswith("SCAN") and step.split()[1] in BIG]


def test_excerpts_belong_to_the_hits_that_are_shown(store):
    with store.connect(True) as db:
        for doc in range(1, 61):
            db.execute(
                "INSERT INTO documents(id,sha,name,ext,imported,title) VALUES (?,?,'a','.txt','','a')",
                (doc, str(doc)),
            )
            db.execute("INSERT INTO jobs(doc,state) VALUES (?,'done')", (doc,))
            db.execute("INSERT INTO pages_fts VALUES (?,1,?)", (doc, f"Strom Anfang{doc}"))
            db.execute("INSERT INTO pages_fts VALUES (?,2,?)", (doc, f"Strom Strom Mitte{doc}"))
        change_summary(db, 7, "Kurz: Stromzähler", "Manuell")
        for offset, count in ((0, 50), (50, 10)):
            items = search(db, "strom", offset=offset)["items"]
            assert len(items) == count
            for item in items:
                if item["id"] != 7:
                    assert item["page"] == 2
                    assert item["snippet"] == f"Strom Strom Mitte{item['id']}"
        # Every word of the search finds its own places.
        item = search(db, "strom mitte33")["items"][0]
        assert item["id"] == 33 and item["snippet"] == "Strom Strom Mitte33"
        item = search(db, "stromzähler")["items"][0]
        assert (item["id"], item["page"], item["snippet"]) == (7, None, "Kurz: Stromzähler")


def test_browser_keeps_the_interface_but_no_document(store):
    web.set_password(store, "nur-fuer-diesen-test")
    doc = store.ingest(BytesIO(b"Test"), "a.txt")[0]
    client = TestClient(web.make_app(store, False))
    page = client.get("/login")
    assert page.headers["cache-control"] == "no-store"
    assert f'="/static/{web.STAMP}/style.css"' in page.text and '="/static/style' not in page.text
    kept = client.get(f"/static/{web.STAMP}/style.css")
    assert kept.status_code == 200 and "immutable" in kept.headers["cache-control"]
    # Without the fingerprint or with an earlier one, the next update would not arrive.
    for address in ("/static/style.css", f"/static/{'0' * 16}/style.css"):
        found = client.get(address)
        assert found.text == kept.text and found.headers["cache-control"] == "no-store"
    lost = client.get(f"/static/{web.STAMP}/missing.css")
    assert lost.status_code == 404 and lost.headers["cache-control"] == "no-store"
    for address in (f"/static/{web.STAMP}/../web.py", f"/static/{web.STAMP}/%2e%2e/web.py"):
        assert client.get(address).status_code in (401, 404)
    data = {"username": "archiv", "password": "nur-fuer-diesen-test"}
    client.post("/login", data=data)
    for address in ("/", "/language.js", "/api/documents", f"/api/documents/{doc}/file/original"):
        answer = client.get(address)
        assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"


def test_the_warnings_are_found_without_the_text_of_the_pages(store):
    """The dashboard asks for them, and a warning stands behind the whole text of its page."""
    with store.connect() as db:
        sqls = []
        db.set_trace_callback(sqls.append)
        fullscan.plan(db, fullscan.Wish(kinds=["ocr"]), None)
        db.set_trace_callback(None)
        for sql in (next(s for s in sqls if "flawed" in s), f"SELECT d.id {stains.WAITING}"):
            steps = [r["detail"] for r in db.execute("EXPLAIN QUERY PLAN " + sql)]
            assert any("COVERING INDEX pages_with_warning" in step for step in steps)


def test_sheets_are_compared_again_only_after_a_change(store, monkeypatch):
    calls = []
    compose = sheets.compose
    monkeypatch.setattr(sheets, "compose", lambda *a: calls.append(1) or compose(*a))
    first = sheets.propose(store)
    first["groups"].append("changed by the caller")
    assert sheets.propose(store)["groups"] == [] and len(calls) == 1
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO documents(id,sha,name,ext,imported,title) VALUES (1,'1','a.pdf','.pdf','','a')"
        )
        db.execute("INSERT INTO jobs(doc,state) VALUES (1,'done')")
        db.execute("INSERT INTO imports(source,doc,at) VALUES ('Scanner-Test',1,'')")
        db.execute("INSERT INTO pages SELECT id,version,1,'Strom','OCR','' FROM documents")
    assert list(sheets.propose(store)["documents"]) == [1] and len(calls) == 2
    with store.connect(True) as db:
        db.execute("UPDATE pages SET text='Gas' WHERE doc=1")
    assert sheets.propose(store)["documents"][1]["labels"] == ["Gas"] and len(calls) == 3
