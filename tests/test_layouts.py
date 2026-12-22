"""Additional, separately evaluated letter layouts using a second PDF generator."""

from io import BytesIO

import pymupdf as pdf
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from test_archive import add

from archiv.search import search

# Sender, heading, expected category, date, invoice reference, keyword, rasterize.
LAYOUTS = [
    ("Küchenwerkstatt KG", "Rechnung", "Rechnung", "2026-02-25", "KW-2941", "Wasserhahn", True),
    ("Amtsgericht West", "Bescheid", "Bescheid", "2025-11-17", "", "Aktenzeichen", False),
    ("Alpenblick AG", "Zahlungserinnerung", "Mahnung", "2026-09-10", "AB-8910", "Bergfahrt", True),
    ("Gaststätte am Ufer", "Rechnung", "Rechnung", "2026-12-01", "GU-123", "Tagung", False),
    ("Sparkasse Süd", "Kontoauszug", "Kontoauszug", "2026-06-30", "", "Habenzinsen", True),
    ("Energiepark GmbH", "Stromrechnung", "Rechnung", "2026-04-04", "EP-405", "Einspeisung", False),
]


def receipt(sender, heading, _, date, reference, keyword, scan):
    out = BytesIO()
    c = Canvas(out, pagesize=A4)
    c.setFont("Times-Bold", 18)
    c.drawString(57, 772, sender)
    c.line(57, 760, 538, 760)
    c.setFont("Helvetica", 11)
    c.drawString(57, 700, "An den Musterhaushalt")
    c.drawString(57, 684, "Feldweg 11")
    c.drawString(57, 668, "12345 Beispielstadt")
    c.drawRightString(538, 630, "Datum: " + ".".join(reversed(date.split("-"))))
    c.setFont("Helvetica-Bold", 15)
    c.drawString(57, 586, heading)
    c.setFont("Helvetica", 12)
    if reference:
        c.drawString(57, 550, "Rechnungs-Nr. " + reference)
    c.drawString(57, 510, "Vorgang: " + keyword)
    c.drawString(57, 430, "Mit freundlichen Grüßen")
    c.save()
    if not scan:
        return out.getvalue()
    source = pdf.open(stream=out.getvalue(), filetype="pdf")
    result = pdf.open()
    page = result.new_page()
    page.insert_image(
        page.rect, stream=source[0].get_pixmap(dpi=185).tobytes("jpg", jpg_quality=72)
    )
    return result.tobytes()


def test_additional_layouts(store):
    correct = dict.fromkeys(["party", "day", "kind", "reference"], 0)
    missing = []
    for case in LAYOUTS:
        d = add(store, receipt(*case))
        assert d["job"] == "done"
        for field, expected in zip(correct, (case[0], case[3], case[2], case[4]), strict=True):
            if expected and d[field] == expected:
                correct[field] += 1
            elif expected:
                missing.append((d["id"], field, d[field]))
        assert d["state"] == "inbox"
    with store.connect() as db:
        matches = sum(
            any(
                hit["id"] == i and hit["page"] == 1 for hit in search(db, case[5], limit=3)["items"]
            )
            for i, case in enumerate(LAYOUTS, 1)
        )
    print("Zusatzlayouts", correct, "Suchtreffer", matches, "Abweichungen", missing)
    assert matches >= 5 and correct["kind"] >= 5
