import json
import logging
import os
import re
import shutil
import tempfile
import time
import unicodedata
from datetime import date
from pathlib import Path

from . import edits, history, kinds, stains, twins
from .contracts import BlankPages
from .core import (
    BASIC,
    UNCHECKED,
    activate,
    checksum,
    event,
    label,
    nfkc,
    norm,
    refkey,
    sync_dir,
    update_meta,
)
from .isolation import read_file, sandbox
from .pause import updating
from .sheets import MONTHS, original_page, several_warning

# A document that takes the whole service down must not do so after every restart.
MAX_ATTEMPTS = 3
# A hostile document can contain millions of lines and values. Real ones stay far below.
MAX_LINES = 20_000
MAX_VALUES = 50
MAX_TITLE_TEXT = 60_000
# Page warning written by extract.py, which runs only inside the sandbox.
LATE = "Zeitlimit der Texterkennung erreicht"
# Asking for a new recognition is no decision about the document.
REPEATED = "Verarbeitung angefordert"
# Whoever turns a page or leaves out a blank one has not decided about title, type or filing.
NEUTRAL = (
    REPEATED,
    edits.TURNED,
    edits.HIDDEN,
    edits.RESTORED,
    "Vorschau gedreht",
    "Dublette · beide behalten",
)
DECISION = "actor='Nutzer' AND action NOT IN ({})".format(",".join(f"'{a}'" for a in NEUTRAL))


ADDRESSEE = {"herr", "herrn", "frau", "familie", "eheleute", "herrn und frau", "an"}


def is_payslip(text):
    """The form of nearly every German payslip names itself like this, not as a Lohnabrechnung."""
    lines = [norm(" ".join(line.split())) for line in text.splitlines() if line.strip()]
    return any(
        re.search(r"\babrechnung der brutto\s?/?\s?-?\s?netto\s?-?\s?bezüge\b", line)
        or re.search(r"\bentgeltbescheinigung nach § ?108\b", line)
        or (
            i < 25
            and len(line) <= 60
            and re.match(
                r"(?:lohn|gehalts?|entgelt|verdienst|bezüge|lohn\s?-?\s?(?:und|/|u\.)\s?gehalts)-?\s?"
                r"abrechnung\b(?! (?:für die|ist|wird|wurde|und))",
                line,
            )
        )
        for i, line in enumerate(lines[:MAX_LINES])
    )


# Types that a document prints as its own title, with the forms in which they stand there.
TITLES = {
    "Auftragsbestätigung": r"auftragsbest[äa]tigung",
    "Bestellbestätigung": r"bestellbest[äa]tigung",
    "Versicherungsschein": r"versicherungsschein|versicherungspolice",
    "Bescheinigung": r"bescheinigung",
    "Bescheid": r"bescheid",
    "Vertrag": r"vertrag",
    "Kontoauszug": r"kontoauszug",
    "Lieferschein": r"lieferschein",
    "Angebot": r"angebot|kostenvoranschlag",
    "Gutschrift": r"gutschrift",
    "Quittung": r"quittung",
    "Kündigung": r"kündigung",
    "Befund": r"befund|befundbericht",
    "Gutachten": r"gutachten",
    "Protokoll": r"protokoll",
    "Zertifikat": r"zertifikat",
    "Zeugnis": r"zeugnis",
    "Preisliste": r"preisliste",
}
# A number, a date or a sentence follows where the word only refers to another document.
REFERENCE = r"(?!\w|-|\s*(?:[:.,;]|\d|(?:nr|nummer|datum|vom|von|und|oder|ist|sind|wird|wurde|liegt|bitte)\b))"


def title_kind(text):
    """The one type a page names in a short line at its beginning, with that line."""
    lines = [line for line in text[:MAX_TITLE_TEXT].splitlines() if line.strip()][:25]
    found = {}
    for line in lines:
        short = norm(" ".join(line.split()))
        if len(short) <= 60:
            for kind, words in TITLES.items():
                if re.match(rf"\w{{0,40}}(?:{words}){REFERENCE}", short):
                    found.setdefault(kind, line)
                    break
    return next(iter(found.items())) if len(found) == 1 else ("", "")


# If none of these is anywhere in the text, the AI has guessed the type.
MENTIONED = {
    "vertrag": r"vertr[aä]g|vereinbarung",
    "bescheid": r"bescheid(?!en|ig)",
    "rechnung": r"(?<!ab)rechnung",
    "mahnung": r"mahnung|zahlungserinnerung",
    "angebot": r"angebot|kostenvoranschlag",
    "kontoauszug": r"kontoausz[uü]g",
    "gutschrift": r"gutschrift",
}


def guessed(kind, source):
    """The word of this type is nowhere in the text, not even as part of a longer one."""
    k = norm(kind)
    return any(
        k.endswith(word) and not k.endswith("abrechnung") and not re.search(forms, source)
        for word, forms in MENTIONED.items()
    )


def same_kind(a, b):
    """A Mietvertrag is a Vertrag. An Abrechnung is no Rechnung."""
    a, b = sorted((norm(a), norm(b)), key=len)
    return a == b or bool(
        a and b.endswith(a) and not (a == "rechnung" and b.endswith("abrechnung"))
    )


def retitled(title, old, new):
    return re.sub(rf"(?i)\b{re.escape(old)}\b", lambda _: new, title) if old else title


# Years with two digits are common on older receipts.
DAY = r"(\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d\d)(?!\.?\d)|\d{4}-\d{2}-\d{2})"
# The end of a period or a deadline says nothing about when a document was written.
UNTIL = re.compile(r"\bbis(?:\s+(?:zum|spätestens|einschließlich|inkl\.?))*\s*$")


def full_year(year, ahead=10):
    """The year 13 is 2013, but 98 is 1998. A deadline may lie some years ahead."""
    if len(str(year)) > 2:
        return int(year)
    value = 2000 + int(year)
    return value if value <= date.today().year + ahead else value - 100


