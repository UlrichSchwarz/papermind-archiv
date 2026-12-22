from io import BytesIO

import pymupdf as pdf
from PIL import Image

from archiv.processing import process_one


def test_rotated_scans(store):
    # A black mark on the top left distinguishes all four orientations.
    with pdf.open() as source, pdf.open() as scan:
        page = source.new_page()
        page.draw_rect((20, 20, 90, 75), fill=(0, 0, 0))
        for n in range(24):
            page.insert_text(
                (50, 115 + n * 25),
                f"Rechnung Nummer {n + 1} zur Lieferung der bestellten Waren im Dezember.",
                fontsize=13,
            )
        raster = page.get_pixmap(dpi=180).tobytes()
        for angle in [0, 90, 180, 270, 90]:
            p = scan.new_page()
            p.insert_image(p.rect, stream=raster)
            if len(scan) == 5:
                p.insert_text((100, 90), "Digitaler Briefkopf")
            p.set_rotation(angle)
        # Real scanner orientation embedded in the image, without PDF /Rotate.
        for angle in [90, 180, 270]:
            pix = page.get_pixmap(matrix=pdf.Matrix(2.5, 2.5).prerotate(angle))
            p = scan.new_page(width=pix.width / 2.5, height=pix.height / 2.5)
            p.insert_image(p.rect, stream=pix.tobytes())
        data = scan.tobytes()
    doc, _ = store.ingest(BytesIO(data), "duplex.pdf", "Scanner-TrueNAS")
    process_one(store)
    detail = store.detail(doc)
    assert detail["job"] == "done", detail["error"]
    with store.connect() as db:
        assert store.original(db, doc).read_bytes() == data
        for i in range(1, 9):
            path = db.execute(
                "SELECT path FROM files WHERE doc=? AND role=?", (doc, f"preview-{i}")
            ).fetchone()[0]
            with Image.open(store.home / path) as image:
                assert image.width < image.height, i
                assert (
                    image.convert("L").getpixel((int(image.width * 0.08), int(image.height * 0.05)))
                    < 80
                ), i
        path = db.execute("SELECT path FROM files WHERE doc=? AND role='ocr'", (doc,)).fetchone()[0]
        with pdf.open(store.home / path) as copy:
            for p in copy:
                assert p.rect.width < p.rect.height
                assert "Rechnung" in p.get_text()
