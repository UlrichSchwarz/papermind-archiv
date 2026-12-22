from io import BytesIO

import pymupdf as pdf
from PIL import Image, ImageDraw

from archiv.extract import looks_empty
from archiv.processing import process_one
from archiv.search import search


def test_marks():
    sheet = Image.new("L", (1100, 1600), 255)
    assert looks_empty(sheet)
    for box, ink in [((0, 8, 6, 11), 70), ((390, 350, 408, 359), 190), ((50, 70, 90, 120), 232)]:
        marked = sheet.copy()
        ImageDraw.Draw(marked).rectangle(box, fill=ink)
        assert not looks_empty(marked)


def test_duplex(store):
    doc = pdf.open()
    doc.new_page().insert_text((40, 60), "Erster Beleg")
    doc.new_page()
    doc.new_page().insert_text((40, 60), "Schlussseite")
    doc.new_page().draw_line((150, 100), (185, 155), color=(0.5, 0.5, 0.5))
    data = doc.tobytes()
    i, _ = store.ingest(BytesIO(data), "Scan.pdf", "Scanner-TrueNAS")
    process_one(store)
    d = store.detail(i)
    assert len(d["pages"]) == 3, d
    assert "Originalseite 3 von 4" in d["pages"][1]["source"]
    with store.connect() as db:
        assert store.original(db, i).read_bytes() == data
        assert search(db, "Schlussseite")["items"][0]["page"] == 2
        path = db.execute("select path from files where role='ocr' and doc=?", (i,)).fetchone()[0]
        with pdf.open(store.home / path) as copy:
            assert len(copy) == 3 and "Schlussseite" in copy[1].get_text()
        assert (
            db.execute(
                "select count(*) from files where doc=? and role like 'preview-%'", (i,)
            ).fetchone()[0]
            == 3
        )


def test_all_blank(store):
    doc = pdf.open()
    doc.new_page()
    doc.new_page()
    i, _ = store.ingest(BytesIO(doc.tobytes()), "Scan.pdf", "Scanner-TrueNAS")
    process_one(store)
    assert len(store.detail(i)["pages"]) == 2


def test_skew_shadow_and_marginal_marks():
    sheet = Image.new("L", (1100, 1600), 255)
    draw = ImageDraw.Draw(sheet)
    draw.polygon([(0, 0), (14, 0), (14, 500), (51, 1599), (27, 1599), (0, 500)], fill=185)
    draw.polygon([(100, 1599), (1099, 1570), (1099, 1599)], fill=195)
    draw.line([(14, 60), (34, 57)], fill=233)
    draw.text((300, 500), "Durchscheinende Vorderseite", fill=246)
    before = sheet.tobytes()
    for angle in (0, 90, 180, 270):
        assert looks_empty(sheet.rotate(angle, expand=True))
    assert sheet.tobytes() == before
    for ink in (95, 180):
        note = sheet.copy()
        ImageDraw.Draw(note).line([(26, 220), (36, 245), (55, 207)], fill=ink, width=4)
        assert not looks_empty(note)
        stamp = sheet.copy()
        ImageDraw.Draw(stamp).ellipse((980, 290, 1095, 400), outline=ink, width=3)
        assert not looks_empty(stamp)


def test_short_band_is_not_scanner_shadow():
    sheet = Image.new("L", (1100, 1600), 255)
    ImageDraw.Draw(sheet).rectangle((0, 200, 15, 320), fill=185)
    assert not looks_empty(sheet)


def test_local_blank_review(store, monkeypatch):
    from archiv import blank_ai

    monkeypatch.setenv("ARCHIV_BLANK_AI", "1")
    doc = pdf.open()
    doc.new_page().insert_text((50, 80), "Anfang")
    doc.new_page()
    doc.new_page()
    doc.new_page().insert_text((50, 80), "Ende")
    data = doc.tobytes()
    i, _ = store.ingest(BytesIO(data), "Scan.pdf", "Scanner-TrueNAS")

    def approve(images):
        assert [n for n, _ in images] == [2, 3]
        return [2]

    monkeypatch.setattr(blank_ai, "classify", approve)
    process_one(store)
    d = store.detail(i)
    assert len(d["pages"]) == 3
    assert "Originalseite 3 von 4" in d["pages"][1]["source"]
    with store.connect() as db:
        assert store.original(db, i).read_bytes() == data
        assert search(db, "Ende")["items"][0]["page"] == 3


def test_local_blank_response(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    import pytest

    from archiv import blank_ai

    image = tmp_path / "test.jpg"
    image.write_bytes(b"synthetic")

    def mock_answer(*args, **kwargs):
        return SimpleNamespace(stdout=json.dumps(reply).encode())

    monkeypatch.setenv("PAPERMIND_BLANK_SSH", "localhost")
    monkeypatch.setattr(blank_ai.subprocess, "run", mock_answer)
    for label in ["blank", "edge", "content", "uncertain", "bleed"]:
        reply = {"id": 1, "label": label}
        assert blank_ai.classify([(1, image)]) == ([1] if label in ("blank", "edge") else [])
    for reply in [{"id": 2, "label": "blank"}, {"id": 1, "label": "unknown"}, {}]:
        with pytest.raises(ValueError):
            blank_ai.classify([(1, image)])
