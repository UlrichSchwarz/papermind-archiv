"""Reproducible, synthetic acceptance set. Never reads the production share."""

import os
import tempfile
from io import BytesIO
from pathlib import Path

import pymupdf as pdf
import pyrage
from PIL import Image
from test_archive import document

from archiv.core import Archive
from archiv.processing import process_one
from archiv.search import search
from archiv.transfer import backup, restore

# Regression corpus. Additional layouts and first-run results are tracked separately.
CASES = [
    ("Stadtwerke Nord", "Stromlieferung", "Januar", "Rechnung"),
    ("Apotheke Grün GmbH", "Zuzahlung", "Februar", "Rechnung"),
    ("Morgenlicht AG", "Solaranlage", "Anschluss", "Vertrag"),
    ("Stadtwerke Nord", "Gaslieferung", "März", "Rechnung"),
    ("Falken Versicherung", "Kraftfahrzeug", "Haftpflicht", "Vertrag"),
    ("Haustechnik Süd GmbH", "Wärmetauscher", "Heizraum", "Rechnung"),
    ("Beispielbank AG", "Girokonto", "April", "Kontoauszug"),
    ("Finanzamt Nord", "Einkommensteuer", "Veranlagung", "Bescheid"),
    ("Reifen Müller GmbH", "Winterreifen", "Montage", "Rechnung"),
    ("Stadtwerke Nord", "Abwasser", "Grundgebühr", "Mahnung"),
    ("Poststelle GmbH", "Einschreiben", "Porto", "Rechnung"),
    ("Beispielbank AG", "Depot", "Gebühren", "Kontoauszug"),
    ("Falken Versicherung", "Hausrat", "Inventar", "Vertrag"),
    ("Architektur OST AG", "Planung", "Dachstuhl", "Rechnung"),
    ("Praxis West GmbH", "Vorsorge", "Behandlung", "Rechnung"),
    ("Lieferdienst GmbH", "Fracht", "Zuschlag", "Mahnung"),
    ("Stadtwerke Nord", "Wasserverbrauch", "Juli", "Rechnung"),
    ("Musikhaus KG", "Klavier", "Stimmung", "Rechnung"),
    ("Stadtwerke Nord", "Stromlieferung", "September", "Rechnung"),
    ("Hausverwaltung KG", "Nebenkosten", "Keller", "Rechnung"),
    ("Glaserei Glas GmbH", "Fenster", "Nordseite", "Rechnung"),
    ("Beispielbank AG", "Festgeld", "Zinssatz", "Vertrag"),
    ("Falken Versicherung", "Unfall", "Unfallrente", "Vertrag"),
    ("Wohnbau KG", "Dachrinne", "Austausch", "Rechnung"),
    ("Finanzamt Süd", "Grundsteuer", "Flurstück", "Bescheid"),
    ("Stadtwerke Süd", "Gaslieferung", "Mai", "Rechnung"),
    ("Bücherplatz AG", "Lexikon", "Geschichte", "Rechnung"),
    ("Mediashop GmbH", "Drucker", "Ersatzteile", "Rechnung"),
    ("Werkstatt West GmbH", "Inspektion", "Ölwechsel", "Rechnung"),
    ("Netzbetreiber AG", "Glasfaser", "Tarif", "Vertrag"),
    ("Spielzeug AG", "Baukasten", "Holz", "Rechnung"),
    ("Bäckerei GmbH", "Torte", "Geburtstag", "Rechnung"),
    ("Handwerk KG", "Holztreppe", "Aufmaß", "Rechnung"),
    ("Beispielbank AG", "Girokonto", "Dezember", "Kontoauszug"),
    ("Transport AG", "Fracht", "Paket", "Rechnung"),
    ("Werkzeug KG", "Akkuschrauber", "Batterie", "Rechnung"),
    ("Finanzamt Ost", "Gewerbesteuer", "Gewinn", "Bescheid"),
    ("Bekleidung GmbH", "Anzug", "Seide", "Rechnung"),
    ("Kulturhaus AG", "Eintritt", "Konzert", "Rechnung"),
    ("Mobilfunk Nord GmbH", "Telefon", "Roaming", "Rechnung"),
    ("Beispielbank AG", "Sparbuch", "Zinsen", "Kontoauszug"),
    ("Falken Versicherung", "Haftpflicht", "Privat", "Vertrag"),
    ("Kulturhaus AG", "Theater", "Abonnement", "Vertrag"),
    ("Stadtwerke Süd", "Fernwärme", "Oktober", "Rechnung"),
    ("Haustechnik Süd GmbH", "Heizungswartung", "Brenner", "Rechnung"),
    ("Finanzamt West", "Säumnis", "Erstattung", "Bescheid"),
    ("Stadtwerke Nord", "Stromlieferung", "Sperrung", "Mahnung"),
    ("Apotheke Grün GmbH", "Rezept", "Verband", "Rechnung"),
    ("Morgenlicht AG", "Solaranlage", "Wechselrichter", "Rechnung"),
    ("Reifen Müller GmbH", "Sommerreifen", "Felgen", "Rechnung"),
]
QUESTIONS = [
    ("Stadtwerke Januar", 1),
    ("Apotheke Zuzahlung", 2),
    ("Solaranlage Anschluss", 3),
    ("Gaslieferung März", 4),
    ("Kraftfahrzeug Haftpflicht", 5),
    ("Wärmetauscher", 6),
    ("Girokonto April", 7),
    ("Einkommensteuer", 8),
    ("Winterreifen", 9),
    ("Abwasser", 10),
    ("RG 2026 0011", 11),
    ("Hausrat", 13),
    ("Vorsorge", 15),
    ("Ölwechsel", 29),
    ("Beispielbank Dezember", 34),
    ("Falken Privat", 42),
    ("Fernwärme", 44),
    ("Stadtwerke Mahnung Sperrung", 47),
    ("Wechselrichter", 49),
    ("Sommerreifen", 50),
]


