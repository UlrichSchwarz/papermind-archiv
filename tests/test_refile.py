from io import BytesIO

import pytest

from archiv import intake, refile, twins
from archiv.core import change_summary, event, label, norm
from archiv.processing import (
    ai_evidence,
    guessed,
    is_payslip,
    kind_supported,
    process_one,
    record_ai_filing,
    same_kind,
    suggestions,
    title_kind,
    work_once,
)

PAYSLIP = """Abrechnung der Brutto/Netto-Bezüge für August 2024
Personal-Nr. 4711 Steuerklasse 1 Krankenkasse Beispielkasse
Muster Fachkräfte GmbH
Stundenlohn 160,00 Std 15,00 2.400,00
Vertrag und Stundenzettel bitte wöchentlich einreichen
Auszahlungsbetrag 1.800,00
"""
SUMMARY = "Abrechnung für August mit Stundenlohn und Auszahlungsbetrag der Muster Fachkräfte GmbH."


def waiting(store, text=PAYSLIP, kind="Vertrag", title="Vertrag Muster Fachkräfte", reason="kind"):
    """A document as the AI service leaves it when it needs a check."""
    doc = store.ingest(BytesIO(text.encode()), f"{hash(text)}.txt", "Scanner-TrueNAS")[0]
    assert process_one(store)
    with store.connect(True) as db:
        db.execute(
            "UPDATE documents SET kind=?,title=?,revision=revision+1 WHERE id=?",
            (label(db, "kind", kind), title, doc),
        )
        db.execute(
            "INSERT INTO document_tags VALUES (?,?,'KI-Mac · Test',0)",
            (doc, label(db, "tag", "Stundenlohn")),
        )
        change_summary(db, doc, SUMMARY, "KI-Mac · Test")
        event(db, doc, "KI-Scan eingeordnet", "KI-Mac · Test")
        d = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
        record_ai_filing(db, d, reason)
    return doc


def work(store):
    while process_one(store) or twins.check_next(store) or refile.check_next(store):
        pass


def test_repeated_recognition_files_what_is_clear(store):
    doc = waiting(store)
    with store.connect(True) as db:
        assert intake.repeat(db) == {"count": 1}
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"]) == ("filed", "Lohnabrechnung"), d
    assert d["title"] == "Lohnabrechnung Muster Fachkräfte" and d["tags"] == ["Stundenlohn"]
    assert not refile.check_next(store)


def test_text_already_read_is_enough(store):
    doc = waiting(store)
    with store.connect(True) as db:
        # As an earlier version has left it, which did not know this type.
        db.execute("DELETE FROM suggestions WHERE field='kind'")
    version = store.detail(doc)["version"]
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"], d["version"]) == ("filed", "Lohnabrechnung", version)
    assert d["title"] == "Lohnabrechnung Muster Fachkräfte"


def test_a_decision_of_the_owner_counts(store):
    doc = waiting(store)
    with store.connect(True) as db:
        event(db, doc, "Bearbeitet", "Galerie · Tags", "Nutzer")
        intake.repeat(db)
    work(store)
    assert store.detail(doc)["state"] == "inbox"


def test_doubts_stay_in_the_inbox(store):
    text = "Muster Verein\nEinladung zum Sommerfest mit Stundenlohn und Auszahlungsbetrag\n" * 3
    doc = waiting(store, text, "Bescheid", "Bescheid Muster Verein")
    work(store)
    d = store.detail(doc)
    assert d["state"] == "inbox"
    with store.connect() as db:
        decisions = db.execute(
            "SELECT count(*) FROM events WHERE doc=? AND action='KI-Prüfung erforderlich'", (doc,)
        ).fetchone()[0]
        # Checked again, but the same reason is not reported twice.
        assert decisions == 1
        assert db.execute("SELECT count(*) FROM filing_checks").fetchone()[0] == 1


LETTER = """Muster Verein
Sehr geehrte Mitglieder,
für den Monat August fehlen uns Stundenlohn und Auszahlungsbetrag der Muster Fachkräfte GmbH.
Mit freundlichen Grüßen
"""


@pytest.mark.parametrize(
    "text,wrong,reason,kind",
    [
        # Whatever the AI is called or was told, its guess does not count.
        ("Muster Klinik\nArztbefund\n" + LETTER, "Bescheid", "kind", "Befund"),
        ("Muster Klinik\nArztbefund\n" + LETTER, "Bescheid", "conflict", "Befund"),
        ("Muster Kasse\nMitgliedsbescheinigung\n" + LETTER, "Vertrag", "kind", "Bescheinigung"),
        (LETTER, "Bescheid", "kind", "Brief"),
        (LETTER, "Vertrag", "conflict", "Brief"),
    ],
)
def test_guessed_types_are_corrected(store, text, wrong, reason, kind):
    doc = waiting(store, text, wrong, f"{wrong} Muster Fachkräfte", reason)
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"]) == ("filed", kind), d
    assert d["title"] == f"{kind} Muster Fachkräfte"


def test_corrected_letter_survives_a_new_recognition(store):
    doc = waiting(store, LETTER, "Bescheid", "Bescheid Verein Sommerfest")
    work(store)
    assert (store.detail(doc)["state"], store.detail(doc)["kind"]) == ("inbox", "Brief")
    with store.connect(True) as db:
        intake.repeat(db)
    work(store)
    assert (store.detail(doc)["state"], store.detail(doc)["kind"]) == ("inbox", "Brief")


