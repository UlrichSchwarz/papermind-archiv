import errno
import hashlib
import json
import os
import sys
import time
from io import BytesIO
from pathlib import Path

import pymupdf as pdf
import pyrage
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from archiv.core import Archive, checksum
from archiv.extract import heif_photo, image_pdf
from archiv.processing import process_one
from archiv.scanner import scan
from archiv.search import search
from archiv.transfer import backup, export, paperless, restore, verify
from archiv.web import digest, make_app, set_password

TEXT = """Stadtwerke Nord
Rechnung
Rechnungsnummer: SW-2026-0314
Rechnungsdatum: 14.03.2026
Fällig am: 01.04.2026"""
MORE = """Stromlieferung im Februar
Gesamtbetrag 84,20 EUR"""


def document(text=TEXT, more=MORE, mode="digital"):
    doc = pdf.open()
    for i, body in enumerate([text] + ([more] if more else [])):
        page = doc.new_page()
        page.insert_text((55, 90), body, fontsize=18)
        if mode == "scan" or (mode == "mixed" and i == 1) or mode == "hybrid":
            image = page.get_pixmap(matrix=pdf.Matrix(2.5, 2.5)).tobytes()
            doc.delete_page(i)
            page = doc.new_page()
            page.insert_image(page.rect, stream=image)
            if mode == "hybrid":
                page.insert_text((50, 760), "Elektronisch erstellt", fontsize=12)
    return doc.tobytes()


def add(store, data=None, name="Eingang.pdf"):
    doc, status = store.ingest(BytesIO(data if data is not None else document()), name)
    assert status == "Gespeichert"
    assert process_one(store)
    return store.detail(doc)


def test_ocr_and_version(store):
    data = document(mode="mixed")
    d = add(store, data)
    assert d["job"] == "done", d
    assert [p["source"] for p in d["pages"]] == ["Digital", "OCR"]
    assert d["party"] == "Stadtwerke Nord" and d["kind"] == "Rechnung"
    assert d["day"] == "2026-03-14" and d["due"] == "2026-04-01"
    assert d["amount"] == "84,20" and d["tags"] == ["Wohnen"]
    assert store.ingest(BytesIO(data), "Anders.pdf") == (d["id"], "Duplikat")
    with store.connect() as db:
        assert store.original(db, d["id"]).read_bytes() == data
        for query in (
            "SW-2026-0314",
            "SW 2026 0314",
            "Stadtwerke Strom",
            "Stromlieferung",
            "84,20",
        ):
            hit = search(db, query)
            assert hit["total"] == 1, query
        assert search(db, "Stromlieferung")["items"][0]["page"] == 2
        assert search(db, year="2025")["total"] == 0
        assert search(db, tag="Wohnen", kind="Rechnung", year="2026")["total"] == 1
    store.save(1, {**d, "party": "Korrektur", "tags": []}, d["revision"])
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued'")
    process_one(store)
    d = store.detail(1)
    assert d["versions"] == [2, 1] and d["party"] == "Korrektur" and not d["tags"]
    assert any(s["decision"] == "rejected" for s in d["suggestions"])
    with pytest.raises(ValueError):
        store.save(1, d, 0)


def test_hybrid(store):
    d = add(store, document(more=None, mode="hybrid"))
    assert d["job"] == "done", d
    with store.connect() as db:
        assert search(db, "Elektronisch Stadtwerke")["total"] == 1


def test_conflict(store):
    d = add(store, document(TEXT.replace("Rechnung\n", "Mahnung\n"), "Rechnungsdatum: 01.02.2025"))
    assert d["kind"] == "Mahnung" and d["warning"]
    assert len([s for s in d["suggestions"] if s["field"] == "day"]) == 2


def test_scanner(store, monkeypatch):
    folder = store.home / "testeingang"
    folder.mkdir()
    with pytest.raises(RuntimeError):
        scan(store, folder)
    sub = folder / "alt"
    sub.mkdir()
    data = document()
    old = time.time() - 600
    for p in [
        folder / "alt.PDF",
        folder / "jung.pdf",
        folder / "falsch.pdf",
        sub / "alt.pdf",
        folder / "test.jpg",
    ]:
        p.write_bytes(data if p.name != "falsch.pdf" else b"incomplete")
        if p.name != "jung.pdf":
            os.utime(p, (old, old))
    result = scan(store, folder, test_directory=True)
    assert len(result) == 2 and sum(i[0] is not None for i in result) == 1
    assert (folder / "alt.PDF").exists()
    scan(store, folder, test_directory=True, consume=True)
    assert not (folder / "alt.PDF").exists()
    assert (
        (sub / "alt.pdf").exists()
        and (folder / "jung.pdf").exists()
        and (folder / "falsch.pdf").exists()
    )
    assert verify(store.home) == 1
    p = folder / "alt.PDF"
    p.write_bytes(document("Zweite Datei"))
    os.utime(p, (old, old))
    original = store.ingest

    def interrupt(*args, **kwargs):
        raise OSError("Abbruch")

    monkeypatch.setattr(store, "ingest", interrupt)
    scan(store, folder, test_directory=True, consume=True)
    assert p.exists()
    monkeypatch.setattr(store, "ingest", original)
    scan(store, folder, test_directory=True, consume=True)
    assert verify(store.home) == 2


