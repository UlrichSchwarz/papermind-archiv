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
    inner["From"] = "demo@example.invalid"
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
    raw = f"Subject: Rechnung\nFrom: demo@example.invalid\nDate: {date}\n\nText\n".encode()
    doc, _ = store.ingest(BytesIO(raw), "mail.eml")
    process_one(store)
    assert store.detail(doc)["day"] == day


def part(content, *headers):
    return "\n".join((*headers, "", content))


def multipart(*parts, kind="mixed", head="Subject: Rechnung\nFrom: demo@example.invalid"):
    lines = [head, "MIME-Version: 1.0", f"Content-Type: multipart/{kind}; boundary={kind}", ""]
    for p in parts:
        lines += ["--" + kind, p]
    return "\n".join([*lines, f"--{kind}--", ""])


def text_of(store, raw):
    doc, _ = store.ingest(BytesIO(raw if isinstance(raw, bytes) else raw.encode()), "mail.eml")
    process_one(store)
    detail = store.detail(doc)
    assert detail["job"] == "done", detail["error"]
    with store.connect() as db:
        rows = db.execute("select text from pages where doc=? order by number", (doc,)).fetchall()
    return " ".join(r[0] for r in rows), detail


def names(store):
    with store.connect() as db:
        return [r[0] for r in db.execute("select name from documents order by id")]


def test_unnamed_pdf_is_imported_last(store):
    raw = multipart(
        part("Hallo", "Content-Type: text/plain"),
        part("Ohne Namen", "Content-Type: application/pdf"),
        part(
            "Mit Namen", "Content-Type: text/plain; name=a.txt", "Content-Disposition: attachment"
        ),
        part("Marke", "Content-Type: application/pdf", "Content-Disposition: attachment"),
        part("Logo", "Content-Type: image/png"),
    ).encode()
    assert ingest_message(store, raw, {"order": 1, "scope": 1, "include": "*"}) == "pending"
    with store.connect() as db:
        rows = db.execute("select d.name,i.source from imports i join documents d on d.id=i.doc")
        found = {(name, source.rsplit("/", 1)[1]) for name, source in rows}
    # Numbers of mails imported before must not move.
    assert found == {("a.txt", "1"), ("Anhang.pdf", "2"), ("Anhang.pdf", "3")}


def test_damaged_attachment_does_not_hide_the_others(store):
    def message(name):
        return multipart(
            part("Hallo", "Content-Type: text/plain"),
            part(
                "A",
                f"Content-Type: application/pdf; name={name}",
                "Content-Disposition: attachment",
                "Content-Transfer-Encoding: base64",
            ),
            part("Gut", "Content-Type: text/plain; name=b.txt", "Content-Disposition: attachment"),
        ).encode()

    rule = {"order": 1, "scope": 1, "include": "*.pdf,*.txt"}
    for _ in range(2):
        with pytest.raises(ValueError, match=r"nicht eindeutig lesbar: a\.pdf"):
            ingest_message(store, message("a.pdf"), rule)
        assert names(store) == ["b.txt"]
    # A damaged file the rule does not ask for is no reason to stop.
    assert ingest_message(store, message("logo.png"), rule) == "pending"


def test_empty_attachment_does_not_hide_the_others(store):
    raw = message_from_bytes(message(), policy=policy.default)
    raw.add_attachment(b"", maintype="application", subtype="pdf", filename="leer.pdf")
    raw.add_attachment(b"Gut", maintype="text", subtype="plain", filename="gut.txt")
    with pytest.raises(ValueError, match=r"nicht eindeutig lesbar: leer\.pdf"):
        ingest_message(store, raw.as_bytes(), {"order": 1, "scope": 1, "include": "*"})
    assert names(store) == ["test.txt", "gut.txt"]


def test_unreadable_section_is_reported(store):
    raw = multipart(
        part("Hallo", "Content-Type: text/plain"),
        part("Verloren", "Content-Type: multipart/mixed"),
        part("Gut", "Content-Type: text/plain; name=b.txt", "Content-Disposition: attachment"),
    ).encode()
    with pytest.raises(ValueError, match="nicht eindeutig lesbar"):
        ingest_message(store, raw, {"order": 1, "scope": 1, "include": "*.txt"})
    assert names(store) == ["b.txt"]