def test_supported_type_is_not_replaced(store):
    text = "Muster GmbH\nVertrag über Lieferungen\nLieferschein als Anlage\n" + LETTER
    doc = waiting(store, text, "Vertrag")
    work(store)
    assert store.detail(doc)["kind"] == "Vertrag"


@pytest.mark.parametrize(
    "text,kind",
    [
        ("Muster GmbH\nLieferschein\nMenge", "Lieferschein"),
        ("Auftragsbestatigung\nMuster GmbH", "Auftragsbestätigung"),
        ("Grundsteuerbescheid\nGemeinde", "Bescheid"),
        ("Lieferschein Nr. 5\nMuster", ""),
        ("Angebot vom 3. Mai\nMuster", ""),
        ("Bescheinigung liegt bei\nMuster", ""),
        ("Angebotspreise im Mai", ""),
        ("Befund\nGutachten", ""),
    ],
)
def test_title_lines(text, kind):
    assert title_kind(text)[0] == kind


def test_guessed():
    assert guessed("Mietvertrag", "wir ziehen um") and guessed("Rechnung", "die abrechnung")
    assert not guessed("Vertrag", "den verträgen entsprechend")
    assert not guessed("Lohnabrechnung", "text") and not guessed("Befund", "text")


def test_changed_original_is_not_filed(store):
    doc = waiting(store)
    with store.connect(True) as db:
        intake.repeat(db)
    process_one(store)
    with store.connect() as db:
        path = store.original(db, doc)
    path.chmod(0o600)
    path.write_bytes(b"other")
    work(store)
    assert store.detail(doc)["state"] == "inbox"


@pytest.mark.parametrize(
    "text,kinds",
    [
        (PAYSLIP, ["Lohnabrechnung"]),
        ("Entgeltabrechnung Mai 2024\nMuster GmbH", ["Lohnabrechnung"]),
        ("Muster GmbH\nIhre Lohnabrechnung ist jetzt online", []),
        ("Muster GmbH\nArbeitsvertrag\nzwischen", ["Vertrag"]),
        ("Muster Kasse\nMitgliedsbescheinigung\nfür", ["Bescheinigung"]),
        ("Muster Kasse\nBescheid\nBescheinigung liegt bei", ["Bescheid"]),
    ],
)
def test_types(store, text, kinds):
    with store.connect() as db:
        rows = suggestions(db, [{"number": 1, "text": text}])
    assert [value for key, value, *_ in rows if key == "kind"] == kinds


def test_same_sender_twice(store):
    with store.connect() as db:
        rows = suggestions(
            db, [{"number": 1, "text": "Muster Rechenzentrum GmbH\nRechenzentrum GmbH\nAndere AG"}]
        )
    assert [v for k, v, *_ in rows if k == "party"] == ["Muster Rechenzentrum GmbH", "Andere AG"]


def test_rules():
    assert same_kind("Mietvertrag", "Vertrag") and not same_kind("Lohnabrechnung", "Rechnung")
    assert not is_payslip("Ihre Lohnabrechnung finden Sie im Portal")
    body = " Muster Energie liefert Strom an Frau Beispiel in Kiel, Verbrauch und Zählerstand"
    summary, tags = "Muster Energie Verbrauch und Zählerstand Strom.", ["Strom"]
    title = "Muster Energie"
    for text, reason in [
        ("Stromrechnung" + body, ""),
        ("Zu Ihrer Stromrechnung" + body, "kind"),
        ("Rechnungsnummer 77 Rechnungsbetrag 12" + body, ""),
        ("Mahnung zur Rechnungsnummer 77 Rechnungsbetrag 12" + body, "kind"),
        ("Nebenkostenabrechnung" + body, "kind"),
    ]:
        assert ai_evidence(text, "Rechnung", title, summary, tags) == reason, text
    # A contract that is mentioned nowhere in the document.
    wrong = "Vertrag mit " + summary
    assert ai_evidence("Stromrechnung" + body, "Rechnung", title, wrong, tags) == "content"


@pytest.mark.parametrize(
    "kind,line,ok",
    [
        ("Vertrag", "Mietvertrag zwischen Muster und Beispiel", True),
        ("Bescheid", "Grundsteuerbescheid 2024", True),
        ("Vertrag", "Es geht um Ihren laufenden Mietvertrag", False),
        ("Vertrag", "Wartungsvertrag: 4711", False),
        ("Vertrag", "Rechnung für den Kunden Wartungsvertrag Heizung", False),
        ("Vertrag", "Kündigung Mietvertrag Musterweg", False),
        ("Rechnung", "Abrechnung der Heizkosten", False),
    ],
)
def test_compound_supports_the_type(kind, line, ok):
    assert kind_supported(norm(kind), norm(line + " Wohnung im ersten Stock"), False) is ok


def test_clear_documents_do_not_wait_for_the_whole_inbox(store):
    first = waiting(store)
    others = [waiting(store, PAYSLIP + f"Beleg {n}") for n in range(3)]
    with store.connect(True) as db:
        intake.repeat(db)
    for _ in range(3):
        assert work_once(store, refile)
    assert store.detail(first)["state"] == "filed"
    assert store.detail(others[-1])["job"] == "queued"
    # Without the search for duplicates, nothing is filed.
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done'")
        db.execute("DELETE FROM twin_checks")
    assert not refile.check_next(store)