@pytest.mark.skipif(sys.platform == "darwin", reason="Dateinamen sind dort immer UTF-8")
def test_scanner_accepts_names_in_an_old_encoding(store):
    folder = store.home / "testeingang"
    folder.mkdir()
    for name, data in ((b"R\xfcckgabe.pdf", document()), (b"d\xe4mlich.pdf", b"defekt")):
        path = os.fsencode(folder) + b"/" + name
        with open(path, "wb") as f:
            f.write(data)
        os.utime(path, (time.time() - 600,) * 2)
    result = scan(store, folder, test_directory=True, consume=True)
    assert sorted(doc is not None for doc, _ in result) == [False, True]
    assert store.detail(1)["name"] == "R\ufffdckgabe.pdf"
    assert [p.name for p in folder.iterdir()] == [os.fsdecode(b"d\xe4mlich.pdf")]


def test_backup(store, tmp_path):
    d = add(store)
    key = pyrage.x25519.Identity.generate()
    target = tmp_path / "backup.age"
    secret = tmp_path / "key"
    secret.write_text(str(key))
    backup(store, target, str(key.to_public()))
    assert restore(target, tmp_path / "copy", secret) == 1
    copy = Archive(tmp_path / "copy")
    assert copy.detail(1) == d
    with copy.connect() as db:
        assert checksum(copy.original(db, 1)) == d["sha"]
        assert search(db, "Strom")["total"] == 1
    export(copy, tmp_path / "portable")
    assert json.loads((tmp_path / "portable" / "dokumente.json").read_text())[0]["pages"][0][
        "text"
    ].startswith("Stadtwerke")
    with pytest.raises(ValueError):
        restore(target, store.home, secret)


def test_invalid(store):
    d = add(store, b"broken")
    assert d["job"] == "error" and d["error"]
    assert verify(store.home) == 1
    protected = pdf.open(stream=document(), filetype="pdf").tobytes(
        encryption=pdf.PDF_ENCRYPT_AES_256, owner_pw="abc", user_pw="abc"
    )
    d = add(store, protected)
    assert "Passwort" in d["error"]


def test_exportimport(store, tmp_path):
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    data = document()
    (export_dir / "input.pdf").write_bytes(data)
    (export_dir / "derived.pdf").write_bytes(document())
    manifest = [
        {"model": "documents.tag", "pk": 16, "fields": {"name": "Altbestand"}},
        {"model": "documents.correspondent", "pk": 9, "fields": {"name": "Testfirma"}},
        {
            "model": "documents.document",
            "pk": 3041,
            "__exported_file_name__": "input.pdf",
            "__exported_archive_name__": "derived.pdf",
            "fields": {
                "correspondent": 9,
                "content": "Alttext",
                "title": "Test Titel",
                "created": "2025-11-30",
                "tags": [16],
                "checksum": hashlib.sha256(data).hexdigest(),
            },
        },
    ]
    (export_dir / "manifest.json").write_text(json.dumps(manifest))
    assert paperless(store, export_dir)["imported"] == 0
    assert paperless(store, export_dir, True)["imported"] == 1
    assert paperless(store, export_dir, True)["existing"] == 1
    d = store.detail(1)
    assert (
        d["party"] == "Testfirma"
        and d["legacy_id"] == 3041
        and d["tags"] == ["Altbestand"]
        and "archive" in d["files"]
    )
    with store.connect() as db:
        assert search(db, "Alttext")["total"] == 1
        assert search(db, "Alttext")["items"][0]["page"] is None
    assert process_one(store)
    assert len(store.detail(1)["pages"]) == 2
    with store.connect() as db:
        assert search(db, "Alttext")["items"][0]["page"] is None
        assert search(db, "Stromlieferung")["items"][0]["page"] == 2


