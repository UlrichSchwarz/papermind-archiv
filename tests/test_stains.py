import math
import random
from io import BytesIO

import pymupdf as pdf
import pytest
from PIL import Image, ImageDraw, ImageFilter

from archiv import stains
from archiv.processing import ai_filing_reason, process_one


def dirty(seed=1):
    """The back of a letter: water marks, mould, a crease, a filing hole and print shining through."""
    rng = random.Random(seed)
    sheet = Image.new("L", (1130, 1600), 253)
    draw = ImageDraw.Draw(sheet)
    draw.ellipse((-200, 1350, 500, 1900), fill=240)
    draw.ellipse((600, 1250, 1400, 1900), fill=236)
    for y in range(200, 900, 45):
        draw.text((200, y), "Durchscheinende Vorderseite", fill=244, font_size=22)
    sheet = sheet.filter(ImageFilter.GaussianBlur(3))
    dots = sheet.load()
    for _ in range(35):
        x, y, size = rng.randint(720, 1080), rng.randint(1330, 1560), rng.uniform(4, 13)
        for _ in range(int(size * size * 5)):
            a, r = rng.uniform(0, 2 * math.pi), abs(rng.gauss(0, size / 1.6))
            px, py = int(x + r * math.cos(a)), int(y + r * math.sin(a))
            if 0 <= px < 1130 and 0 <= py < 1600:
                dots[px, py] = max(60, dots[px, py] - rng.randint(20, 60))
    draw = ImageDraw.Draw(sheet)
    for _ in range(60):
        x, y = rng.randint(20, 1100), rng.randint(20, 1300)
        draw.ellipse((x, y, x + 1, y + 1), fill=120)
    draw.line([(0, 1012), (560, 1010), (1129, 1011)], fill=205, width=2)
    sheet = sheet.filter(ImageFilter.GaussianBlur(0.7))
    ImageDraw.Draw(sheet).ellipse((1062, 890, 1090, 918), fill=165)
    return sheet


def pen(sheet, x, y, ink, width=3):
    line = [(x + 2 * i + 7 * math.sin(i * 0.9), y + 11 * math.sin(i * 0.55)) for i in range(30)]
    ImageDraw.Draw(sheet).line(line, fill=ink, width=width, joint="curve")


def block(sheet):
    ImageDraw.Draw(sheet).rectangle((400, 200, 520, 320), fill=70)


def stamp(sheet):
    ImageDraw.Draw(sheet).ellipse((400, 200, 520, 320), outline=150, width=3)


def initials(sheet):
    line = [(200, 330), (208, 302), (214, 330), (221, 304), (228, 330)]
    ImageDraw.Draw(sheet).line(line, fill=70, width=3)


def words(sheet):
    ImageDraw.Draw(sheet).text((400, 200), "Bitte beachten", fill=60, font_size=20)


def photo(sheet):
    sheet.paste(Image.linear_gradient("L").resize((600, 500)), (200, 200))


MARKS = {
    "pen": lambda s: pen(s, 200, 300, 60),
    "pencil": lambda s: pen(s, 200, 300, 185),
    "pen on mould": lambda s: pen(s, 850, 1430, 40, 4),
    "block": block,
    "stamp": stamp,
    "initials": initials,
    "words": words,
    "photo": photo,
}


def check(sheet, folder):
    path = folder / f"{random.random()}.jpg"
    sheet.save(path, quality=84)
    return stains.only_dirt(str(path))


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_dirt(tmp_path, angle):
    assert check(dirty(angle + 1).rotate(angle, expand=True), tmp_path)


@pytest.mark.parametrize("name", MARKS)
def test_marks_on_a_dirty_page(tmp_path, name):
    sheet = dirty()
    MARKS[name](sheet)
    assert not check(sheet, tmp_path)


def test_paper(tmp_path):
    assert check(Image.new("L", (1130, 1600), 250), tmp_path)
    # A dark page is a photo or a cover.
    assert not check(Image.new("L", (1130, 1600), 120), tmp_path)


def letter(*backs, front="Rechnung über die Lieferung vom Montag"):
    doc = pdf.open()
    page = doc.new_page()
    if front:
        page.insert_text((55, 90), front)
    for sheet in backs:
        data = BytesIO()
        sheet.save(data, "PNG")
        page = doc.new_page()
        page.insert_image(page.rect, stream=data.getvalue())
    return doc.tobytes()


def add(store, data):
    doc, _ = store.ingest(BytesIO(data), "Scan.pdf", "Scanner-TrueNAS")
    assert process_one(store)
    return store.detail(doc)


def test_dirty_back_needs_no_check(store):
    noted = dirty()
    stamp(noted)
    d = add(store, letter(dirty(), noted))
    assert d["warning"] == "S. 3 Kein lesbarer Text"
    assert len(d["pages"]) == 3 and d["pages"][1]["source"].endswith(stains.NOTE)
    # Without any text there is nothing to file, so the hint stays.
    alone = add(store, letter(dirty(), front=""))
    assert "Kein lesbarer Text" in alone["warning"]


def test_waiting_documents_are_checked_once(store):
    d = add(store, letter(dirty()))
    i = d["id"]
    assert not d["warning"]
    with store.connect(True) as db:
        db.execute("UPDATE pages SET warning=?,source='OCR' WHERE number=2", (stains.NO_TEXT,))
        db.execute("UPDATE documents SET warning='S. 2 Kein lesbarer Text · Mögliche Dublette'")
    assert stains.check_next(store) and not stains.check_next(store)
    after = store.detail(i)
    assert after["warning"] == "Mögliche Dublette" and not after["pages"][1]["warning"]
    with store.connect() as db:
        row = {**dict(db.execute("SELECT * FROM documents").fetchone()), "warning": ""}
        # The empty back no longer counts as missing text. Only the comparison is left.
        assert ai_filing_reason(db, row, {"auszug": False}, "", []) == "changed"
