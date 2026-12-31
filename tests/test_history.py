import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from io import BytesIO

import pymupdf
import pytest
from PIL import Image
from test_archive import document
from test_portal import ADMIN_PASSWORD, login

from archiv import history, transfer
from archiv.core import event
from archiv.processing import process_one
from archiv.web import make_app, set_password

WRITTEN = datetime(2021, 3, 4, 5, 6, 7, tzinfo=UTC)


def pdf(created="D:20190203040506+01'00'", changed="D:20200102"):
    with pymupdf.open(stream=document()) as doc:
        doc.set_metadata({"creationDate": created, "modDate": changed})
        return doc.tobytes()


def office():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as f:
        f.writestr(
            "docProps/core.xml",
            '<cp:coreProperties><dcterms:created xsi:type="dcterms:W3CDTF">2018-05-06T07:08:09Z'
            "</dcterms:created><dcterms:modified>2018-05-07T07:08:09Z</dcterms:modified>"
            "</cp:coreProperties>",
        )
    return out.getvalue()


def photo():
    exif = Image.Exif()
    exif[0x0132] = "2017:01:03 10:00:00"
    exif.get_ifd(0x8769)[0x9003] = "2017:01:02 09:00:00"
    out = io.BytesIO()
    Image.new("RGB", (60, 60), "white").save(out, "JPEG", exif=exif)
    return out.getvalue()


def mail():
    message = EmailMessage()
    message["Date"] = "Tue, 05 Jan 2016 12:00:00 +0100"
    message.set_content("Hallo")
    return message.as_bytes()


def settled(store):
    """The recognition itself is not part of these tests."""
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done'")


@pytest.mark.parametrize(
    ("name", "data", "made", "altered"),
    [
        ("a.pdf", pdf(), "2019-02-03T04:05:06+01:00", "2020-01-02"),
        ("leer.pdf", pdf("", ""), "", ""),
        # A device whose clock was never set, and one that is ahead.
        ("uhr.pdf", pdf("D:19700101000000Z", "D:29990101000000Z"), "", ""),
        ("a.docx", office(), "2018-05-06T07:08:09+00:00", "2018-05-07T07:08:09+00:00"),
        ("a.jpg", photo(), "2017-01-02T09:00:00", "2017-01-03T10:00:00"),
        ("a.eml", mail(), "2016-01-05T12:00:00+01:00", ""),
        ("a.txt", b"Text", "", ""),
        ("kaputt.docx", b"kein Archiv", "", ""),
    ],
)
def test_dates_inside_the_file(store, name, data, made, altered):
    doc, _ = store.ingest(BytesIO(data), name)
    assert not history.check_next(store)
    settled(store)
    assert history.check_next(store)
    assert not history.check_next(store)
    with store.connect() as db:
        found = history.dates(db, doc)
    assert (found["made"], found["altered"], found["read"]) == (made, altered, True)


def test_unconfirmed_and_removed_files_are_not_opened(store):
    store.ingest(BytesIO(pdf()), "fremd.pdf", trusted=False)
    doc, _ = store.ingest(BytesIO(b"weg"), "weg.txt")
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done' WHERE doc=?", (doc,))
        db.execute("INSERT INTO trash(doc) VALUES (?)", (doc,))
    assert not history.check_next(store)


def test_file_date_of_the_import(store):
    doc, _ = store.ingest(BytesIO(b"Text"), "a.txt")

    def modified():
        with store.connect() as db:
            return history.dates(db, doc)["modified"]

    assert modified() == ""
    future = (datetime.now(UTC) + timedelta(days=30)).timestamp()
    for wrong in (0, -5, 1000, future, 1e30):
        store.ingest(BytesIO(b"Text"), "a.txt", modified=wrong)
        assert modified() == ""
    # The same file once more adds the date. Another copy does not replace it.
    settled(store)
    history.check_next(store)
    store.ingest(BytesIO(b"Text"), "a.txt", modified=WRITTEN.timestamp())
    assert modified() == WRITTEN.isoformat()
    store.ingest(BytesIO(b"Text"), "a.txt", modified=WRITTEN.timestamp() + 99)
    assert modified() == WRITTEN.isoformat()


