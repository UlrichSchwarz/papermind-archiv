"""Propose which loosely scanned sheets belong together, and rearrange them on request.

Everything runs locally and without a model. Each clue stays visible as a reason, and nothing
is rearranged before the owner has confirmed the proposal.
"""

import hashlib
import json
import math
import re
import shutil
import tempfile
import threading
from collections import Counter
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from functools import cache, lru_cache
from itertools import combinations, combinations_with_replacement, pairwise
from pathlib import Path
from unicodedata import combining, normalize

from PIL import Image, ImageChops
from pydantic import Field

from . import twins
from .contracts import BlankPages, Contract, FileSize
from .core import apply_tag_delta, checksum, event, index_metadata, nfkc, refkey
from .isolation import result_file, sandbox

MAX_SHEETS = 200
# Two documents that the owner keeps apart. With a=b this document stays exactly as it is.
TABLE = "CREATE TABLE IF NOT EXISTS sheet_marks (a INTEGER, b INTEGER, PRIMARY KEY(a,b))"
SOURCE = "Blattsortierung"
SCANNER = """EXISTS(SELECT 1 FROM imports i WHERE i.doc=d.id
    AND (i.source IN ('Scanner-TrueNAS','Scanner-Test') OR i.source LIKE '/%.pdf'))"""
SCANNED = f"""(EXISTS(SELECT 1 FROM pages p WHERE p.doc=d.id AND p.version=d.version
    AND p.source LIKE '%OCR%') OR {SCANNER})"""

MONTHS = "januar februar märz april mai juni juli august september oktober november dezember"
MONTHS = {name: i for i, name in enumerate(MONTHS.split(), 1)}
DATE = re.compile(
    r"\b(\d{1,2})\.\s?(?:(\d{1,2})\.\s?|(" + "|".join(MONTHS) + r")\s)(\d{4})\b"
    r"|\b(\d{4})-(\d{2})-(\d{2})\b"
)
COUNTED = re.compile(r"\b(?:seite|blatt|page|s\.)\s?:?\s?(\d{1,3})\s?(?:von|of|/)\s?(\d{1,3})\b")
NUMBERED = re.compile(r"(?:seite|blatt|page)\s?:?\s?(\d{1,3})|[-–—]\s?(\d{1,3})\s?[-–—]")
BARE = re.compile(r"(\d{1,2})\s?/\s?(\d{1,2})")
NUMBER = r"\s?(?:nummer|nr\.?|no\.?)\s?[:#]?\s?"
# Two sheets with different numbers of one kind hardly belong together. The last value says
# whether a shared number names this one document or only the same customer or contract.
KINDS = {
    "Rechnungsnummer": (r"(?:rechnungs?|beleg)[-\s]?" + NUMBER, True),
    "Kundennummer": (r"kunden[-\s]?" + NUMBER, False),
    "Vertragsnummer": (r"(?:vertrags?|vertragskonto)[-\s]?" + NUMBER, False),
    "Versicherungsnummer": (r"(?:versicherungs(?:schein)?|policen?)[-\s]?" + NUMBER, False),
    "Aktenzeichen": (r"(?:aktenzeichen|geschäftszeichen|kassenzeichen|az\.?)\s?:?\s?", False),
    "Auftragsnummer": (r"(?:auftrags?|bestell)[-\s]?" + NUMBER, True),
    "Steuernummer": (r"steuer[-\s]?" + NUMBER, False),
}
KINDS = {
    k: (re.compile(r"\b" + p + r"([\w./-]*\d[\w./-]*(?: \d[\w./-]*)*)"), own)
    for k, (p, own) in KINDS.items()
}
DOMAIN = re.compile(r"(?:@|\bwww\.)([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,8})\b")
FREEMAIL = ("gmail.", "gmx.", "web.de", "t-online.", "outlook.", "hotmail.", "yahoo.", "icloud.")
IBAN = re.compile(r"\b[a-z]{2}\d{2}(?: ?[\da-z]{4}){3,7}(?: ?[\da-z]{1,3})?\b")
COMPANY = re.compile(r".{2,65}\b(?:gmbh|ag|kg|e\. ?v\.|eg|gbr|se|versicherung|krankenkasse)")
OFFICE = re.compile(
    r"(?:stadtwerke|finanzamt|sparkasse|amtsgericht|stadt|gemeinde|landkreis)\s.{3,50}"
)
SECTION = re.compile(r"(?:§|artikel|abschnitt)\s?(\d{1,3})\b")
GREETING = re.compile(r"(?:sehr geehrte|guten tag|liebe[rs]? |hallo )")
STOP = """
    aber alle allen aller alles also andere auch auf aus bei beim bitte dann dass dem den
    denn der des die dies diese diesem diesen dieser dieses doch durch eine einem einen
    einer eines ende erhalten euro fragen freundlichen für geehrte geehrter gerne grüße
    grüßen haben hier ihnen ihr ihre ihrem ihren ihrer immer ist jahr kann können mehr mit
    nach nicht noch nummer nur oder ohne sehr seite sein seit sich sie sind sowie telefon
    über und uns unser unsere unseren unserer unter vom von vor war werden wenn wie wir wird
    wurde wurden zum zur zwischen datum damen herren herr frau januar februar märz april
    juni juli august september oktober november dezember straße deutschland email mail
    internet bank iban
"""
STOP = set(STOP.split())


