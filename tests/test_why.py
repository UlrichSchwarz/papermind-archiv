from io import BytesIO

from fastapi.testclient import TestClient

from archiv import refile
from archiv.core import event
from archiv.web import make_app, set_password


def test_inbox_reasons(store):
    password = "nur-fuer-diesen-test"
    set_password(store, password)
    docs = [store.ingest(BytesIO(b"Beleg %d" % n), f"{n}.txt")[0] for n in range(6)]
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done'")
        db.execute("UPDATE documents SET warning='Mögliche Dublette' WHERE id IN (?,?)", docs[:2])
        db.execute("UPDATE documents SET state='held' WHERE id=?", (docs[2],))
        db.execute("UPDATE documents SET state='filed' WHERE id=?", (docs[4],))
        db.execute("INSERT INTO trash(doc) VALUES (?)", (docs[5],))
    with TestClient(make_app(store, False), base_url="http://127.0.0.1:8741") as client:
        assert client.get("/api/inbox/reasons").status_code == 401
        client.post("/login", data={"username": "archiv", "password": password})
        found = client.get("/api/inbox/reasons").json()
        assert [(r["title"], r["count"]) for r in found["reasons"]] == [
            ("Vielleicht doppelt vorhanden", 2),
            ("Zurückgestellt", 1),
            ("Bestätigung ausstehend", 1),
        ]
        assert client.get("/api/catalog").json()["inbox"] == 4
        assert not found["ai"] and not found["rules"]
        with store.connect(True) as db:
            for age in ("-1 days", "-40 days"):
                db.execute(
                    "INSERT INTO events(doc,action,at) VALUES (?,'KI-Ablage automatisch',datetime('now',?))",
                    (docs[4], age),
                )
            for active, auto in ((1, 1), (1, 0), (0, 1)):
                db.execute(
                    "INSERT INTO rules(phrase,field,value,auto,active) VALUES ('Strom','tags','E',?,?)",
                    (auto, active),
                )
        found = client.get("/api/inbox/reasons").json()
        assert (found["ai"], found["ai_recent"], found["rules"]) == (True, 1, 1)
        assert found["strict"] == 0
        with store.connect(True) as db:
            event(db, docs[3], "KI-Prüfung erforderlich", "kind")
        assert client.get("/api/inbox/reasons").json()["strict"] == 1
        with store.connect(True) as db:
            refile.tolerate(db, True)
        assert client.get("/api/inbox/reasons").json()["strict"] == 0