def test_history_of_a_document(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    client = login(app, "archiv", ADMIN_PASSWORD)
    stamp = str(int(WRITTEN.timestamp() * 1000))
    doc = client.post(
        "/api/documents",
        files={"file": ("a.pdf", document())},
        data={"trusted": "true", "modified": stamp},
    ).json()["id"]
    url = f"/api/documents/{doc}"
    first = client.get(url).json()["dates"]
    assert first["modified"] == WRITTEN.isoformat()
    assert (first["way"], first["changed"], first["read"]) == ("Hochgeladen", "", False)

    assert process_one(store)
    d = client.get(url).json()
    assert d["dates"]["changed"] and not d["dates"]["by_owner"]
    form = {k: d[k] for k in ("party", "kind", "day", "reference", "amount", "currency", "due")}
    answer = client.put(
        url,
        json=form
        | {"title": "Neu", "tags": ["Auto"], "revision": d["revision"], "state": "filed"}
        | {"summary": "Kurz", "note": ""},
    )
    assert answer.status_code == 200 and answer.json()["dates"]["by_owner"]
    with store.connect(True) as db:
        event(db, doc, "get_document", actor="Helfer")
        event(db, doc, "Freigabe text", "Helfer", "Nutzer")
        event(db, doc, "KI-Prüfung erforderlich", "kind")

    found = client.get(url + "/history").json()
    assert found["agents"][0]["name"] == "Helfer" and found["agents"][0]["count"] == 1
    review, access, edited, read, stored = found["events"]
    assert "Prüfe den Typ" in review["detail"]
    assert access["action"] == "Freigabe geändert"
    assert access["detail"] == "Helfer · Metadaten und Text"
    changes = {c["field"]: c for c in edited["changes"]}
    assert edited["owner"] and changes["title"] == {
        "field": "title",
        "old": d["title"],
        "new": "Neu",
    }
    assert "Auto" in changes["tags"]["new"] and changes["state"]["new"] == "Abgelegt"
    assert changes["summary"] == {"field": "summary"}
    assert read["action"] == "Verarbeitet" and any(c["field"] == "party" for c in read["changes"])
    assert stored["action"] == "Gespeichert" and datetime.fromisoformat(stored["at"]).tzinfo
    # Neither the access nor the question of the AI has changed the document.
    assert found["dates"]["changed"] == edited["at"]
    assert client.get("/api/documents/999/history").status_code == 404

    client.put("/portal/account", json={"login": "leser", "role": "reader", "active": True}
               | {"password": "ein-langes-passwort", "create": True})  # fmt: skip
    reader = login(app, "leser", "ein-langes-passwort")
    assert reader.get(url + "/history").status_code == 403


def test_older_archive_and_export(store, tmp_path):
    doc, _ = store.ingest(BytesIO(b"Text"), "a.txt", modified=WRITTEN.timestamp())
    with store.connect(True) as db:
        event(db, doc, "Bearbeitet", "filed", "Nutzer")
        shown = history.show(db, doc)
    # Events from before keep no values.
    assert shown["events"][0]["detail"] == "Abgelegt" and not shown["events"][0]["changes"]
    transfer.export(store, tmp_path / "export")
    transfer.reimport(tmp_path / "export", tmp_path / "neu")
    from archiv.core import Archive

    with Archive(tmp_path / "neu").connect() as db:
        assert history.dates(db, doc)["modified"] == WRITTEN.isoformat()


def test_dates_from_the_sandbox_are_checked():
    for wrong in (None, 5, "<b>", "2020-13-01", "0001-01-01T00:00:00+23:59", "2020-01-01" * 9):
        assert history.written(wrong) == ""
    assert history.written(json.loads('"2020-01-01T00:00:00"')) == "2020-01-01T00:00:00"
