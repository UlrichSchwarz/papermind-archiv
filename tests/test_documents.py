"""Unusual but valid files must be processed like ordinary ones."""

import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pymupdf as pdf
import pytest
from PIL import Image, ImageDraw, ImageFont
from test_archive import add

from archiv import isolation
from archiv.processing import process_one


def picture(size=(1240, 1754), text="Rechnung Nummer 4711", mode="L", ink=0, paper=255):
    image = Image.new(mode, size, paper)
    font = ImageFont.load_default(size=size[0] // 15)
    ImageDraw.Draw(image).text((size[0] // 12, size[1] // 5), text, font=font, fill=ink)
    return image


def saved(image, kind, **options):
    out = BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def scan(*texts):
    doc = pdf.open()
    for text in texts:
        page = doc.new_page()
        page.insert_image(page.rect, stream=saved(picture(text=text), "PNG"))
    return doc


def text_of(store, doc):
    assert doc["job"] == "done", doc["error"]
    with store.connect() as db:
        rows = db.execute("select text from pages where doc=? order by number", (doc["id"],))
        return "\n".join(r[0] for r in rows)


def preview(store, doc):
    with store.connect() as db:
        path = db.execute(
            "select path from files where doc=? and role='preview-1'", (doc["id"],)
        ).fetchone()[0]
    return Image.open(store.home / path).convert("L")


def test_signed_scan_is_recognised(store):
    doc = scan("Vertrag Nummer 4711")
    field = pdf.Widget()
    field.field_type = pdf.PDF_WIDGET_TYPE_TEXT
    field.field_name = "Ort"
    field.field_value = "Musterstadt"
    field.rect = pdf.Rect(60, 700, 300, 730)
    doc[0].add_widget(field)
    # Marks the file as signed. OCRmyPDF refuses such files unless told otherwise.
    form = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if form[0] == "xref":
        doc.xref_set_key(int(form[1].split()[0]), "SigFlags", "3")
    else:
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm/SigFlags", "3")
    data = doc.tobytes()
    result = add(store, data)
    text = text_of(store, result)
    assert "Vertrag" in text and "Musterstadt" in text
    with store.connect() as db:
        assert store.original(db, result["id"]).read_bytes() == data


def test_hidden_text_of_an_earlier_recognition_is_kept(store):
    doc = scan("Rechnung Nummer 4711")
    lines = "\n".join(f"Frueher erkannte Zeile {n}" for n in range(20))
    doc[0].insert_text((60, 90), lines, render_mode=3)
    result = add(store, doc.tobytes())
    assert "Zeile 19" in text_of(store, result)
    assert result["pages"][0]["source"] == "Digital"


def test_transparent_picture_gets_a_white_background(store):
    image = Image.new("RGBA", (1240, 1754), (0, 0, 0, 0))
    font = ImageFont.load_default(size=80)
    ImageDraw.Draw(image).text((100, 300), "Beleg 4711", font=font, fill=(0, 0, 0, 255))
    doc = add(store, saved(image, "PNG"), "a.png")
    assert "4711" in text_of(store, doc)
    assert preview(store, doc).getpixel((5, 5)) > 240


def test_bilevel_picture_with_transparency(store):
    data = saved(picture().convert("1"), "PNG", transparency=1)
    assert "4711" in text_of(store, add(store, data, "a.png"))


def test_very_long_picture_is_accepted(store):
    doc = add(store, saved(picture((1000, 14000)), "PNG"), "a.png")
    assert "4711" in text_of(store, doc)


def test_rotated_uncompressed_tiff(store):
    image = picture().transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6
    doc = add(store, saved(image, "TIFF", exif=exif), "a.tif")
    assert "4711" in text_of(store, doc)


def test_16_bit_scan_keeps_its_contrast(store):
    image = picture(mode="I;16", ink=20000, paper=65535)
    for kind, name in (("PNG", "a.png"), ("TIFF", "a.tif")):
        doc = add(store, saved(image, kind), name)
        assert "4711" in text_of(store, doc)
        assert 40 < preview(store, doc).getextrema()[0] < 100


def test_removed_pages_are_named(store):
    doc = pdf.open()
    doc.new_page().insert_text((40, 60), "Anfang")
    doc.new_page()
    doc.new_page().insert_text((40, 60), "Ende")
    i, _ = store.ingest(BytesIO(doc.tobytes()), "Scan.pdf", "Scanner-TrueNAS")
    process_one(store)
    pages = store.detail(i)["pages"]
    assert len(pages) == 2 and all("Leerseite entfernt: 2" in p["source"] for p in pages)


@pytest.mark.skipif(sys.platform != "linux", reason="Nur mit bubblewrap")
def test_interpreter_behind_a_link(store, tmp_path, monkeypatch):
    """uv links its Python versions. The sandbox needs the link and its target."""
    link = tmp_path / "python"
    link.symlink_to(Path(sys.base_prefix).resolve())
    called = []
    popen = subprocess.Popen

    def record(cmd, **kwargs):
        called.append(cmd)
        return popen(["true"], **kwargs)

    fake = tmp_path / "venv" / "bin"
    fake.mkdir(parents=True)
    (fake / "python").symlink_to(link / "bin" / os.path.realpath(sys.executable).rsplit("/", 1)[1])
    monkeypatch.setattr(sys, "executable", str(fake / "python"))
    monkeypatch.setattr(isolation.subprocess, "Popen", record)
    work = tmp_path / "work"
    work.mkdir()
    isolation.sandbox(work, work / "input.pdf")
    bound = [called[0][i + 1] for i, a in enumerate(called[0]) if a == "--ro-bind"]
    assert str(link) in bound