def printed_day(value, ahead=10):
    """The date in a match of DAY, or nothing if there is no such day."""
    parts = re.findall(r"\d+", value)
    if "-" not in value:
        parts.reverse()
    try:
        return date(full_year(parts[0], ahead), int(parts[1]), int(parts[2])).isoformat()
    except ValueError:
        return ""


def letter_date(line):
    """The date line of a letter: a place and a date, and nothing else."""
    m = re.fullmatch(
        r"[^\W\d_][^\d,;:]{1,40},?\s+(?:(?:den|am)\s+)?(\d{1,2})\.\s?(?:(\d{1,2})\.|([^\W\d_]{3,9})\.?)\s?(\d{4}|\d\d)",
        line,
    )
    # Without a comma this could be any sentence that ends with a date.
    if not m or not re.search(r",|\bden\b", line[: m.start(1)]):
        return ""
    if re.search(r"\bbis\b", norm(line[: m.start(1)])):
        return ""
    if m[3] and norm(m[3]) not in MONTHS:
        return ""
    try:
        month = MONTHS[norm(m[3])] if m[3] else int(m[2])
        return date(full_year(m[4], 0), month, int(m[1])).isoformat()
    except ValueError:
        return ""


COMPANY = re.compile(r".{2,65}\b(gmbh|ag|kg|e\.v\.|eg|gbr|versicherung)")
AUTHORITY = re.compile(r"(stadtwerke|finanzamt|sparkasse|amtsgericht)\s")
# The small line above the address: a name, then a street or a post office box, then the town.
RETURN_LINE = re.compile(
    r"(.{2,80}?)(?:\s[-–—]\s|\s?[·•|,*]\s)\s?"
    r"(?:postfach\b|[^\W\d][^,|·•:]{1,40}?\s\d{1,4}\s?[a-z]?\b).{0,40}\b\d{5}\s[^\W\d].{0,40}",
    re.IGNORECASE,
)
SALUTATION = re.compile(r"(?:sehr geehrte[rs]?|guten tag|hallo|liebe[rs]?)\b")
GREETING = re.compile(
    r"(?:mit )?(?:freundliche[nr]?|beste[nr]?|herzliche[nr]?|viele[n]?) gr[üu](?:ß|ss)en?\b"
)
# On the line before, these words say that a date is not the one of the letter.
OTHER_DAY = re.compile(r"(?::|\b(?:geb\w*|geburtsdatum|von|vom|ab|am|bis|zum|seit|\w*termin))\.?$")


def spelled(name, lines):
    """The name as the page writes it best. Small print often loses the dots of an umlaut."""

    def bare(value):
        return "".join(unicodedata.normalize("NFD", c)[0].lower()[0] for c in value)

    spellings = [name]
    for line in lines:
        at = bare(line).find(bare(name))
        if at >= 0:
            spellings.append(line[at : at + len(name)])
    return max(spellings, key=lambda v: sum(c in "äöüÄÖÜ" for c in v))


def return_address(lines):
    """The sender in the small line above the address, with that line."""
    for i, line in enumerate(lines[:40]):
        if SALUTATION.match(norm(line)):
            break
        m = RETURN_LINE.fullmatch(line)
        if not m or i and norm(lines[i - 1]) in ADDRESSEE:
            continue
        name = m[1].strip(" -–—·•|,*")
        text = norm(name)
        if ":" in name or re.search(r"\d$", name) or re.match(r"(?:herrn?|frau|familie)\b", text):
            continue
        company = COMPANY.fullmatch(text) or AUTHORITY.match(text) or "versicherung" in text
        if company or any(norm(x) in ADDRESSEE | {"firma"} for x in lines[i + 1 : i + 9]):
            return spelled(name, lines), line
    return "", ""


def letterhead(lines):
    """A company above its own address and telephone number, with that line.

    Next to a logo or on a grey background, the recognition adds characters to the name or puts
    it further down. The address of a recipient has no telephone number.
    """
    for i, line in enumerate(lines[:40]):
        m = re.match(r"(.{2,65}\b(?:GmbH|AG|KG|OHG|UG|GbR|eG|e\.\s?V\.))(?!\w).{0,12}$", line)
        if not m or i and norm(lines[i - 1]) in ADDRESSEE | {"firma"}:
            continue
        below = [norm(x) for x in lines[i + 1 : i + 5]]
        if any(re.search(r"\b\d{5}\s[^\W\d]", x) for x in below[:2]) and any(
            re.search(r"\b(?:tel|telefon|telefax|fax)\b|www\.|@", x) for x in below
        ):
            return m[1], line
    return "", ""


def signature(lines):
    """The company below the greeting at the end of a letter, with that line."""
    for i, line in enumerate(lines):
        if not GREETING.match(norm(line)):
            continue
        below = lines[i + 1 : i + 5]
        for k, name in enumerate(below):
            whole = re.sub(r"(?i)^ihre?\s", "", name)
            # "Ihre" belongs to the name, which can go on in the next line.
            if whole != name and not COMPANY.fullmatch(norm(whole)) and below[k + 1 :]:
                whole += " " + below[k + 1]
            if COMPANY.fullmatch(norm(whole)) or AUTHORITY.match(norm(whole)):
                return whole, name
    return "", ""


def lone_date(lines):
    """A date that stands alone in the head of a letter, unless there are several."""
    found = {}
    addressed = greeted = False
    for i, line in enumerate(lines[:40]):
        greeted = greeted or bool(SALUTATION.match(norm(line)))
        written = re.fullmatch(r"\d{1,2}\.\s?[^\W\d_]{3,9}\.?\s?\d{4}", line)
        # Numbers alone may also come from a table. Only above the salutation they are clear.
        numbers = not greeted and re.fullmatch(r"\d{1,2}\.\s?\d{1,2}\.\s?\d{4}", line)
        # With a place in front it is the same line that letter_date() knows.
        day = letter_date("Ort, " + line) if addressed and (written or numbers) else ""
        if day and not OTHER_DAY.search(norm(lines[i - 1])):
            found.setdefault(day, line)
        addressed = addressed or norm(line) in ADDRESSEE
    return next(iter(found.items())) if len(found) == 1 else ("", "")