def test_access_and_web(store):
    set_password(store, "LokalerTest_12345")
    client = TestClient(make_app(store, False))
    assert client.get("/api/catalog").status_code == 401
    credentials = {"username": "archiv", "password": "LokalerTest_12345"}
    for invalid in [
        {"password": credentials["password"]},
        {**credentials, "username": "falsch"},
        {**credentials, "password": "falsch"},
    ]:
        response = client.post("/login", data=invalid)
        assert response.status_code == 401
        assert credentials["password"] not in response.text
        assert client.get("/api/catalog").status_code == 401
    assert client.post("/login", data=credentials).status_code == 200
    assert client.get("/api/documents/1").status_code == 404
    assert client.post("/api/documents/1/retry").status_code == 403
    from re import search as match

    csrf = match('name="csrf" content="([^"]+)"', client.get("/").text)[1]
    h = {"X-CSRF": csrf}
    assert (
        client.post("/api/documents", files={"file": ("a.pdf", document())}, headers=h).json()["id"]
        == 1
    )
    assert store.detail(1)["job"] == "quarantine"
    assert client.post("/api/documents/1/retry", headers=h).status_code == 200
    process_one(store)
    d = store.detail(1)
    assert (
        client.put("/api/documents/1", headers=h, json={**d, "state": "filed"}).status_code == 200
    )
    add(store, document("Vertraulich", "Nur intern"))
    with store.connect(True) as db:
        db.execute("INSERT INTO clients VALUES (?,?)", ("gateway", digest("testtoken")))
    bearer = {"Authorization": "Bearer testtoken"}

    def ask(tool, **data):
        return client.post("/mcp/" + tool, json=data, headers=bearer)

    def allow(level):
        assert (
            client.put("/api/documents/1/grant?client=gateway&level=" + level, headers=h).status_code
            == 200
        )

    assert ask("search_documents", q="Strom").json()["hits"] == []
    assert ask("get_document", document_id=1).status_code == 404
    allow("metadata")
    assert ask("search_documents", q="Februar").json()["hits"] == []
    assert ask("search_documents", q="Stadtwerke").json()["hits"][0]["snippet"] is None
    assert ask("get_document", document_id=1).json()["pages"] == 2
    assert ask("read_pages", document_id=1, first=1, last=1).status_code == 404
    allow("text")
    assert "84,20" in ask("read_pages", document_id=1, first=2, last=2).json()["pages"][0]["text"]
    assert ask("read_pages", document_id=1, first=1, last=4).status_code == 422
    assert ask("search_documents", q="Vertraulich").json()["hits"] == []
    assert (
        ask("search_documents", q="Strom", start="2026-03-01", end="2026-03-31").json()["hits"][0][
            "page"
        ]
        == 2
    )
    assert ask("get_document", document_id=2).status_code == 404
    allow("none")
    assert ask("get_document", document_id=1).status_code == 404


LIGATURES = "Haftpﬂichtversicherung Pﬂege"


def test_search_finds_ligatures(store):
    doc = add(store, LIGATURES.encode(), "Police.txt")
    with store.connect() as db:
        for word in ("Haftpflicht", "Pflege", "Pﬂege"):
            assert [d["id"] for d in search(db, word)["items"]] == [doc["id"]], word


def test_search_accepts_decomposed_umlauts(store):
    add(store, "Müller".encode(), "Brief.txt")
    with store.connect() as db:
        assert search(db, "Müller")["total"] == 1


def test_party_is_stored_without_ligatures(store):
    doc = add(store, "Pﬂegedienst Muster GmbH\nVertrag".encode(), "Brief.txt")
    assert doc["party"] == "Pflegedienst Muster GmbH"


def test_existing_index_is_updated_on_start(store):
    doc = add(store, b"Platzhalter", "Police.txt")
    with store.connect(True) as db:
        db.execute("UPDATE pages_fts SET body=?", (LIGATURES,))
        db.execute("UPDATE meta_fts SET title=?", ("Pﬂegevertrag",))
        assert search(db, "Haftpflicht")["total"] == search(db, "Pflegevertrag")["total"] == 0
    store.reconcile()
    with store.connect(True) as db:
        assert search(db, "Haftpflicht")["total"] == search(db, "Pflegevertrag")["total"] == 1
        # An older version may have added documents in the meantime.
        db.execute("UPDATE pages_fts SET body=?", (LIGATURES,))
    store.reconcile()
    with store.connect() as db:
        assert search(db, "Haftpflicht")["total"] == 1
    assert store.detail(doc["id"])["revision"] == doc["revision"]


def test_search_finds_superscripts_in_summaries(store):
    doc = add(store, b"Platzhalter", "Wohnung.txt")
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO summaries_fts(rowid,body) VALUES (?,'Wohnung mit 85 m²')", (doc["id"],)
        )
        assert search(db, "85 m²")["total"] == 1


