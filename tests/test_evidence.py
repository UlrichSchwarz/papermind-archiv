import pytest

from archiv.processing import ai_evidence, letter_date, suggestions

TEXT = """DZR Deutsches Beispielzentrum GmbH
Rechnung Nr. 730155/42 vom 14.03.2026
Sehr geehrte Frau Mustermann, das Zahlungsziel für die Behandlung wurde bis April verlängert.
Bitte überweisen Sie den offenen Betrag auf das bekannte Konto."""
SUMMARY = "Zahlungsziel für die Behandlung von Frau Mustermann verlängert."


@pytest.mark.parametrize(
    "title,reason",
    [
        ("Rechnung DZR GmbH - 730155/42", ""),
        ("Rechnung DZR 730155/42", ""),
        ("Rechnung Beispielzentrum 730155/42", ""),
        ("Rechnung Deutsches Beispielzentrum", ""),
        # Not in the text: another number, another short name.
        ("Rechnung DZR 730155/43", "content"),
        ("Rechnung DZR - 730155", "content"),
        ("Rechnung ABC GmbH - 730155/42", "content"),
        ("Rechnung Erfunden DZR 730155/42", "content"),
        # No name, or only one clue.
        ("Rechnung GmbH - 730155/42", "content"),
        ("Rechnung 730155/42", "content"),
        ("Rechnung DZR", "content"),
        ("Rechnung DZR 14.03.2026", "content"),
    ],
)
def test_title(title, reason):
    assert ai_evidence(TEXT, "Rechnung", title, SUMMARY, ["Behandlung"]) == reason


LETTER = """Beispielpost AG
Herrn
Max Mustermann
Lindenweg 14
24103 Kiel
Verlängerung Ihres Lagerservice
Sehr geehrter Herr Mustermann, Ihr Lagerservice endet im Februar. Die Verlängerung um sechs
Monate können Sie per Überweisung beauftragen.
Mit freundlichen Grüßen"""


@pytest.mark.parametrize(
    "text,reason",
    [
        (LETTER, ""),
        (LETTER.replace("Sehr geehrter Herr Mustermann, ", ""), "kind"),
        (LETTER.replace("Mit freundlichen Grüßen", ""), "kind"),
        # A bill with a salutation is not just a letter.
        (LETTER.replace("Verlängerung Ihres", "Jahresrechnung\nVerlängerung Ihres"), "kind"),
    ],
)
def test_letter(text, reason):
    summary = "Verlängerung um sechs Monate per Überweisung beauftragen."
    title = "Verlängerung Lagerservice"
    assert ai_evidence(text, "Brief", title, summary, ["Lagerservice"]) == reason


def test_recipient_is_not_the_sender(store):
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO labels(category,key,name) VALUES('party',?,?)",
            ("max mustermann", "Max Mustermann"),
        )

        def senders(text):
            page = {"number": 1, "text": text}
            return [value for key, value, *_ in suggestions(db, [page]) if key == "party"]

        assert senders(LETTER) == ["Beispielpost AG"]
        assert senders("Max Mustermann\nLindenweg 14") == ["Max Mustermann"]


@pytest.mark.parametrize(
    "line,day",
    [
        ("Kiel, 5. März 2024", "2024-03-05"),
        ("Bad Beispiel, den 05.03.2024", "2024-03-05"),
        ("Kiel den 5. März 2024", "2024-03-05"),
        ("Kiel, 05.03.13", "2013-03-05"),
        ("Kiel, den 5. März 98", "1998-03-05"),
        ("Zahlbar bis, 05.03.13", ""),
        ("Kiel, 31.02.2024", ""),
        ("Kiel, 5. Monat 2024", ""),
        ("Ihr Vertrag endet am 05.03.2024", ""),
        ("Ihr Vertrag endet, wie besprochen, am 05.03.2024", ""),
        ("Kiel, 5. März 2024 bis auf Weiteres", ""),
    ],
)
def test_letter_date(line, day):
    assert letter_date(line) == day


def test_date_and_reference_of_a_letter(store):
    def values(text):
        with store.connect() as db:
            rows = suggestions(db, [{"number": 1, "text": text}])
        return [(key, value) for key, value, *_ in rows if key in ("day", "reference")]

    head = "Beispielpost AG\nKiel, 5. März 2024\nReferenznummer ABC 730155\n"
    assert values(head) == [("day", "2024-03-05"), ("reference", "ABC 730155")]
    # A bill names both itself. The letter head must not contradict it.
    assert values(head + "Rechnungsdatum: 01.03.2024\nRechnungsnummer: R-77") == [
        ("day", "2024-03-01"),
        ("reference", "R-77"),
    ]
    assert values("Referenznummer ABC 730155") == []


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Datum: 02.04.13", [("day", "2013-04-02")]),
        ("Datum: 02.04.13 14:20", [("day", "2013-04-02")]),
        ("Rechnungsdatum 2. 4. 98", [("day", "1998-04-02")]),
        ("Fällig am 02.04.13", [("due", "2013-04-02")]),
        ("Datum: 31.02.13", []),
        ("Datum: 02.04.134", []),
        ("Datum: 02.04.13 bis 05.04.13", []),
        ("Kaufvertrag H1\nKaufdatum: 25.03.13", [("day", "2013-03-25")]),
        ("Kaufvertrag H1\nVertragsdatum: 25.03.2013", [("day", "2013-03-25")]),
        ("Kaufvertrag H1\nAnzahlung: EUR 30.00 bis 02.04.13", []),
        # The document's own date counts more. Two dates would be a contradiction.
        ("Kaufvertrag H1\nKaufdatum: 25.03.13\nDatum: 26.03.13", [("day", "2013-03-26")]),
        ("Kaufvertrag H1\nKaufdatum: 25.03.13\nKiel, 26.03.13", [("day", "2013-03-26")]),
        # A letter only mentions the contract.
        ("Guten Tag\nVertragsdatum: 25.03.2013", []),
    ],
)
def test_short_years_and_dates_of_contracts(store, text, expected):
    with store.connect() as db:
        rows = suggestions(db, [{"number": 1, "text": text}])
    assert [(key, value) for key, value, *_ in rows if key in ("day", "due")] == expected