SUBJECT = re.compile(
    r"(?:ihre? |(?:ein|zusammen)ladung |antrag |antwort |betreff\b|betr\.)|\w*(?:rechnung|vertrag"
    r"|bescheid|auszug|angebot|mahnung|zahlungserinnerung|kündigung|gutschrift|lieferschein"
    r"|police|versicherungsschein|bescheinigung|bestätigung|einladung|quittung|zeugnis"
    r"|erklärung|vollmacht|gutachten|befund|protokoll|mitteilung|rezept|überweisung)\b"
)
STREET = re.compile(r".*(?:str(?:aße|asse|\.)|weg|platz|allee|gasse|ring|damm|ufer)\s\d+\s?[a-z]?")
# Address, web, numbers, dates and money say nothing about what a sheet is.
NOISE = re.compile(
    r".*\b\d{5}\s[^\W\d]|.*(?:@|www\.|https?:)|[\w-]*(?:nummer|zeichen|nr\.?)\b"
    r"|(?:tel|fax|iban|bic|postfach|herrn?$|frau$|seite|blatt)\b|[\w-]*datum\b"
    r"|(?:[^\W\d][\w .-]{1,30}, )?(?:den )?\d{1,2}\.\s?(?:\d|[^\W\d]+ \d{4})|[\W\d]*$"
)


