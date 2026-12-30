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