def read(store, text):
    with store.connect() as db:
        return {key: value for key, value, *_ in suggestions(db, [{"number": 1, "text": text}])}


CERTIFICATE = """BEISPIEL
FACHKRAFTE
MUBEL Fachkräfte GmbH & Co. KG - Hafenstraße 20-22 - 24103 Kiel
Herrn
Max Mustermann
Lindenweg 14
24103 Kiel
19. Februar 2016
Nachweis Einsatzorte 2015
Herr Mustermann, geb. am 01.02.1970, hat vom 05.01.2015 bis
18.12.2015 dort gearbeitet.
Freundliche Grüße aus Kiel
MÜBEL Fachkräfte GmbH & Co. KG
i. A. Erika Beispiel"""


def test_sender_and_date_without_a_label(store):
    values = read(store, CERTIFICATE)
    # The small print has lost its umlaut, the signature has not.
    assert values["party"] == "MÜBEL Fachkräfte GmbH & Co. KG"
    assert values["day"] == "2016-02-19"
    # Without the line above the address, the signature is left.
    lines = [x for x in CERTIFICATE.splitlines() if "Hafenstraße" not in x]
    assert read(store, "\n".join(lines))["party"] == "MÜBEL Fachkräfte GmbH & Co. KG"


def test_insurance_bill(store):
    values = read(
        store,
        """Es betreut Sie Frau
Beispiel SparkassenVersicherung – Postfach 80 04 62 – 99030 Erfurt
Herrn
Max Mustermann
Erfurt, im Dezember 2016
Beitragsrechnung vom 01.01.2017 bis 01.01.2018
Gesamt-Beitrag (inkl. Versicherungsteuer) fällig zum 01.01.2017 474,29 EUR""",
    )
    assert values["party"] == "Beispiel SparkassenVersicherung"
    assert (values["amount"], values["currency"]) == ("474,29", "EUR")
    # A month alone is no date.
    assert "day" not in values


@pytest.mark.parametrize(
    "text,party",
    [
        # What the recognition makes of a logo beside the name, or of handwriting above it.
        ("{}Beispieltechnik GmbH Tel\n24103 Kiel, Hafenweg 3\nTelefon (04 31) 44-0", True),
        ("{}Beispieltechnik GmbH\nHafenweg 3\n24103 Kiel\ninfo@example.org", True),
        # That could be the recipient.
        ("{}Beispieltechnik GmbH\nHafenweg 3\n24103 Kiel\nIhre Bestellung", False),
        ("{}Firma\nBeispieltechnik GmbH\n24103 Kiel\nTelefon 44", False),
        ("{}Mit freundlichen Grüßen\nIhre Beispiel\nTechnik AG", "Beispiel Technik AG"),
        ("{}Mit freundlichen Grüßen\nMax Mustermann", False),
        ("{}Versicherter: Max Mustermann, Lindenweg 14, 24103 Kiel\nHerrn", False),
        ("{}Herr Max Mustermann, Lindenweg 14, 24103 Kiel\nHerrn", False),
        ("{}Erika Beispiel, Lindenweg 14, 24103 Kiel\nHerrn\nMax Mustermann", "Erika Beispiel"),
        ("{}Erika Beispiel, Lindenweg 14, 24103 Kiel\nEin Satz.", False),
    ],
)
def test_sender_below_the_first_lines(store, text, party):
    expected = "Beispieltechnik GmbH" if party is True else party or None
    assert read(store, text.format("x\n" * 8)).get("party") == expected


@pytest.mark.parametrize(
    "text,day",
    [
        ("Herrn\nMax Mustermann\n19.02.2016\nSehr geehrter Herr", "2016-02-19"),
        ("Herrn\nMax Mustermann\nSehr geehrter Herr\n19.02.2016", None),
        ("Herrn\nMax Mustermann\nGeburtsdatum:\n19. Februar 1970", None),
        ("Herrn\nMax Mustermann\ngültig bis\n19. Februar 2016", None),
        # Two dates would be a guess, and without an address it is no letter.
        ("Herrn\nMax Mustermann\n19. Februar 2016\n20. Februar 2016", None),
        ("Wartungsplan\n19. Februar 2016", None),
    ],
)
def test_lone_date(store, text, day):
    assert read(store, text).get("day") == day


@pytest.mark.parametrize(
    "line,amount",
    [
        ("Gesamtbeitrag 1.474,29 €", "1.474,29"),
        ("Gesamt-Beitrag fällig zum 01.01.2017", None),
        ("Gesamtbeitrag 12,50 EUR\nGesamtbeitrag 13,50 EUR", None),
        ("Gesamtbeitrag 12,50 EUR\nRechnungsbetrag 13,50 EUR", "13,50"),
    ],
)
def test_total_premium(store, line, amount):
    assert read(store, line).get("amount") == amount
