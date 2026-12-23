import base64
from email import message_from_bytes, policy
from email.message import EmailMessage
from io import BytesIO

import pytest

from archiv.processing import process_one


def message():
    m = EmailMessage()
    m["Subject"] = "Prüfung"
    m["From"] = "Test <demo@example.invalid>"
    m["Date"] = "Mon, 21 Dec 2026 10:00:00 +0100"
    m.set_content(
        '<html><head><style>hidden</style></head><body><p>Käseprobe</p><script>hidden</script><img src="https://example.invalid/a"></body></html>',
        subtype="html",
    )
    m.add_attachment(b"Anhangstest", maintype="text", subtype="plain", filename="../../test.txt")
    return m.as_bytes()


def test_mail(store):
    data = message()
    doc, _ = store.ingest(BytesIO(data), "mail.eml")
    process_one(store)
    with store.connect() as db:
        assert db.execute("select state from jobs").fetchone()[0] == "done"
        assert store.original(db, doc).read_bytes() == data
        assert tuple(db.execute("select title,party,day,kind from documents").fetchone()) == (
            "Prüfung",
            "Test",
            "2026-12-21",
            "E-Mail",
        )
        text = db.execute("select text from pages").fetchone()[0]
        assert "Käseprobe" in text and "hidden" not in text and "test.txt" in text


from archiv.mail import ingest_message, poll


class Inbox:
    def __init__(self):
        self.raw = message()
        self.marks = []

    def select(self, name, readonly):
        self.readonly = readonly
        return "OK", []

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b"1"]
        if cmd == "FETCH" and args[-1] == "(RFC822.SIZE)":
            return "OK", [b"RFC822.SIZE %d" % len(self.raw)]
        if cmd == "FETCH":
            assert args[-1] == "(BODY.PEEK[])"
            return "OK", [(b"", self.raw)]
        assert cmd == "STORE" and not self.readonly
        self.marks.append(args[-1])
        return "OK", []


def test_restart(store):
    mailbox = Inbox()
    rules = [
        {
            "order": 1,
            "scope": 3,
            "action": 3,
            "days": 30,
            "subject": "prüfung",
            "include": "*.txt",
            "tags": ["Demo"],
        }
    ]
    assert poll(store, mailbox, rules, ack=True)["pending"] == 1
    process_one(store)
    assert poll(store, mailbox, rules, ack=True)["pending"] == 1
    process_one(store)
    assert poll(store, mailbox, rules)["ready"] == 1
    assert not mailbox.marks
    assert poll(store, mailbox, rules, ack=True)["ready"] == 1
    assert mailbox.marks == [r"(\Seen)"]
    with store.connect() as db:
        assert db.execute("select count(*) from imports").fetchone()[0] == 2
        assert db.execute("select count(*) from document_tags").fetchone()[0] == 2
        assert (
            db.execute("select count(*) from pages where text like '%Anhangstest%'").fetchone()[0]
            == 1
        )


def test_filter(store):
    mailbox = Inbox()
    rule = {"order": 2, "scope": 1, "action": 5, "days": 7, "keyword": "Done", "include": "*.pdf"}
    assert poll(store, mailbox, [rule], ack=True)["skip"] == 1
    rule.update(include="*.TXT")
    assert poll(store, mailbox, [rule], ack=True)["pending"] == 1
    process_one(store)
    assert poll(store, mailbox, [rule], ack=True)["ready"] == 1
    assert mailbox.marks == ["(Done)"]


def test_retry_delay(store, monkeypatch):
    import pytest

    from archiv import mail

    class Counted(Inbox):
        downloads = 0

        def response(self, name):
            return name, [b"7"]

        def uid(self, cmd, *args):
            self.downloads += cmd == "FETCH" and args[-1] == "(BODY.PEEK[])"
            return super().uid(cmd, *args)

    now = mail.time.time()
    monkeypatch.setattr(mail.time, "time", lambda: now)
    mailbox = Counted()
    rule = {"order": 1, "scope": 1, "action": 3, "days": 7, "include": "*.txt"}
    assert poll(store, mailbox, [rule], ack=True)["pending"] == 1
    with store.connect(True) as db:
        db.execute("update jobs set state='error',error='Passwort'")
    for _ in range(3):
        assert poll(store, mailbox, [rule], ack=True)["blocked"] == 1
    assert mailbox.downloads == 2 and not mailbox.marks
    now += 601
    assert poll(store, mailbox, [rule], ack=True)["blocked"] == 1
    assert mailbox.downloads == 3
    # Once the user has resolved the document, the message is acknowledged.
    with store.connect(True) as db:
        db.execute("update jobs set state='done'")
    now += 3601
    assert poll(store, mailbox, [rule], ack=True)["ready"] == 1
    assert mailbox.marks == [r"(\Seen)"]
    with store.connect() as db:
        assert not db.execute("select 1 from settings where key like 'mail-retry/%'").fetchone()

    def broken(*args):
        raise ValueError("Unlesbar")

    monkeypatch.setattr(mail, "ingest_message", broken)
    for _ in range(3):
        assert poll(store, mailbox, [rule], ack=True)["errors"] == 1
    assert mailbox.downloads == 5
    assert not mail.postponed(store, "mail-retry/unbekannt")[0]
    with pytest.raises(ValueError):
        broken()