def pilot():
    home = os.environ.get("ARCHIV_PILOT_HOME")
    if home:
        assert not Path(home).exists()
    with tempfile.TemporaryDirectory() as root:
        store = Archive(home or Path(root) / "archiv")
        metrics = {"party": 0, "kind": 0, "day": 0, "reference": 0}
        for i, (sender, subject, desc, kind) in enumerate(CASES, 1):
            ref = f"RG-2026-{i:04d}"
            dt = f"2026-{(i - 1) % 12 + 1:02d}-{(i - 1) % 28 + 1:02d}"
            hasref = kind in ("Rechnung", "Mahnung")
            body = sender + "\n" + kind + "\nDatum: " + dt
            if hasref:
                body += "\nRechnungsnummer: " + ref
            second = subject + "\n" + desc + ("\nGesamtbetrag 84,20 EUR" if hasref else "")
            mode = (
                "scan"
                if i in (4, 8, 19, 43, 48)
                else "mixed"
                if i in (2, 9, 13, 16, 30, 44, 49)
                else "hybrid"
                if i in (11, 47)
                else "digital"
            )
            data = document(body, second, mode)
            name = "Eingang.pdf"
            expected_pages = 2
            if i in (22, 28, 33):
                img = pdf.open(stream=document(body + "\n" + second, None), filetype="pdf")[
                    0
                ].get_pixmap(matrix=pdf.Matrix(2.4, 2.4))
                pic = Image.open(BytesIO(img.tobytes()))
                buf = BytesIO()
                pic.rotate(2 if i == 33 else 0, expand=True, fillcolor="white").save(
                    buf, "JPEG" if i == 28 else "PNG"
                )
                name = "Foto.jpg" if i == 28 else "Scan.png"
                data = buf.getvalue()
                expected_pages = 1
            doc, _ = store.ingest(BytesIO(data), name)
            assert process_one(store)
            d = store.detail(doc)
            assert d["job"] == "done", (i, d["error"])
            assert len(d["pages"]) == expected_pages
            for key, expected in [
                ("party", sender),
                ("day", dt),
                ("kind", kind),
                ("reference", ref if hasref else ""),
            ]:
                if expected and d[key] == expected:
                    metrics[key] += 1
            if i in (1, 18, 49):
                assert store.ingest(BytesIO(data), "Doppelt.pdf") == (doc, "Duplikat")
            if i <= 10:
                store.save(doc, {**d, "tags": []}, d["revision"])
                assert not store.detail(doc)["tags"]
            if i in (10, 16, 47):
                assert d["kind"] != "Rechnung"
        with store.connect() as db:
            failed = [
                (q, i)
                for q, i in QUESTIONS
                if i not in [r["id"] for r in search(db, q, limit=3)["items"]]
            ]
            assert len(failed) <= 2, failed
        print(
            "Suchfragen",
            20 - len(failed),
            "/20. Fehlende Treffer",
            failed,
            "Felder",
            metrics,
            "Referenzen gesamt",
            sum(x[3] in ("Rechnung", "Mahnung") for x in CASES),
        )
        key = pyrage.x25519.Identity.generate()
        secret = Path(root) / "secret"
        secret.write_text(str(key))
        target = Path(root) / "data.age"
        backup(store, target, str(key.to_public()))
        assert restore(target, Path(root) / "testrestore", secret) == 50
        print("Wiederherstellung 50 Dokumente inklusive zugehöriger Dateien erfolgreich.")


def test_pilot():
    pilot()