def total_premium(lines):
    """The amount of an insurance bill, which stands behind the day when it is due."""
    found = {}
    for page, line in lines:
        m = re.match(
            r"(?i)gesamt\s?-?\s?beitrag\b\s*(?:\([^)]{0,60}\))?\s*"
            r"(?:(?:fällig|zahlbar)\s+(?:zum|am|bis)\s+(?:zum\s+)?" + DAY + r")?"
            r"\s*:?\s*(EUR|€)?\s*(-?\d[\d. ]*,\d\d)(?![.,]?\d)\s*(€|EUR|CHF)?",
            line,
        )
        if m:
            currency = (m[4] or m[2] or "").upper().replace("€", "EUR")
            found.setdefault(m[3], (page, line, currency))
    return next(iter(found.items())) if len(found) == 1 else ("", ())


def suggestions(db, pages):
    found = []

    def add(key, value, page, line, rule):
        same = [norm(v) for k, v, *_ in found if k == key]
        if value and len(value) <= 250 and len(same) < MAX_VALUES and norm(value) not in same:
            found.append((key, value, page, line[:300], rule))

    known = [
        (r[0], r[1])
        for r in db.execute("""SELECT key,name FROM labels WHERE category='party'
        UNION ALL SELECT a.alias,l.name FROM aliases a JOIN labels l ON a.key=l.key AND a.category=l.category WHERE l.category='party'""")
    ]
    rules = db.execute("SELECT * FROM rules WHERE active=1").fetchall()
    # Long runs of spaces make the patterns below backtrack for minutes to days. They run
    # in the web process and hold the interpreter lock, so nothing else would respond.
    lines = [
        (p["number"], " ".join(line.split()))
        for p in pages
        for line in nfkc(p["text"]).splitlines()
        if line.strip()
    ][:MAX_LINES]
    invoice = False
    heading = None
    warning = False
    home = None
    for i, (page, line) in enumerate(lines):
        text = norm(line)
        # After "Herrn" or "Frau" comes the recipient, even if the archive knows the name.
        if i < 7 and page == 1 and not (i and norm(lines[i - 1][1]) in ADDRESSEE):
            match = next((v for k, v in known if text == k), None)
            if match or COMPANY.fullmatch(text) or AUTHORITY.match(text):
                # The same sender often stands there twice, once with the first half of the name.
                name = norm(match or line)
                if not any(
                    f[0] == "party" and (name in norm(f[1]) or norm(f[1]) in name) for f in found
                ):
                    add("party", match or line, page, line, "Briefkopf")
        if re.match(r"^(?:\d+\.\s*)?(mahnung|zahlungserinnerung)\b", text):
            warning = True
            add("kind", "Mahnung", page, line, "Überschrift")
        if re.match(r"^(?:strom|jahres|abschlags|schluss)?rechnung\b(?!\s*(?:nr|nummer))", text):
            heading = (page, line)
        for word, value in [
            ("kontoauszug", "Kontoauszug"),
            ("vertrag", "Vertrag"),
            ("bescheid", "Bescheid"),
        ]:
            if re.match(r"^\w*" + word + r"\b", text):
                add("kind", value, page, line, "Überschrift")
        m = re.search(
            r"(?i)\b(?:rechnungs?\s*[-.]?\s*(?:nummer|nr\.?|no\.?|#)|belegnummer|invoice\s*(?:number|no\.?))\s*[:#-]?\s*([\w./-]+(?:[ ]+\d+)*(?=\s*$)|[\w./-]+)",
            line,
        )
        if m:
            invoice = True
            # In a table header the next column title follows instead of a number.
            if re.search(r"\d", m[1]):
                number = re.sub(r"(?<=\d) +(?=\d)", "", m[1])
                add("reference", number, page, line, "Rechnungsnummer")
        m = re.search(
            r"(?i)^(rechnungsdatum|belegdatum|datum|fällig(?:keit| am)?|zahlbar bis|invoice date)\s*:?\s*"
            + DAY
            + r"(?!\s*bis\b)",
            line,
        )
        if m:
            due = norm(m[1]).startswith(("fällig", "zahlbar"))
            add("due" if due else "day", printed_day(m[2], 10 if due else 0), page, line, m[1])
        m = re.search(
            r"(?i)^(?:gesamtbetrag|rechnungsbetrag|endbetrag|summe brutto)\s*:?\s*(?:EUR|€)?\s*(-?[\d. ]+,\d\d)(?![.,]?\d)\s*(€|EUR|CHF|USD)?",
            line,
        )
        if m:
            add("amount", m[1].strip(), page, line, "Gesamtbetrag")
            if m[2] or "€" in line or "EUR" in line.upper():
                add(
                    "currency",
                    "EUR" if not m[2] or m[2] == "€" else m[2].upper(),
                    page,
                    line,
                    "Währung",
                )
        if "stromlieferung" in text:
            home = (page, line)
        for r in rules:
            if norm(r["phrase"]) in text:
                if r["auto"]:
                    # Otherwise the same value found without the rule would keep it from filing.
                    same = (r["field"], norm(r["value"]))
                    found[:] = [f for f in found if (f[0], norm(f[1])) != same]
                add(r["field"], r["value"], page, line, f"Regel {r['id']}.{r['version']}")
    # Only if nothing more precise was found, so that no contradiction arises.
    if not any(f[0] == "day" for f in found):
        for page, line in lines[:40]:
            if page == 1 and (day := letter_date(line)):
                add("day", day, page, line, "Briefdatum")
                break
    first = [(n, line) for n, line in lines if n == 1]
    head = [line for _, line in first]
    if not any(f[0] == "day" for f in found):
        day, line = lone_date(head)
        add("day", day, 1, line, "Briefdatum")
    if not any(f[0] == "party" for f in found):
        name, line = return_address(head)
        page, rule = 1, "Zeile über der Anschrift"
        if not name:
            rule = "Briefkopf"
            name, line = letterhead(head)
        if not name:
            rule = "Unterschrift"
            for page in dict.fromkeys(n for n, _ in lines):
                name, line = signature([x for n, x in lines if n == page])
                if name:
                    break
        add("party", next((v for k, v in known if norm(name) == k), name), page, line, rule)
    if not any(f[0] == "amount" for f in found):
        value, place = total_premium(lines)
        if value:
            page, line, currency = place
            add("amount", value.strip(), page, line, "Gesamtbeitrag")
            if not any(f[0] == "currency" for f in found):
                add("currency", currency, page, line, "Währung")
    # Several letters can share a reference. The date tells them apart.
    if any(f[0] == "day" for f in found) and not any(f[0] == "reference" for f in found):
        for page, line in lines[:60]:
            m = re.match(
                r"(?i:referenz(?:nummer|\s?-?\s?nr\.?))\s*:?\s*((?:[A-Z]{1,5} )?[\w./-]*\d[\w./-]*)$",
                line,
            )
            if page == 1 and m:
                add("reference", m[1], page, line, "Referenznummer")
                break
    if heading and invoice and not warning:
        add("kind", "Rechnung", *heading, "Überschrift und Rechnungsnummer")
    if is_payslip("\n".join(line for _, line in first)):
        # Words like Vertrag also begin lines on a payslip. Only an own rule knows better.
        found[:] = [f for f in found if f[0] != "kind" or f[4].startswith("Regel ")]
        if not any(f[0] == "kind" for f in found):
            line = next((x for _, x in first if "abrechnung" in norm(x)), first[0][1])
            add("kind", "Lohnabrechnung", 1, line, "Lohnabrechnung")
    elif not any(f[0] == "kind" for f in found):
        # An invoice also names the order or the delivery it belongs to.
        value, line = ("", "") if heading or invoice else title_kind("\n".join(x for _, x in first))
        if value:
            add("kind", value, 1, line, "Überschrift")
    # A letter also mentions when something was bought or agreed. That is not its own date.
    if not any(f[0] == "day" for f in found) and any(
        f[0] == "kind" and norm(f[1]).endswith(("vertrag", "rechnung", "quittung")) for f in found
    ):
        for page, line in lines:
            m = re.match(r"(?i)(kaufdatum|vertragsdatum)\s*:?\s*" + DAY + r"(?!\s*bis\b)", line)
            if m and (day := printed_day(m[2], 0)):
                add("day", day, page, line, m[1])
                break
    if home and any(f == "party" and "stadtwerke" in norm(v) for f, v, *_ in found):
        add("tags", "Wohnen", *home, "Versorger und Stromlieferung")
    found.sort(key=lambda t: 0 if norm(t[4]) == "rechnungsdatum" else 1)
    return found


