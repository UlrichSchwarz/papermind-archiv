"""Generate fictional A4 receipts for a distinct, empty example archive."""

from io import BytesIO

import pymupdf as pdf

from .processing import process_one

EXAMPLES = [
    (
        "Haustechnik Süd GmbH",
        "Rechnung",
        "Heizungswartung",
        "2026-03-18",
        "HS-0186",
        "Wartung am Brenner",
        "149,00",
        "Wohnen",
    ),
    (
        "Stadtwerke Nord",
        "Rechnung",
        "Stromrechnung",
        "2025-12-14",
        "SW-2025-1214",
        "Stromlieferung im November 2025",
        "92,15",
        "Wohnen",
    ),
    (
        "Beispielbank AG",
        "Kontoauszug",
        "Kontoauszug Januar",
        "2026-01-31",
        "KA-2026-01",
        "Girokonto · Januar 2026",
        "",
        "",
    ),
    (
        "Falken Versicherung",
        "Vertrag",
        "Kfz-Versicherung",
        "2026-02-26",
        "KF-9021",
        "Haftpflicht und Teilkasko ab 01.04.2026",
        "",
        "Mobilität",
    ),
    (
        "Stadtwerke Nord",
        "Rechnung",
        "Stromrechnung",
        "2026-03-14",
        "SW-2026-0314",
        "Stromlieferung im Februar 2026",
        "84,20",
        "Wohnen",
    ),
]


def example(sender, kind, title, day, ref, subject, amount, tag):
    doc = pdf.open()
    doc.set_metadata({"title": title, "author": "Fiktive Beispieldaten"})
    page = doc.new_page()
    blue = (0.17, 0.23, 0.49)
    page.draw_rect((0, 0, 595, 10), color=blue, fill=blue)

    def line(y, text, size=13, bold=False):
        page.insert_text(
            (55, y),
            text,
            fontsize=size,
            fontname="hebo" if bold else "helv",
            color=blue if bold else (0.13, 0.16, 0.22),
        )

    line(70, sender, 20, True)
    line(130, kind, 30, True)
    line(175, ("Rechnungsnummer: " if amount else "Referenz: ") + ref)
    line(198, ("Rechnungsdatum: " if amount else "Datum: ") + day)
    page.draw_line((55, 228), (540, 228), color=(0.81, 0.84, 0.9))
    line(270, subject, 17, True)
    if amount:
        page.draw_rect((46, 310, 540, 361), color=None, fill=(0.92, 0.94, 0.98))
        line(342, "Gesamtbetrag " + amount + " EUR", 16, True)
    line(775, "Beispieldokument · keine echte Rechnung oder Vereinbarung", 10)
    if ref == "HS-0186":
        pix = page.get_pixmap(matrix=pdf.Matrix(2.2, 2.2))
        doc.delete_page(0)
        page = doc.new_page()
        page.insert_image(page.rect, stream=pix.tobytes("jpg"))
    return doc.tobytes(deflate=True, garbage=4)


def populate(store):
    with store.connect(True) as db:
        if db.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
            raise ValueError("Für Beispieldaten nur ein leeres Archiv verwenden.")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('demo','1')")
    for i, record in enumerate(EXAMPLES):
        sender, kind, title, day, ref, _, amount, tag = record
        doc, _ = store.ingest(BytesIO(example(*record)), ref + ".pdf", "Beispieldaten")
        if not process_one(store) or store.detail(doc)["job"] != "done":
            raise RuntimeError(
                "Verarbeitung der Testdaten fehlgeschlagen: " + store.detail(doc)["error"]
            )
        if i:
            store.save(
                doc,
                {
                    "title": title,
                    "party": sender,
                    "kind": kind,
                    "day": day,
                    "reference": ref,
                    "amount": amount,
                    "currency": "EUR" if amount else "",
                    "tags": [tag] if tag else [],
                },
                store.detail(doc)["revision"],
            )