def short(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:-–") + " …"


def headline(text):
    """A few words from the text itself, so that the owner recognizes the sheet by name."""
    lines = [" ".join(line.split())[:300] for line in nfkc(text)[:20_000].splitlines()]
    lines = [line for line in lines if line][:40]
    low = [line.lower() for line in lines]
    useful = [
        not NOISE.match(line) and not STREET.fullmatch(line) and not GREETING.match(line)
        for line in low
    ]
    if True not in useful:
        return ""
    first = useful.index(True)
    subject = None
    greeting = next((i for i, line in enumerate(low) if GREETING.match(line)), 0)
    if greeting and useful[greeting - 1]:
        # The subject stands directly above the greeting and can have several lines.
        subject = greeting - 1
        while subject and useful[subject - 1] and greeting - subject < 3:
            subject -= 1
    if subject is None or not SUBJECT.match(low[subject]):
        named = (i for i, line in enumerate(low[:20]) if useful[i] and SUBJECT.match(line))
        found = next((i for i in named if len(low[i]) <= 80 and low[i][-1] not in ".,"), None)
        subject = found if subject is None or found is None else min(subject, found)
    sender = next(
        (i for i, s in enumerate(low[:8]) if COMPANY.fullmatch(s) or OFFICE.fullmatch(s)), None
    )
    if sender is None and subject and first == 0 and not STREET.fullmatch(low[1]):
        # A letterhead without legal form. Name and street alone may be the recipient.
        sender = 0
    if subject is None or subject == sender:
        # A name directly above a street or a town belongs to an address.
        address = [bool(STREET.fullmatch(s) or re.search(r"\b\d{5}\s[^\W\d]", s)) for s in low]
        others = (i for i, ok in enumerate(useful) if ok and i != sender)
        subject = next((i for i in others if not any(address[i + 1 : i + 2])), None)
    parts = [] if sender is None else [short(lines[sender], 40)]
    if parts and not SUBJECT.match(low[subject or 0]) and any("rechnungsnummer" in s for s in low):
        parts.append("Rechnung")
    elif subject is not None:
        parts.append(short(re.sub(r"(?i)^betr(?:eff|\.)\s?:?\s?", "", lines[subject]), 50))
    return " – ".join(filter(None, parts))


def facts(text):
    """What one sheet says about itself. The text comes from strangers, so it is capped first."""
    lines = [" ".join(line.split())[:300] for line in nfkc(text)[:60_000].splitlines()]
    lines = [line for line in lines if line][:600]
    low = [line.lower() for line in lines]
    number = total = None
    for line in low:
        if (m := COUNTED.search(line)) and 1 <= int(m[1]) <= int(m[2]):
            number, total = int(m[1]), int(m[2])
            break
    edge = low[:4] + low[-4:]
    for line in edge if not number else []:
        if m := NUMBERED.fullmatch(line):
            number = int(m[1] or m[2]) or None
        elif (m := BARE.fullmatch(line)) and 1 <= int(m[1]) <= int(m[2]) <= 50:
            number, total = int(m[1]), int(m[2])
    days = []
    for line in low:
        for m in DATE.finditer(line):
            try:
                day = (
                    date(int(m[5]), int(m[6]), int(m[7]))
                    if m[5]
                    else date(int(m[4]), int(m[2] or MONTHS[m[3]]), int(m[1]))
                )
            except ValueError:
                continue
            days.append((day.isoformat(), bool(re.search(r"\bdatum\b|\w+datum\b|, den ", line))))
    ids = {}
    for kind, (pattern, _) in KINDS.items():
        found = {refkey(m[1]) for line in low for m in pattern.finditer(line)}
        ids[kind] = {v for v in found if sum(c.isdigit() for c in v) >= 3}
    parts = [int(m[1]) for line in low if (m := SECTION.match(line))]
    body = "\n".join(low)
    sender = {m[1].removeprefix("www.") for m in DOMAIN.finditer(body)}
    sender = {".".join(d.split(".")[-2:]) for d in sender if not d.startswith(FREEMAIL)}
    names = {refkey(line) for line in low[:8] if COMPANY.fullmatch(line) or OFFICE.fullmatch(line)}
    words = Counter(w for w in re.findall(r"[^\W\d_]{4,}", body) if w not in STOP)
    digits = {refkey(v) for v in re.findall(r"\b[\w./-]*\d[\w./-]{3,}\b", body)}
    start = number == 1 or (
        number is None and any(GREETING.match(line) for line in low) and len(low) > 4
    )
    last = next((line for line in reversed(lines) if len(line) > 25), "")
    first = next((line for line in lines if len(line) > 25), "")
    return {
        "number": number,
        "total": total,
        "days": {d for d, _ in days},
        # Only a date of the letter itself separates two sheets. Any other may be quoted.
        "day": next((d for d, own in days if own), None),
        "ids": ids,
        "sections": (parts[0], parts[-1]) if parts else None,
        "domains": sender,
        "names": names,
        "ibans": {refkey(v) for v in IBAN.findall(body)},
        "words": words,
        "digits": {v for v in digits if sum(c.isdigit() for c in v) >= 4},
        "greeting": any(GREETING.match(line) for line in low),
        "start": start,
        "open": bool(last) and last[-1] not in ".!?:",
        "continues": first[:1].islower(),
        "empty": sum(map(len, lines)) < 25,
    }


@lru_cache(maxsize=2000)
def typeface(path):
    """Size, spacing and stroke width of the text lines, measured on our own preview image.

    A scan does not name its font. These measurements separate fonts well enough for a clue.
    """
    with Image.open(path, formats=["JPEG"]) as image:
        gray = image.convert("L")
    w, h = gray.size
    gray = gray.crop((int(w * 0.05), int(h * 0.03), int(w * 0.95), int(h * 0.97)))
    w, h = gray.size
    ink = gray.point([max(0, 255 - v - 40) for v in range(256)])

    def rows(img):
        return img.convert("F").resize((1, h), Image.Resampling.BOX).tobytes()

    def values(img):
        return memoryview(rows(img)).cast("f")

    dark = values(ink)
    across = values(ImageChops.difference(ink, ImageChops.offset(ink, 1, 0)))
    down = values(ImageChops.difference(ink, ImageChops.offset(ink, 0, 1)))
    lines = []
    top = None
    for y in range(h):
        if dark[y] > 1.2:
            top = y if top is None else top
        elif top is not None:
            # Rules, logos and pictures are either too thin or too tall for a line of text.
            if h * 0.004 <= y - top <= h * 0.022 and sum(across[top:y]) > 0:
                amount = sum(dark[top:y])
                lines.append(
                    (
                        top,
                        (y - top) / h,
                        2 * amount / sum(across[top:y]) / h,
                        2 * amount / max(1e-6, sum(down[top : y + 1])) / h,
                    )
                )
            top = None
    if len(lines) < 5:
        return None

    def middle(numbers):
        return sorted(numbers)[len(numbers) // 2]

    pitch = [(b[0] - a[0]) / h for a, b in pairwise(lines)]
    # Empty lines between paragraphs widen the spacing, so the narrower half counts.
    pitch = sorted(pitch)[len(pitch) // 4]
    return (*(middle([line[i] for line in lines]) for i in (1, 2, 3)), pitch)


@lru_cache(maxsize=2000)
def looks_blank(path):
    """The check of the scanner inbox, on our own preview image. Tinted paper may be blank too.

    Marks keep their contrast, because the background is only shifted to white.
    """
    # Loaded on demand, because the module brings the PDF library along. No PDF is opened here.
    from .extract import looks_empty

    with Image.open(path, formats=["JPEG"]) as image:
        gray = image.convert("L")
    hist = gray.histogram()
    paper = hist.index(max(hist))
    if paper < 200:
        return False
    return looks_empty(gray.point([min(255, v + 255 - paper) for v in range(256)]))


def distance(a, b):
    """0 for the same typeface. Fonts differ most in upright against level strokes.

    The absolute width also depends on contrast and paper, so it counts less.
    """
    size, thick, flat, pitch = (math.log(x / y) for x, y in zip(a, b))
    return max(abs(size) * 0.6, abs(thick) * 0.6, abs(thick - flat) * 1.2, abs(pitch) * 0.5)


def mass(sheet, weight):
    """Each sheet meets every other one, so the sum is only built once."""
    if "mass" not in sheet:
        sheet["mass"] = sum(map(weight, sheet["words"]))
    return sheet["mass"]


def compare(a, b, weight):
    """Clues for and against two sheets being one document, with a reason for each."""
    clues = []

    def add(value, reason=""):
        clues.append((value, reason))

    if a["total"] and b["total"]:
        if a["total"] != b["total"] or a["number"] == b["number"]:
            add(-20)
        else:
            near = abs(a["number"] - b["number"]) == 1
            add(2.6 if near else 2.0, "fortlaufende Seitenzahlen")
    elif a["number"] and b["number"]:
        if a["number"] == b["number"]:
            add(-20)
        elif a["total"] or b["total"]:
            # One document counts its pages in one way.
            add(-0.8)
        elif abs(a["number"] - b["number"]) == 1:
            add(1.2, "fortlaufende Seitenzahlen")
        for x, y in ((a, b), (b, a)):
            if x["total"] and y["number"] > x["total"]:
                add(-20)
    if (a["greeting"] and b["greeting"]) or (a["start"] and b["start"]):
        add(-3.5)
    if (
        a["sections"]
        and b["sections"]
        and 1 in (b["sections"][0] - a["sections"][1], a["sections"][0] - b["sections"][1])
    ):
        add(1.5, "fortlaufende Abschnitte")
    shared = set()
    for kind, (_, own) in KINDS.items():
        left, right = a["ids"][kind], b["ids"][kind]
        if left & right:
            shared |= left & right
            add(
                4.0 if own else 1.8,
                "gleiche " + kind if kind != "Aktenzeichen" else "gleiches Aktenzeichen",
            )
        elif left and right:
            add(-4.0 if own else -2.5)
    if a["day"] and b["day"]:
        if a["day"] == b["day"]:
            add(1.3, "gleiches Datum")
        else:
            add(-2.0)
    elif common := a["days"] & b["days"]:
        add(min(1.3, 0.5 * sum(weight(d) for d in common)), "gleiches Datum")
    known = [k for k in ("names", "domains", "ibans") if a[k] and b[k]]
    if any(a[k] & b[k] for k in known):
        add(1.5, "gleicher Absender")
    elif known:
        add(-2.0)
    common = (a["digits"] & b["digits"]) - shared
    common = {v for v in common if not any(v in s or s in v for s in a["ibans"] | shared)}
    if common:
        add(min(2.0, sum(0.8 * weight(v) for v in common)), "gleiche Nummern im Text")
    # The same form, filled in twice. The next page of a letter does not repeat the last one.
    common = a["words"].keys() & b["words"].keys()
    if (
        not (a["number"] or b["number"])
        and len(common) >= 20
        and len(common) >= 0.7 * len(a["words"].keys() | b["words"].keys())
    ):
        add(-6)
    top = sum(weight(w) for w in common)
    size = min(mass(a, weight), mass(b, weight))
    if size > 0:
        likeness = top / (size + 4)
        add(min(2.5, 5 * likeness), "ähnlicher Inhalt" if likeness > 0.12 else "")
    if a["style"] and b["style"]:
        gap = distance(a["style"], b["style"])
        if gap < 0.12:
            add(1.0 if gap < 0.07 else 0.5, "gleiches Schriftbild")
        elif gap > 0.17:
            add(-min(2.5, gap * 8))
    if abs(math.log(a["shape"] / b["shape"])) > 0.05:
        add(-1.5)
    if a["doc"] == b["doc"] and abs(a["original"] - b["original"]) == 1:
        x, y = (a, b) if a["original"] < b["original"] else (b, a)
        add(0.5, "direkt nacheinander gescannt")
        if x["open"] and y["continues"]:
            add(1.2, "Text läuft weiter")
    elif (a["open"] and b["continues"]) or (b["open"] and a["continues"]):
        add(0.4)
    return clues


def rarity(sheets, db=None):
    """A word on nearly every sheet, like the own address, must not connect anything."""
    batch = Counter()
    for s in sheets:
        batch.update(s["words"].keys() | s["digits"] | s["days"])
    total = len(sheets)
    size = 0
    if db is not None:
        # The number of pages that carry a word is known from the search index.
        size = db.execute("SELECT count(*) FROM pages_fts").fetchone()[0]
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS temp.terms USING fts5vocab(main,pages_fts,row)"
        )

    @cache
    def weight(term):
        share = batch[term] / (total + 2)
        if size > 30 and term.isalpha():
            plain = "".join(c for c in normalize("NFKD", term) if not combining(c))
            row = db.execute("SELECT doc FROM temp.terms WHERE term=?", (plain,)).fetchone()
            share = max(share, (row[0] if row else 0) / size)
        return max(0.0, min(1.0, -math.log(max(share, 1e-6)) / 2.5 - 0.1))

    return weight


def cluster(sheets, weight, pairs=(), apart=()):
    """Join the best pairs first. One clear contradiction anywhere in a group blocks a join."""
    n = len(sheets)
    group = {i: [i] for i in range(n)}
    owner = list(range(n))
    against = {}
    ranked = []
    for i in range(n):
        for j in range(i + 1, n):
            clues = compare(sheets[i], sheets[j], weight)
            if (sheets[i]["doc"], sheets[j]["doc"]) in apart:
                clues.append((-99, ""))
            against[i, j] = sum(v for v, _ in clues if v < 0)
            ranked.append((sum(v for v, _ in clues) - 2.0, i, j, clues))
    links = {i: [] for i in range(n)}

    def join(i, j, score, clues):
        a, b = owner[i], owner[j]
        for k in group[b]:
            owner[k] = a
        group[a] += group.pop(b)
        links[a] += links.pop(b) + [(score, [r for v, r in clues if v >= 0.4 and r])]

    for i, j, reason in pairs:
        if owner[i] != owner[j]:
            join(i, j, 9.0, [(9, reason)])
    for score, i, j, clues in sorted(ranked, key=lambda r: (-r[0], r[1], r[2])):
        if score <= 0:
            break
        a, b = owner[i], owner[j]
        if a == b:
            continue
        worst = min(against[min(x, y), max(x, y)] for x in group[a] for y in group[b])
        # The clues of this pair already include its own contradictions.
        if score + min(0, worst - against[i, j]) > 0:
            join(i, j, score, clues)
    return [(group[k], links[k]) for k in sorted(group, key=lambda k: min(group[k]))], against


def arrange(members, sheets):
    """Numbered pages take their place, the others fill the gaps in scan order."""
    numbered = sorted(
        (i for i in members if sheets[i]["number"]), key=lambda i: sheets[i]["number"]
    )
    others = [i for i in sorted(members) if not sheets[i]["number"]]
    others.sort(key=lambda i: (not sheets[i]["start"], (sheets[i]["sections"] or (MAX_SHEETS,))[0]))
    result = []
    for i in numbered:
        while others and len(result) + 1 < sheets[i]["number"]:
            result.append(others.pop(0))
        result.append(i)
    return result + others


def verdict(members, links, sheets):
    if len(members) == 1:
        level = "single"
    else:
        weakest = min(score for score, _ in links)
        level = "sure" if weakest >= 2 else "likely" if weakest >= 0.7 else "unsure"
    reasons = Counter(r for _, found in links for r in dict.fromkeys(found))
    totals = {sheets[i]["total"] for i in members} - {None}
    missing = []
    if len(totals) == 1 and len(members) < (total := totals.pop()):
        present = {sheets[i]["number"] for i in members}
        missing = [k for k in range(1, total + 1) if k not in present]
    return level, [r for r, _ in reasons.most_common()], missing[:20]


def several(pages):
    """True if a scan clearly holds more than one document. Text only, no doubtful cases."""
    if not 2 <= len(pages) <= MAX_SHEETS:
        return False
    sheets = [
        facts(p["text"]) | {"doc": 0, "original": original_page(p), "style": None, "shape": 1.0}
        for p in pages
    ]
    groups, against = cluster(sheets, rarity(sheets))
    owner = {i: k for k, (members, _) in enumerate(groups) for i in members}
    return any(value <= -3.5 and owner[i] != owner[j] for (i, j), value in against.items())


SEVERAL = "Vermutlich mehrere Dokumente in einem Scan"


def several_warning(db, doc, pages):
    """Only for scans. A stack that the owner has arranged is not questioned again."""
    if (
        not any("OCR" in p["source"] for p in pages)
        and not db.execute("SELECT 1 FROM documents d WHERE id=? AND " + SCANNED, (doc,)).fetchone()
    ):
        return ""
    if db.execute(
        """SELECT 1 FROM imports WHERE doc=? AND source=?
        UNION SELECT 1 FROM sheet_marks WHERE a=? AND b=?""",
        (doc, SOURCE, doc, doc),
    ).fetchone():
        return ""
    return SEVERAL if several(pages) else ""


def original_page(page):
    """Blank pages are missing in the working copy, so its numbers can differ."""
    m = re.search(r"Originalseite (\d+) von \d+", page["source"])
    return int(m[1]) if m else page["number"]


def turned(db, doc, version, page, automatic):
    """How far the owner has turned this sheet, measured from the original. None if not at all.

    The working copy of a picture already contains what the recognition has applied.
    """
    known = db.execute(
        "SELECT turn FROM page_edits WHERE doc=? AND page=? AND turn IS NOT NULL",
        (doc, original_page(page)),
    ).fetchone()
    if known and automatic:
        return known[0]
    row = db.execute(
        "SELECT value FROM settings WHERE key=?",
        (f"rotation:{doc}:{version}:preview-{page['number']}",),
    ).fetchone()
    if not row:
        return 0 if known else None
    m = re.search(r"automatisch um (\d+)° gedreht", page["source"]) if automatic else None
    return (int(row[0]) + (int(m[1]) if m else 0)) % 360


def candidates(db, filed=False, first=0):
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    return db.execute(
        f"""SELECT d.id,d.title,d.name,d.ext,d.version,d.revision,d.state,d.sha,d.party,d.kind,
        {SCANNER} scanner,EXISTS(SELECT 1 FROM imports i WHERE i.doc=d.id
          AND i.source='{SOURCE}') OR EXISTS(SELECT 1 FROM sheet_marks m WHERE m.a=d.id
          AND m.b=d.id) arranged FROM documents d
        JOIN jobs j ON j.doc=d.id WHERE j.state='done' AND d.legacy_id IS NULL
        AND d.id NOT IN (SELECT doc FROM trash)
        AND (d.ext='.pdf' OR EXISTS(SELECT 1 FROM files f WHERE f.doc=d.id AND f.role='ocr'
          AND f.version=d.version))
        AND d.ext IN ('.pdf','.jpg','.jpeg','.png','.tif','.tiff','.heic','.heif')
        AND (d.state='inbox' OR (? AND d.state='filed' AND d.imported>=? AND NOT EXISTS(
          SELECT 1 FROM events e WHERE e.doc=d.id AND e.actor='Nutzer'
          AND e.action NOT IN ('Vorschau gedreht','Seite gedreht'))))
        AND {SCANNED} ORDER BY d.id=? DESC,d.id DESC""",
        (filed, since, first),
    ).fetchall()


def duplex_guess(pages):
    """A duplex scan of a mixed stack nearly always contains blank backs."""
    kept = {p["original"] for p in pages if not p["blank"]}
    m = re.search(r"Originalseite \d+ von (\d+)", pages[0]["source"])
    total = int(m[1]) if m else len(pages)
    blank = set(range(1, total + 1)) - kept
    return bool(kept and blank) and total % 2 == 0 and all(n % 2 == 0 for n in blank)


# The last proposal and what it was made from. Every dashboard asks for it when it opens.
last = {}


def read(db, filed, first):
    """The sheets to compare, with a short name for exactly this state of them."""
    found, total, skipped = [], 0, 0
    setting = BlankPages.load(db)
    for d in candidates(db, filed, first):
        rows = db.execute(
            """SELECT p.number,p.text,p.source,f.path FROM pages p LEFT JOIN files f
            ON f.doc=p.doc AND f.version=p.version AND f.role='preview-'||p.number
            WHERE p.doc=? AND p.version=? ORDER BY p.number""",
            (d["id"], d["version"]),
        ).fetchall()
        if total + len(rows) > MAX_SHEETS:
            skipped += len(rows)
            continue
        total += len(rows)
        found.append((d, rows))
    # How rare a word is depends on all pages.
    size = db.execute("SELECT count(*) FROM pages_fts").fetchone()[0]
    marks = [tuple(r) for r in db.execute("SELECT a,b FROM sheet_marks WHERE a<b ORDER BY a,b")]
    state = hashlib.sha256(repr((size, skipped, setting, marks)).encode())
    for d, rows in found:
        state.update(repr((tuple(d), [tuple(r) for r in rows])).encode())
    return found, skipped, setting, state.hexdigest()


def propose(store, *, filed=False, first=0, duplex=None):
    with store.connect() as db:
        found, skipped, setting, state = read(db, filed, first)
        state = (store.home, filed, first, duplex, state)
        known = last.get("plan")
        if not known or known[0] != state:
            known = state, compose(store, db, found, skipped, setting, duplex)
            last["plan"] = known
        return deepcopy(known[1])


def compose(store, db, found, skipped, setting, duplex):
    docs = {}
    sheets = []
    arranged = set()
    for d, rows in found:
        detect = setting.scanner if d["scanner"] else setting.upload
        # What the owner has arranged may contain a blank sheet on purpose.
        detect = detect and not d["arranged"]
        # Only a title that somebody has chosen says more than the text of the sheets.
        chosen = d["title"] not in (Path(d["name"]).stem, d["party"] + " · " + d["kind"])
        docs[d["id"]] = {k: d[k] for k in ("id", "title", "version", "revision", "state")} | {
            "pages": len(rows),
            "name": short(d["title"], 90) if chosen else "",
            "labels": [headline(r["text"]) for r in rows],
        }
        if d["arranged"]:
            arranged.add(d["id"])
        for r in rows:
            sheet = facts(r["text"])
            style, shape, blank = None, 1.414, False
            if r["path"]:
                with Image.open(store.home / r["path"], formats=["JPEG"]) as image:
                    shape = max(image.size) / min(image.size)
                style = typeface(store.home / r["path"])
                if detect and not r["text"].strip():
                    blank = looks_blank(store.home / r["path"])
            sheets.append(
                sheet
                | {
                    "doc": d["id"],
                    "page": r["number"],
                    "source": r["source"],
                    "original": original_page(r),
                    "style": style,
                    "shape": shape,
                    "blank": blank,
                }
            )
    sheets.sort(key=lambda s: (s["doc"], s["page"]))
    by_doc = {}
    for i, s in enumerate(sheets):
        by_doc.setdefault(s["doc"], []).append(i)
    # One duplex stack says nothing about the other scans in the inbox.
    both = {
        doc
        for doc, m in by_doc.items()
        if doc not in arranged
        and (duplex_guess([sheets[i] for i in m]) if duplex is None else duplex)
    }
    # Blank sheets belong to nothing. The owner sees them and can take them back.
    removed = [[s["doc"], s["page"]] for s in sheets if s["blank"]]
    sheets = [s for s in sheets if not s["blank"]]
    place = {(s["doc"], s["original"]): i for i, s in enumerate(sheets)}
    pairs = [
        (i, place[s["doc"], s["original"] + 1], "Vorder- und Rückseite")
        for i, s in enumerate(sheets)
        if s["doc"] in both and s["original"] % 2 and (s["doc"], s["original"] + 1) in place
    ]
    # What the owner has put together stays together.
    pairs += [
        (i, i + 1, "bereits so zugeordnet")
        for i, (a, b) in enumerate(pairwise(sheets))
        if a["doc"] == b["doc"] and a["doc"] in arranged
    ]
    joined, _ = cluster(sheets, rarity(sheets, db), pairs, parted(db))
    groups = []
    for members, links in joined:
        kept = (
            len({sheets[i]["doc"] for i in members}) == 1 and sheets[members[0]]["doc"] in arranged
        )
        order = sorted(members) if kept else arrange(members, sheets)
        level, reasons, missing = verdict(members, links, sheets)
        pages = [[sheets[i]["doc"], sheets[i]["page"]] for i in order]
        groups.append(
            {
                "pages": pages,
                "level": level,
                "reasons": reasons,
                "missing": missing,
                "unchanged": is_document(pages, {k: v["pages"] for k, v in docs.items()}),
            }
        )
    return {
        "documents": docs,
        "groups": groups,
        "removed": removed,
        "duplex": bool(both) if duplex is None else duplex,
        "skipped": skipped,
    }


def is_document(pages, counts):
    """This group already exists as a document."""
    doc = pages[0][0]
    return pages == [[doc, n] for n in range(1, counts[doc] + 1)]


class Arrangement(Contract):
    revisions: dict[int, int] = Field(min_length=1, max_length=MAX_SHEETS)
    groups: list[list[tuple[int, int]]] = Field(max_length=MAX_SHEETS)
    # Sheets that no new document gets. They stay in the former scan.
    removed: list[tuple[int, int]] = Field(default=[], max_length=MAX_SHEETS)


class Kept(Contract):
    documents: list[int] = Field(min_length=1, max_length=MAX_SHEETS)
    # Only this one does not belong to the others. Without it, all of them stay as they are.
    out: int | None = None


def parted(db):
    rows = db.execute("SELECT a,b FROM sheet_marks WHERE a<b").fetchall()
    return {pair for a, b in rows for pair in ((a, b), (b, a))}


def part(db, pairs):
    db.executemany(
        "INSERT OR IGNORE INTO sheet_marks(a,b) VALUES (?,?)",
        {(min(pair), max(pair)) for pair in pairs},
    )


def keep(db, plan):
    """The owner says no to a proposal. Nothing changes except that it does not come back."""
    docs = set(plan.documents) | ({plan.out} if plan.out else set())
    if not docs <= {d["id"] for d in candidates(db, True)}:
        raise ValueError("Ein Dokument wurde inzwischen geändert. Bitte die Zuordnung neu öffnen.")
    if plan.out:
        part(db, [(plan.out, doc) for doc in docs - {plan.out}])
        return
    part(db, combinations_with_replacement(sorted(docs), 2))
    for doc in docs:
        (warning,) = db.execute("SELECT warning FROM documents WHERE id=?", (doc,)).fetchone()
        rest = " · ".join(note for note in warning.split(" · ") if note != SEVERAL)
        if rest != warning:
            db.execute("UPDATE documents SET warning=? WHERE id=?", (rest, doc))
        # Not as an action of the user, which would rule out the automatic filing.
        others = ", ".join(f"D-{other}" for other in sorted(docs - {doc}))
        event(db, doc, "Beim Zuordnen einzeln behalten", others)


def inherit(db, created, groups):
    """What was kept apart stays apart in the new documents, and so do the parts of one scan."""
    heirs = {}
    for doc, group in zip(created, groups):
        for source, _ in group:
            heirs.setdefault(source, set()).add(doc)
    pairs = [pair for docs in heirs.values() for pair in combinations(docs, 2)]
    for a, b in db.execute("SELECT a,b FROM sheet_marks WHERE a<b").fetchall():
        if a in heirs or b in heirs:
            pairs += [(x, y) for x in heirs.get(a, {a}) for y in heirs.get(b, {b}) if x != y]
    part(db, pairs)


busy = threading.Lock()


def rearrange(store, plan):
    """Build the new documents first. Only then the former ones move to the trash."""
    if not busy.acquire(blocking=False):
        raise ValueError("Es werden gerade schon Blätter zugeordnet. Bitte kurz warten.")
    try:
        return _rearrange(store, plan)
    finally:
        busy.release()


def _rearrange(store, plan):
    groups = [[list(p) for p in g] for g in plan.groups if g]
    removed = sorted(plan.removed)
    with store.connect() as db:
        allowed = {d["id"]: d for d in candidates(db, True)}
        pages, inputs, turns = {}, {}, {}
        for doc, revision in plan.revisions.items():
            d = allowed.get(doc)
            if not d or d["revision"] != revision:
                raise ValueError(
                    f"D-{doc} wurde inzwischen geändert. Nichts gespeichert. "
                    "Bitte die Zuordnung neu öffnen."
                )
            rows = db.execute(
                "SELECT number,source FROM pages WHERE doc=? AND version=?", (doc, d["version"])
            ).fetchall()
            pages[doc] = {p["number"]: original_page(p) for p in rows}
            # The working copy of a picture was already turned by the recognition.
            pdf = d["ext"] == ".pdf"
            turns[doc] = {p["number"]: turned(db, doc, d["version"], p, pdf) for p in rows}
            row = db.execute(
                """SELECT path,sha FROM files WHERE doc=? AND (role='original' AND ?='.pdf'
                OR role='ocr' AND ?!='.pdf' AND version=?)""",
                (doc, d["ext"], d["ext"], d["version"]),
            ).fetchone()
            inputs[doc] = (store.home / row["path"], row["sha"])
            if d["ext"] != ".pdf":
                pages[doc] = {n: n for n in pages[doc]}
        # Every sheet exactly once. Otherwise one would vanish into the trash unnoticed.
        wanted = Counter([tuple(p) for g in groups for p in g] + removed)
        if wanted != Counter((doc, n) for doc, numbers in pages.items() for n in numbers):
            raise ValueError("Jedes Blatt muss genau einmal zugeordnet oder gelöscht sein.")
        counts = {doc: len(numbers) for doc, numbers in pages.items()}
        groups = [g for g in groups if not is_document(g, counts)]
        if not groups and not removed:
            raise ValueError("Die Blätter sind schon so abgelegt. Es gibt nichts zu ändern.")
        used = sorted({doc for g in groups for doc, _ in g} | {doc for doc, _ in removed})
        # The title may name the sender of just one sheet. The file name fits all of them.
        stems = {doc: Path(allowed[doc]["name"]).stem for doc in used}
        manual = {
            doc: {
                r[0]
                for r in db.execute(
                    "SELECT tag FROM document_tags WHERE doc=? AND origin='Manuell'", (doc,)
                )
            }
            for doc in used
        }
    with tempfile.TemporaryDirectory(dir=store.home / "tmp") as folder:
        work = Path(folder)
        for doc in used:
            path, sha = inputs[doc]
            target = work / f"in-{doc}.pdf"
            shutil.copyfile(path, target)
            if checksum(target) != sha:
                raise ValueError(f"Das Original von D-{doc} ist verändert. Nichts gespeichert.")
        order = work / "plan.json"
        order.write_text(
            json.dumps([[[doc, pages[doc][n], turns[doc][n]] for doc, n in g] for g in groups])
        )
        if groups:
            sandbox(work, order, compose=True)
        # Sheets that are already here may stay together, also after the limit was lowered.
        limit = FileSize(megabytes=500)
        results = [
            result_file(work / f"out-{k}.pdf", limit.bytes) for k in range(1, len(groups) + 1)
        ]
        created = []
        for k, (group, result) in enumerate(zip(groups, results), 1):
            stem = stems[group[0][0]][:200]
            with result.open("rb") as f:
                doc, _ = store.ingest(f, f"{stem} · Teil {k}.pdf", SOURCE, limit=limit)
            created.append(doc)
    with store.connect(True) as db:
        for doc, group in zip(created, groups):
            tags = set().union(*(manual[source] for source, _ in group))
            if tags:
                apply_tag_delta(db, doc, set(), tags)
                row = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
                index_metadata(db, doc, dict(row))
            # Not as an action of the user, which would rule out the automatic filing.
            detail = ", ".join(f"D-{source} S. {n}" for source, n in group)
            event(db, doc, "Aus Blättern zusammengestellt", detail)
        for source in used:
            targets = [d for d, g in zip(created, groups) if any(s == source for s, _ in g)]
            db.execute("INSERT OR IGNORE INTO trash(doc) VALUES (?)", (source,))
            db.execute("DELETE FROM permissions WHERE doc=?", (source,))
            db.execute("DELETE FROM grants WHERE doc=?", (source,))
            db.execute("UPDATE documents SET revision=revision+1 WHERE id=?", (source,))
            gone = [str(n) for doc, n in removed if doc == source]
            detail = []
            if targets:
                detail.append("Blätter neu zugeordnet: " + ", ".join(f"D-{d}" for d in targets))
            if gone:
                detail.append("Beim Zuordnen gelöscht: S. " + ", ".join(gone))
            event(db, source, "Papierkorb · Freigaben entzogen", " · ".join(detail), "Nutzer")
        inherit(db, created, groups)
        twins.settle(db, created)
    return {"created": created, "replaced": used}