def invoice_known(db, doc, meta):
    """The values just read are not stored yet. twins.namesakes() applies the same rule."""
    return bool(
        meta.get("party")
        and meta.get("reference")
        and db.execute(
            """SELECT 1 FROM documents WHERE party=? AND refkey=? AND id!=?
            AND (?='' OR kind='' OR kind=?) AND (?='' OR day='' OR day=?)
            AND id NOT IN (SELECT doc FROM trash)""",
            (
                meta["party"],
                refkey(meta["reference"]),
                doc,
                *[meta.get("kind") or ""] * 2,
                *[meta.get("day") or ""] * 2,
            ),
        ).fetchone()
    )


CONFLICT = "Widersprüchliche Angaben. Bitte Fundstellen vergleichen."


def conflicting(db, doc, version):
    return bool(
        db.execute(
            """SELECT 1 FROM suggestions WHERE doc=? AND version=? AND decision!='rejected'
            AND field NOT IN ('tags','title') GROUP BY field HAVING count(DISTINCT value)>1""",
            (doc, version),
        ).fetchone()
    )


def version_warning(db, doc, version):
    """What finish() reported for this version, as far as it still applies."""
    pages = db.execute(
        "SELECT number,text,source,warning FROM pages WHERE doc=? AND version=? ORDER BY number",
        (doc, version),
    ).fetchall()
    notes = [stains.summary(pages)]
    notes.append(several_warning(db, doc, pages))
    if conflicting(db, doc, version):
        notes.append(CONFLICT)
    if twins.partners(db, doc):
        notes.append(twins.NOTICE)
    elif twins.namesakes(db, doc):
        notes.append(twins.KNOWN)
    return " · ".join(filter(None, notes))