def test_rejected_suggestion_with_ligature_stays_rejected(store):
    doc = add(store, "Pﬂegedienst Muster GmbH\nVertrag".encode(), "Brief.txt")
    with store.connect(True) as db:
        db.execute(
            "UPDATE suggestions SET value='Pﬂegedienst Muster GmbH',decision='rejected' WHERE field='party'"
        )
        db.execute("UPDATE jobs SET state='queued'")
    process_one(store)
    with store.connect() as db:
        rows = db.execute(
            "SELECT decision FROM suggestions WHERE doc=? AND field='party' AND version=2",
            (doc["id"],),
        ).fetchall()
    assert [r[0] for r in rows] == ["rejected"]


def picture(kind, frames=1, size=(800, 1000)):
    first, *rest = [Image.new("RGB", size, "white") for _ in range(frames)]
    out = BytesIO()
    first.save(out, kind, **({"save_all": True, "append_images": rest} if rest else {}))
    return out.getvalue()


@pytest.mark.parametrize(
    ("name", "kind", "frames", "size", "pages"),
    [
        ("Scan.tif", "TIFF", 3, (800, 1000), 3),
        ("Handy.jpg", "MPO", 2, (800, 1000), 1),
        ("Foto.jpg", "JPEG", 1, (8064, 6048), 1),
    ],
)
def test_images(store, name, kind, frames, size, pages):
    doc = add(store, picture(kind, frames, size), name)
    assert doc["job"] == "done", doc["error"]
    assert len(doc["pages"]) == pages


@pytest.mark.parametrize("size", [(6000, 8000), (8000, 6000), (4000, 12000)])
def test_large_image_keeps_ocr_resolution(tmp_path, monkeypatch, size):
    monkeypatch.chdir(tmp_path)
    Path("foto.png").write_bytes(picture("PNG", size=size))
    with pdf.open(image_pdf(Path("foto.png"))) as doc:
        info = doc[0].get_image_info()[0]
    assert info["width"] * info["height"] == pytest.approx(40_000_000, rel=0.01)
    assert info["width"] / info["height"] == pytest.approx(size[0] / size[1], rel=0.01)


def test_mpo_without_second_image(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raw = picture("MPO", 2)
    Path("handy.jpg").write_bytes(raw[: raw.index(b"\xff\xd9") + 2])
    with pdf.open(image_pdf(Path("handy.jpg"))) as doc:
        assert len(doc) == 1


def test_large_heic_is_scaled_down(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    tool = tmp_path / "heif-convert"
    tool.write_text(
        f"#!{sys.executable}\nimport sys\nfrom PIL import Image\n"
        "Image.new('L', (12000, 10000), 255).save(sys.argv[-1])\n"
    )
    tool.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    with pdf.open(image_pdf(heif_photo(Path("foto.heic")))) as doc:
        info = doc[0].get_image_info()[0]
    assert (info["width"], info["height"]) == (6000, 5000)


def test_bilevel_tiff_stays_bilevel(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    page = Image.new("1", (800, 1000), 1)
    page.save("fax.tif", save_all=True, append_images=[page])
    with pdf.open(image_pdf(Path("fax.tif"))) as doc:
        assert [p.get_image_info()[0]["bpc"] for p in doc] == [1, 1]


def test_oversized_image_pdf_is_explained(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("scan.tif").write_bytes(picture("TIFF", 2))

    def full(*args, **kwargs):
        raise OSError(errno.EFBIG, "File too large")

    monkeypatch.setattr(Image.Image, "save", full)
    with pytest.raises(ValueError, match="zu groß"):
        image_pdf(Path("scan.tif"))


def test_animated_image_is_refused(store):
    doc = add(store, picture("PNG", 2), "Animation.png")
    assert doc["job"] == "error" and "Mehrteiliges Bild" in doc["error"]


@pytest.mark.parametrize(
    ("created", "day"),
    [
        ("2022-12-31T23:00:00Z", "2023-01-01"),
        ("2023-06-30T22:00:00+00:00", "2023-07-01"),
        ("2023-01-01T00:00:00+01:00", "2023-01-01"),
        ("2023-01-01", "2023-01-01"),
        (None, ""),
    ],
)
def test_paperless_day_in_local_time(store, tmp_path, created, day):
    source = tmp_path / "paperless"
    source.mkdir()
    (source / "beleg.txt").write_text("Beleg")
    record = {
        "model": "documents.document",
        "pk": 1,
        "__exported_file_name__": "beleg.txt",
        "fields": {"title": "Beleg", "created": created, "content": "Beleg"},
    }
    (source / "manifest.json").write_text(json.dumps([record]))
    paperless(store, source, True)
    assert store.detail(1)["day"] == day