@pytest.mark.parametrize("line", ["Subject:   ", "Subject: Test\nFrom: =?utf-8?q?=C3?= <@", "X: 1"])
def test_unusual_headers(store, line):
    raw = f"{line}\nMessage-ID: <a@example.invalid>\nTo: a@\n\nInhalt\n"
    text, detail = text_of(store, raw)
    assert "Inhalt" in text and detail["title"].strip()


def test_header_the_parser_cannot_read():
    from archiv import extract

    class Broken(dict):
        def get(self, *args):
            raise IndexError

        def raw_items(self):
            return [("SUBJECT", "Rechnung\n \udce4")]

    assert extract.header(Broken(), "Subject") == "Rechnung ?"
    assert extract.header(Broken(), "From") == ""


def test_html_without_closed_head_and_with_cells(store):
    raw = (
        "Subject: Test\nContent-Type: text/html; charset=utf-8\n\n"
        "<html><head><title>Fenstertitel</title><style>x{}</style>"
        "<body><table><tr><td>Betrag</td><td>84,20</td></tr></table>Ende\0gut"
    )
    text, _ = text_of(store, raw)
    assert "Betrag 84,20" in text and "Endegut" in text and "Fenstertitel" not in text


def test_all_text_sections_are_searchable(store):
    plain, html = "Content-Type: text/plain", "Content-Type: text/html"
    inner = multipart(
        part("Kurz", plain), part("<p>Kurzfassung</p>", html), kind="alternative", head="X: 1"
    )
    second = inner.replace("alternative", "anders").replace(
        "multipart/anders", "multipart/alternative"
    )
    raw = multipart(
        inner,
        part("Mittelteil", plain),
        second.replace("Kurz\n", "Nachtrag\n"),
        part("<b>Fußzeile</b>", html),
    )
    text, _ = text_of(store, raw)
    for word in ("Kurz", "Mittelteil", "Nachtrag", "Fußzeile"):
        assert text.count(word) == 1, word
    assert "Kurzfassung" not in text


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
@pytest.mark.parametrize("header", ["", "Content-Type: text/plain; charset=us-ascii\n"])
def test_text_without_declared_charset(store, encoding, header):
    text, _ = text_of(store, f"Subject: Test\n{header}\nKäse für 5 €\n".encode(encoding))
    assert "Käse für 5 €" in text


class Server(Inbox):
    def response(self, name):
        return name, [b"7"]


RULE = {"order": 1, "scope": 1, "action": 3, "days": 7, "include": "*.txt"}


def test_wrong_size_from_the_server(store):
    class Rounded(Server):
        def uid(self, cmd, *args):
            if cmd == "FETCH" and args[-1] == "(RFC822.SIZE)":
                return "OK", [b"RFC822.SIZE 1"]
            return super().uid(cmd, *args)

    assert poll(store, Rounded(), [RULE])["pending"] == 1


def test_message_that_drops_the_connection_is_passed_over(store):
    import imaplib

    class Dropping(Server):
        lost = False

        def uid(self, cmd, *args):
            if cmd == "SEARCH":
                return "OK", [b"1 2"]
            self.lost |= args[0] == b"1"
            if self.lost:
                raise imaplib.IMAP4.abort("weg")
            return super().uid(cmd, *args)

    counts = poll(store, Dropping(), [RULE])
    assert counts["errors"] == 1 and not names(store)
    counts = poll(store, Dropping(), [RULE])
    assert counts["errors"] == 1 and counts["pending"] == 1
    assert names(store) == ["test.txt"]


def test_changed_account_forgets_ignored_messages(store, monkeypatch):
    from archiv import mail

    cfg = {"mode": "active", "host": "a.invalid", "user": "x", "password": "y", "rules": [RULE]}
    used = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, *args):
            return "OK", []

    monkeypatch.setenv("PAPERMIND_MAIL", "x")
    monkeypatch.setattr(mail, "accounts", lambda: {"id": cfg})
    monkeypatch.setattr(mail, "Archive", lambda: store)
    monkeypatch.setattr(mail, "connect", lambda cfg: Client())
    empty = dict.fromkeys(("skip", "pending", "ready", "errors", "blocked"), 0)
    monkeypatch.setattr(mail, "poll", lambda *a, mailbox, **k: used.append(mailbox) or empty)
    mail.main()
    cfg = {**cfg, "host": "b.invalid"}
    mail.main()
    assert len(set(used)) == 2