def test_paused_rule(store):
    mailbox = Inbox()
    assert not any(poll(store, mailbox, [{"order": 1, "active": False}], ack=True).values())
    assert mailbox.marks == []


def forwarded():
    inner = EmailMessage()
    inner["Subject"] = "Ihre Rechnung / Dezember"
    inner["From"] = "lieferant@example.invalid"
    inner.set_content("Originaltext der Rechnung")
    inner.add_attachment(b"Innen", maintype="text", subtype="plain", filename="innen.txt")
    outer = EmailMessage()
    outer["Subject"] = "Weiterleitung"
    outer["From"] = "demo@example.invalid"
    outer.set_content("Siehe Anhang")
    outer.add_attachment(inner)
    outer.add_attachment(b"Aussen", maintype="text", subtype="plain", filename="aussen.txt")
    return outer.as_bytes()


def test_forwarded_message_is_searchable(store):
    doc, _ = store.ingest(BytesIO(forwarded()), "mail.eml")
    process_one(store)
    assert store.detail(doc)["job"] == "done"
    with store.connect() as db:
        text = db.execute("select text from pages").fetchone()[0]
    for part in ("Siehe Anhang", "Originaltext der Rechnung", "aussen.txt", "innen.txt"):
        assert part in text


def test_forwarded_message_does_not_block_attachments(store):
    rule = {"order": 1, "scope": 1, "include": "*.txt"}
    assert ingest_message(store, forwarded(), rule) == "pending"
    with store.connect() as db:
        names = [r[0] for r in db.execute("select name from documents order by id")]
    assert names == ["aussen.txt", "innen.txt"]


def test_forwarded_message_can_be_imported(store):
    rule = {"order": 1, "scope": 1, "include": "*.eml"}
    raw = forwarded()
    assert ingest_message(store, raw, rule) == "pending"
    assert process_one(store)
    doc = store.detail(1)
    assert doc["job"] == "done" and doc["name"] == "Ihre Rechnung - Dezember.eml"
    assert ingest_message(store, raw, rule) == "ready"


def test_nested_forward_is_kept_as_file(store):
    outer = EmailMessage()
    outer["Subject"] = "Zweite Weiterleitung"
    outer.set_content("Außen")
    outer.add_attachment(message_from_bytes(forwarded(), policy=policy.default))
    rule = {"order": 1, "scope": 1, "include": "*"}
    assert ingest_message(store, outer.as_bytes(), rule) == "pending"
    with store.connect() as db:
        names = [r[0] for r in db.execute("select name from documents order by id")]
    assert names == ["Weiterleitung.eml", "aussen.txt", "Ihre Rechnung - Dezember.eml"]


@pytest.mark.parametrize("damage", ["base64", "truncated"])
def test_damaged_forward_is_reported(store, damage):
    inner = EmailMessage()
    inner["Subject"] = "Rechnung"
    inner.set_content("Text")
    inner.add_attachment(b"PDF", maintype="application", subtype="pdf", filename="r.pdf")
    data, encoding = inner.as_bytes(), b""
    if damage == "base64":
        data, encoding = base64.encodebytes(data), b"Content-Transfer-Encoding: base64\n"
    else:
        data = data[: data.index(b"Content-Type: application/pdf")]
    raw = (
        b"Subject: Fwd\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary=O\n\n"
        b"--O\nContent-Type: text/plain\n\nsiehe\n--O\nContent-Type: message/rfc822\n"
        + encoding
        + b"\n"
        + data
        + b"\n--O--\n"
    )
    with pytest.raises(ValueError, match="nicht eindeutig lesbar"):
        ingest_message(store, raw, {"order": 1, "scope": 1, "include": "*.pdf"})


@pytest.mark.parametrize(
    ("date", "day"),
    [
        ("Sat, 31 Dec 2022 23:30:00 +0000", "2023-01-01"),
        ("Sun, 01 Jan 2023 00:30:00 +0100", "2023-01-01"),
        ("Sat, 31 Dec 2022 23:30:00 -0000", "2022-12-31"),
    ],
)
def test_mail_day_in_local_time(store, date, day):
    raw = f"Subject: Rechnung\nFrom: a@example.invalid\nDate: {date}\n\nText\n".encode()
    doc, _ = store.ingest(BytesIO(raw), "mail.eml")
    process_one(store)
    assert store.detail(doc)["day"] == day