def finish(db, doc, version, pages, warning, found):
    d = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
    before = history.state(db, doc)
    db.executemany(
        "INSERT INTO pages VALUES (?,?,?,?,?,?)",
        [(doc, version, p["number"], p["text"], p["source"], p["warning"]) for p in pages],
    )
    changes = suggestions(db, pages)
    # Before the confirmation, the gallery already allows changing the title and the tags.
    manual = db.execute(
        "SELECT tag FROM document_tags WHERE doc=? AND origin='Manuell' ORDER BY tag", (doc,)
    )
    proposed = db.execute(
        "SELECT tag FROM document_tags WHERE doc=? AND origin LIKE 'KI-%' ORDER BY tag", (doc,)
    )
    meta = {"title": d["title"], "tags": [r[0] for r in [*manual, *proposed]]}
    own_title = d["title"] not in (
        Path(d["name"]).stem.strip(),
        d["party"] + " · " + d["kind"],
        "Wiedergefundenes Original",
    )
    own_kind = kinds.chosen(db, doc)
    if own_kind:
        meta["kind"] = d["kind"]
    conflicts = set()
    auto = False
    for key, value, page, line, rule in changes:
        previous = db.execute(
            """SELECT decision,value FROM suggestions WHERE doc=? AND field=?
            AND decision!='open' ORDER BY version DESC""",
            (doc, key),
        )
        # Older entries can still contain ligatures.
        decision = next((r[0] for r in previous if norm(r[1]) == norm(value)), "open")
        if key == "kind" and own_kind:
            decision = "accepted" if norm(value) == norm(d["kind"]) else "rejected"
        db.execute(
            "INSERT INTO suggestions VALUES (?,?,?,?,?,?,?,?)",
            (doc, version, key, value, page, line, rule, decision),
        )
        if decision == "rejected":
            continue
        if key == "tags":
            meta[key].append(value)
        elif key in meta and key != "title" and meta[key] != value:
            conflicts.add(key)
        else:
            meta[key] = value
        if rule.startswith("Regel "):
            auto |= bool(
                db.execute(
                    "SELECT auto FROM rules WHERE id=?", (rule.split()[1].split(".")[0],)
                ).fetchone()[0]
            )
    if not d["confirmed"]:
        # A value from elsewhere, such as the AI, stays when the text says nothing about it.
        for key in BASIC:
            if d[key] and not meta.get(key) and key not in conflicts:
                known = db.execute(
                    "SELECT 1 FROM suggestions WHERE doc=? AND field=? AND value=?",
                    (doc, key, d[key]),
                ).fetchone()
                if not known:
                    meta[key] = d[key]
    if conflicts:
        warning = (warning + " · " if warning else "") + CONFLICT
    twins.remember(db, doc, version, found)
    if twins.partners(db, doc):
        warning = (warning + " · " if warning else "") + twins.NOTICE
    elif invoice_known(db, doc, meta):
        warning = (warning + " · " if warning else "") + twins.KNOWN
    if warning and d["confirmed"] and not d["version"]:
        db.execute("UPDATE documents SET state='inbox' WHERE id=?", (doc,))
    if not d["confirmed"]:
        auto = auto and not warning and meta.get("kind") and meta.get("party") and meta.get("day")
        if meta.get("kind") and meta.get("party") and not own_title:
            meta["title"] = meta["party"] + " · " + meta["kind"]
        elif d["kind"] and meta.get("kind") and not same_kind(d["kind"], meta["kind"]):
            # The AI has put its wrong type into the title as well.
            meta["title"] = retitled(d["title"], d["kind"], meta["kind"])
        update_meta(db, doc, meta, "Regel", bool(auto))
        if auto:
            db.execute("UPDATE documents SET state='filed' WHERE id=?", (doc,))
            db.execute(
                "UPDATE suggestions SET decision='accepted' WHERE doc=? AND version=?",
                (doc, version),
            )
    if version == 1 and d["legacy_id"] is None:
        reader = db.execute("select value from settings where key='workflow_reader'").fetchone()
        if reader and not db.execute("select 1 from trash where doc=?", (doc,)).fetchone():
            db.execute(
                "insert or ignore into permissions(login,doc,editable) values(?,?,0)",
                (reader[0], doc),
            )
            event(db, doc, "Workflow · Leserecht vergeben")
    activate(db, doc, version)
    db.execute("UPDATE documents SET warning=? WHERE id=?", (warning, doc))
    db.execute("UPDATE jobs SET state='done',error='',claimed=NULL,attempts=0 WHERE doc=?", (doc,))
    history.note(db, doc, event(db, doc, "Verarbeitet", str(version)), before)


def process_one(archive):
    with archive.connect(True) as db:
        stale = time.time() - 420
        for (stuck,) in db.execute(
            "SELECT doc FROM jobs WHERE state='working' AND claimed<? AND attempts>=?",
            (stale, MAX_ATTEMPTS),
        ).fetchall():
            db.execute(
                "UPDATE jobs SET state='error',error=?,claimed=NULL,attempts=0 WHERE doc=?",
                (
                    f"Verarbeitung {MAX_ATTEMPTS}-mal abgebrochen. Das Original ist gespeichert.",
                    stuck,
                ),
            )
            event(db, stuck, "Fehler", "Wiederholter Abbruch")
        db.execute("UPDATE jobs SET state='queued' WHERE state='working' AND claimed<?", (stale,))
        row = db.execute("""SELECT d.*,j.doc FROM jobs j JOIN documents d ON j.doc=d.id
            WHERE j.state='queued' ORDER BY d.id LIMIT 1""").fetchone()
        if not row:
            archive.progress.rest("read")
            return False
        doc = row["doc"]
        scanner = (
            row["legacy_id"] is None
            and row["ext"] == ".pdf"
            and db.execute(
                """SELECT 1 FROM imports WHERE doc=? AND status='Gespeichert'
            AND (source IN ('Scanner-TrueNAS','Scanner-Test') OR source LIKE '/%.pdf')""",
                (doc,),
            ).fetchone()
            is not None
            and BlankPages.load(db).scanner
        )
        src = archive.original(db, doc)
        expected = row["sha"]
        if row["legacy_id"] is not None:
            derived = db.execute(
                "SELECT path,sha FROM files WHERE doc=? AND role='archive'", (doc,)
            ).fetchone()
            if derived and (
                not row["version"] or row["ext"] not in (".pdf", ".png", ".jpg", ".jpeg")
            ):
                src = archive.home / derived[0]
                expected = derived[1]
        version = db.execute(
            "SELECT coalesce(max(version),0)+1 FROM pages WHERE doc=?", (doc,)
        ).fetchone()[0]
        previous = edits.pages(db, doc, row["version"])
        plan = edits.plan(db, doc)
        db.execute(
            "UPDATE jobs SET state='working',claimed=?,attempts=attempts+1 WHERE doc=?",
            (time.time(), doc),
        )
    try:
        with (
            archive.progress.document("read", doc, "prepare"),
            tempfile.TemporaryDirectory(dir=archive.home / "tmp") as workdir,
        ):
            work = Path(workdir)
            inputfile = work / ("input" + src.suffix)
            shutil.copyfile(src, inputfile)
            if checksum(inputfile) != expected:
                raise ValueError("Prüfsumme des Originals stimmt nicht.")
            review_note = ""
            ai_review = scanner and os.getenv("ARCHIV_BLANK_AI") == "1"
            hidden = set(plan["hidden"])
            if ai_review and (plan["turns"] or hidden):
                # The AI has already judged the pages. Its answer stays, the owner's comes on top.
                ai_review = False
                plan["hidden"] = sorted(hidden | edits.missing(previous) - plan["known"])
            edits.write(work, plan)

            def heartbeat():
                with archive.connect(True) as conn:
                    conn.execute(
                        "UPDATE jobs SET claimed=? WHERE doc=? AND state='working'",
                        (time.time(), doc),
                    )

            archive.progress.step("prepare", work)
            sandbox(work, inputfile, scanner=scanner, review=ai_review, heartbeat=heartbeat)
            if ai_review:
                from .blank_ai import review

                archive.progress.step("blank")
                work, review_note = review(work, inputfile, heartbeat)
            removed = []
            note = work / "removed.json"
            if (scanner or hidden) and note.exists() and (not ai_review or work.name == "filtered"):
                removed = json.loads(read_file(note, 1500))
                if not isinstance(removed, list) or not all(
                    type(n) == int and 1 <= n <= 200 for n in removed
                ):
                    raise ValueError("Ungültige Leerseitenliste.")
            pages = json.loads(read_file(work / "pages.json", 64 * 1024**2))
            if not 1 <= len(pages) <= 200 or [p["number"] for p in pages] != list(
                range(1, len(pages) + 1)
            ):
                raise ValueError("Unvollständige Seitenfolge.")
            shown = {f"preview-{p['number']}": work / f"{p['number']}.jpg" for p in pages}
            if any(path.is_symlink() or not path.is_file() for path in shown.values()):
                raise ValueError("Ungültige Ausgabedatei.")
            archive.progress.step("stains")
            stains.settle(pages, shown, heartbeat)
            warning = stains.summary(pages)
            # These pages have no text to lose, so any new attempt may replace them.
            late = {
                original_page(p)
                for p in previous
                if p["warning"] == LATE
                or (p["warning"] == stains.NO_TEXT and len(pages) == len(previous))
                # After a correction of the owner, the page may read as badly as before.
                or (p["warning"] and (hidden or plan["turns"]))
                or (
                    plan["turns"].get(str(original_page(p)))
                    not in (None, edits.applied(p["source"]))
                )
            }
            # A page that probably lies sideways is a hint and no reason to refuse a new version.
            if row["version"] and any(
                p["warning"] not in ("", "Seite vermutlich gedreht")
                and original_page(p) not in late
                for p in pages
            ):
                raise ValueError("Bisherige Fassung bleibt aktiv. " + warning)
            with archive.connect() as db:
                stack = several_warning(db, doc, pages)
            warning = " · ".join(filter(None, [warning, stack]))
            folder = archive.home / "ableitungen" / str(doc) / str(version)
            folder.mkdir(parents=True, exist_ok=True)
            files = []
            names = [(str(p["number"]) + ".jpg", "preview-" + str(p["number"])) for p in pages]
            if (work / "ocr.pdf").exists():
                names.append(("ocr.pdf", "ocr"))
            for name, role in names:
                path = work / name
                if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                    raise ValueError("Ungültige Ausgabedatei.")
                target = folder / name
                sync_dir(path)
                os.replace(path, target)
                files.append(
                    (
                        doc,
                        role,
                        version,
                        str(target.relative_to(archive.home)),
                        checksum(target),
                        target.stat().st_size,
                    )
                )
            sync_dir(folder)
            sync_dir(folder.parent)
            pictures = {role: str(folder / name) for name, role in names if role != "ocr"}
            archive.progress.step("compare")
            found = twins.search(archive, doc, version, pages, pictures, heartbeat)
            archive.progress.step("save")
            with archive.connect(True) as db:
                db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?)", files)
                if row["ext"] == ".eml" and version == 1 and not row["legacy_id"]:
                    info = json.loads(read_file(work / "mail.json", 1024**2))
                    current = db.execute(
                        "select revision,confirmed from documents where id=?", (doc,)
                    ).fetchone()
                    if current[0] == 1 and not current[1]:
                        update_meta(db, doc, info["meta"], "E-Mail", True)
                finish(db, doc, version, pages, warning, found)
                # The owner may have turned another page in the meantime.
                edits.show(db, doc, version)
                if review_note:
                    event(db, doc, "KI-Leerseitenprüfung", review_note)
                if removed:
                    event(
                        db,
                        doc,
                        "Leerseiten in OCR-Kopie entfernt",
                        f"Fassung {version} · Originalseiten " + ", ".join(map(str, removed)),
                    )
    except Exception as exc:
        msg = (
            str(exc)
            if type(exc) in (RuntimeError, ValueError)
            else "Verarbeitung fehlgeschlagen: " + type(exc).__name__
        )
        with archive.connect(True) as db:
            db.execute(
                "UPDATE jobs SET state='error',error=?,attempts=0 WHERE doc=?", (msg[:700], doc)
            )
            event(db, doc, "Fehler", type(exc).__name__)
        if os.getenv("ARCHIV_DEBUG"):
            logging.getLogger(__name__).exception("OCR %s", doc)
    return True


def resume_late(archive):
    """Up to 0.23 a time limit left the document without a preview. No new job ends like that."""
    with archive.connect(True) as db:
        db.execute(
            """UPDATE jobs SET state='queued',error='',attempts=0
            WHERE state='error' AND error LIKE ?
            AND doc IN (SELECT id FROM documents WHERE version=0)
            AND doc NOT IN (SELECT doc FROM trash)""",
            ("Zeitlimit der Texterkennung%",),
        )


def work_once(archive, refile):
    """What is clear is filed while other documents still wait for their text."""
    read = process_one(archive)
    compared = stains.check_next(archive) or twins.check_next(archive)
    return refile.check_next(archive) or compared or read


def worker(archive, stop):
    # Imported here, because the module uses the rules of this one.
    from . import checks, fullscan, refile, vault

    cleanup = 0
    try:
        resume_late(archive)
    except Exception:
        logging.getLogger(__name__).exception("Vorschau nachholen")
    while not stop.is_set():
        try:
            if time.monotonic() >= cleanup:
                cleanup = time.monotonic() + 3600
                archive.clean_tmp()
                vault.sweep(archive)
            if updating():
                # The queue stays as it is and goes on after the update, whatever its outcome.
                stop.wait(1)
            elif not (
                work_once(archive, refile)
                or checks.check_next(archive)
                or history.check_next(archive)
                or fullscan.read_step(archive)
                or fullscan.service_step(archive)
            ):
                stop.wait(0.8)
        except Exception:
            logging.getLogger(__name__).exception("Auftragsverarbeitung")
            stop.wait(5)


# These codes also drive the review guidance in the inbox.
AI_REVIEW = {
    "original": "Das Original ließ sich nicht verifizieren. Prüfe die Integrität, bevor du das Dokument ablegst.",
    "legacy": "Der Eintrag wurde zusätzlich mit dem Altbestand abgeglichen. Prüfe, ob die bisherige Zuordnung und der KI-Vorschlag zusammenpassen.",
    "excerpt": "Die KI hat nur einen Ausschnitt des Dokuments ausgewertet. Prüfe auch die übrigen Seiten.",
    "changed": "Seit der KI-Analyse hat sich die Fassung oder die Zuordnung geändert. Vergleiche die aktuellen Angaben mit dem Original.",
    "text": "Für einen zuverlässigen Abgleich fehlt ausreichend lesbarer Text. Prüfe die Seiten und die vorgeschlagenen Angaben.",
    "uncertain": "Die KI beschreibt den Inhalt nicht eindeutig. Prüfe Titel, Typ und Zusammenfassung.",
    "kind": "Der vorgeschlagene Typ lässt sich am Dokumentanfang nicht eindeutig belegen. Prüfe den Typ am Original.",
    "conflict": "Der KI-Vorschlag passt nicht zur bisherigen Einordnung oder zur Texterkennung. Vergleiche den Dokumenttyp mit dem Original.",
    "content": "Titel, Zusammenfassung oder Tags lassen sich nicht ausreichend aus dem erkannten Text belegen. Vergleiche die Vorschläge mit dem Original.",
    "duplicate": "Ein ähnliches Dokument ist bereits vorhanden. Vergleiche beide Belege vor der Ablage.",
    "warning": "Die Verarbeitung hat einen Warnhinweis geliefert. Prüfe ihn vor der Ablage.",
}


# Legal forms and currencies are no names.
NO_NAME = {"AG", "KG", "SE", "UG", "EV", "EG", "NR", "EUR", "USD", "CHF", "PDF"}


def title_supported(title, text, words):
    """Two parts of the title have to be in the text, and one of them has to be a name.

    Words are compared before. Short names like DZR and reference numbers count here as well.
    """
    short = set(re.findall(r"\b[A-ZÄÖÜ]{2,3}\b", nfkc(title))) - NO_NAME
    if any(not re.search(rf"\b{name}\b", nfkc(text)) for name in short):
        return False
    numbers = set()
    for number in re.findall(r"(?<![\w./-])[\w./-]*\d[\w./-]*", norm(title)):
        number = number.strip("./-")
        if sum(c.isdigit() for c in number) < 5 or re.fullmatch(
            r"\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d\d-\d\d", number
        ):
            continue
        if re.search(r"(?<![\w/-])" + re.escape(number) + r"(?![\w/-])", norm(text)):
            numbers.add(number)
    names = (words - {"gmbh"}) | short
    return bool(names) and len(names | words | numbers) >= 2


def is_letter(source):
    """The word itself is not on a letter. The salutation is, and no other type at the top."""
    return bool(
        re.search(r"\b(?:sehr geehrte[rs]?|guten tag|liebe[rs]?|hallo)\b", source)
        and re.search(r"\b(?:grüssen?|gruss|hochachtungsvoll)\b", source)
        and not re.search(
            r"\b\w*(?:rechnung|mahnung|zahlungserinnerung|vertrag|bescheid|kontoauszug|kündigung"
            r"|angebot|gutschrift|police|quittung|lieferschein|bescheinigung)\b",
            source[:600],
        )
    )


NAMED_KINDS = [
    "vertrag",
    "rechnung",
    "bescheid",
    "mahnung",
    "kündigung",
    "angebot",
    "kontoauszug",
    "quittung",
    "police",
    "gutschrift",
]


# Words before a type that belongs to another document, as in "zu Ihrem laufenden Mietvertrag".
ABOUT = re.compile(
    r"\b(?:(?:ihr|unser|mein|kein|dies)(?:e[mnrs]?)?|dem|den|des|zum|zur|vom|laut|gemäss|aus)"
    r"\s(?:\w+\s)?$"
)
OTHERS = [*TITLES.values(), r"rechnung|mahnung|zahlungserinnerung|lohnabrechnung|gehaltsabrechnung"]


def compound(k, top):
    """A Mietvertrag is a Vertrag, unless the page only speaks of one or names another type."""
    words = {norm(kind): pattern for kind, pattern in TITLES.items()}.get(k)
    if not words or any(
        re.search(rf"(?<!\w)(?:{other})(?!\w)", top) for other in OTHERS if other != words
    ):
        return False
    return any(
        not ABOUT.search(top[: m.start()])
        for m in re.finditer(
            rf"(?<![\w-])\w{{2,40}}(?:{words})(?:(?=\s(?:19|20)\d\d\b)|{REFERENCE})", top
        )
    )


def kind_supported(k, source, payslip, titled=""):
    """The type has to be at the top of the document, or its form has to be unmistakable."""
    top = source[:600]
    if re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", top):
        return True
    if titled and same_kind(k, titled) or compound(k, top):
        return True
    if k == "lohnabrechnung":
        return payslip
    if k != "rechnung" or re.search(
        r"mahnung|zahlungserinnerung|gutschrift|storno|abrechnung", source[:1500]
    ):
        return False
    return bool(
        # Stromrechnung, but not a letter about "Ihre Stromrechnung".
        re.search(r"(?<!ihre )(?<!ihrer )(?<!\w)\w{3,}rechnung(?!\w)", top)
        or re.search(r"\brechnungs?\s?-?\s?(?:nummer|nr)\b", source[:1500])
        and re.search(r"\b(?:rechnungsdatum|rechnungsbetrag|gesamtbetrag|endbetrag)\b", source)
    )


def ai_evidence(
    text, kind, title, summary, proposed_tags, payslip=False, titled="", any_kind=False
):
    """Require independent textual support. A model's own confidence is not evidence."""
    source = norm(text)
    if sum(c.isalpha() for c in source) < 80:
        return "text"
    proposal = norm(" ".join([kind, title, summary, *(proposed_tags or [])]))
    if re.search(
        r"\b(unklar\w*|unsicher\w*|unbekannt\w*|vermutlich|möglicherweise|wahrscheinlich|eventuell|unleserlich\w*|mutmaßlich\w*|nicht (?:eindeutig|erkennbar|lesbar|ersichtlich|bestimmbar))\b",
        proposal,
    ):
        return "uncertain"
    k = norm(kind)
    # The owner accepts a type that the text does not name, but not one that it contradicts.
    any_kind = any_kind and bool(k) and (not titled or same_kind(k, titled))
    letter = any_kind or k in ("brief", "schreiben") and is_letter(source)
    if not letter and k in {
        "",
        "dokument",
        "sonstiges",
        "schreiben",
        "brief",
        "e-mail",
        "email",
        "notiz",
        "text",
        "sonstige",
        "foto",
        "mitteilung",
    }:
        return "kind"
    if not letter and not kind_supported(k, source, payslip, titled):
        return "kind"
    # A summary that speaks of a contract nobody can find is wrong, whatever else fits.
    if any(
        re.search(rf"\b{word}\b", norm(f"{title} {summary}")) and word not in source
        for word in NAMED_KINDS
    ):
        return "content"
    if re.search(r"\b(?:kein[e]?|keinerlei|nicht als)\s+" + re.escape(k) + r"\b", source):
        return "conflict"
    stop = {
        "diese",
        "dieser",
        "dieses",
        "einer",
        "einen",
        "eine",
        "einem",
        "über",
        "durch",
        "oder",
        "werden",
        "wurde",
        "sowie",
        "sind",
        "wird",
        "enthalten",
        "enthält",
        "dokument",
        "seite",
        "ihre",
        "ihren",
        "hier",
        "sich",
        "betreff",
    }

    def words(value):
        return set(re.findall(r"[^\W\d_]{4,}", norm(value))) - stop

    evidence = words(source) - words(k)
    if (
        not title_supported(title, text, words(title) & evidence)
        or len(words(summary) & evidence) < 3
        or proposed_tags is not None
        and not any(words(tag) & words(source) for tag in proposed_tags)
        or len(words(title) - words(source)) > len(words(title) & evidence)
    ):
        return "content"
    # Never file a proposal with an invented long number or money amount.
    for number in re.findall(r"\d+[.,]\d{2}\b|\d{3,}", proposal):
        if not re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", source):
            return "content"
    return ""


def ai_filing_reason(db, d, result, previous_kind, proposed_tags):
    i = d["id"]
    if d["legacy_id"] is not None:
        return "legacy"
    if d["warning"]:
        return "warning"
    if result.get("auszug") is not False:
        return "excerpt"
    pages = db.execute(
        "SELECT text,warning,source FROM pages WHERE doc=? AND version=? ORDER BY number",
        (i, d["version"]),
    ).fetchall()
    if not pages or any(
        w or not (text.strip() or source.endswith(stains.NOTE)) for text, w, source in pages
    ):
        return "text"
    text = " ".join(" ".join(t.split()) for t, *_ in pages).strip()
    if result.get("zeichen") != len(text) or len(text) > 4400:
        return "changed"
    if twins.partners(db, i):
        return "duplicate"
    prior = [previous_kind, result["result"]["typ"]]
    prior.extend(
        r[0]
        for r in db.execute(
            "SELECT value FROM suggestions WHERE doc=? AND version=? AND field='kind' AND decision!='rejected'",
            (i, d["version"]),
        )
    )
    if any(v and not same_kind(v, d["kind"]) for v in prior):
        return "conflict"
    return ai_evidence(
        text,
        d["kind"],
        d["title"],
        result["result"]["zusammenfassung"],
        proposed_tags,
        is_payslip(pages[0]["text"]),
        title_kind(pages[0]["text"])[0],
    )


def record_ai_filing(db, d, reason, unchecked=False):
    """Called under the same write lock as the guarded classification."""
    i = d["id"]
    if reason:
        if reason not in AI_REVIEW:
            raise ValueError("Unbekannter Prüfgrund")
        event(db, i, "KI-Prüfung erforderlich", reason)
        return
    if (
        db.execute(
            f"""UPDATE documents SET state='filed',confirmed=1,revision=revision+1
        WHERE id=? AND revision=? AND legacy_id IS NULL AND state='inbox' AND warning='' AND note=''
        AND NOT EXISTS(SELECT 1 FROM trash WHERE doc=documents.id)
        AND NOT EXISTS(SELECT 1 FROM grants WHERE doc=documents.id)
        AND NOT EXISTS(SELECT 1 FROM events WHERE doc=documents.id AND {DECISION})
        AND EXISTS(SELECT 1 FROM jobs WHERE doc=documents.id AND state='done' AND error='')""",
            (i, d["revision"]),
        ).rowcount
        != 1
    ):
        raise ValueError("Ablagezustand geändert")
    detail = "Volltext und Einordnung abgeglichen"
    if unchecked:
        detail += " · " + UNCHECKED
        db.execute(
            "INSERT OR IGNORE INTO document_tags VALUES (?,?,'Papermind',1)",
            (i, label(db, "tag", UNCHECKED)),
        )
    event(db, i, "KI-Ablage automatisch", detail)
