"""Sender, date, reference and amount as the AI has read them.

The AI understands from the context who has written a letter, no matter where the name stands.
It can also invent something. So every value has to be in the text, but misread umlauts and
missing spaces do not count against it.
"""

import re
import unicodedata
from datetime import date

from .core import nfkc, norm
from .processing import ADDRESSEE, MAX_TITLE_TEXT, UNTIL, full_year
from .sheets import MONTHS

# The names in the answer of the AI and those in the archive.
FIELDS = {
    "absender": "party",
    "datum": "day",
    "referenz": "reference",
    "betrag": "amount",
    "waehrung": "currency",
    "faellig": "due",
}
NAMES = {
    "party": "Absender",
    "day": "Datum",
    "reference": "Referenz",
    "amount": "Betrag",
    "currency": "Währung",
    "due": "Fälligkeit",
}
CURRENCIES = {
    "EUR": r"€|\beuro?\b",
    "CHF": r"\bchf\b|\bfr\.",
    "USD": r"\$|\busd\b",
    "GBP": r"£|\bgbp\b",
}
LEGAL = {"gmbh", "ag", "kg", "co", "mbh", "ohg", "se", "ug", "ev", "eg", "gbr", "und", "der", "die"}


def fold(value):
    """The same for Müller, Mueller and a Muller that the text recognition has made of it."""
    value = unicodedata.normalize("NFKD", norm(value).replace("ß", "ss"))
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"(?<=[aou])e", "", value)


def name_words(value):
    return [w for w in re.findall(r"[^\W_]+", fold(value)) if w not in LEGAL]


def recipient(name, lines):
    """The name stands only in the address field, below Herrn or Frau."""
    wanted = " ".join(re.findall(r"[^\W_]+", fold(name)))
    places = [
        (i, line)
        for i, line in enumerate(lines)
        if wanted in " ".join(re.findall(r"[^\W_]+", line))
    ]
    titles = {fold(t) for t in ADDRESSEE}
    return bool(places) and all(
        (i and lines[i - 1] in titles)
        or re.match(r"(?:an )?(?:herrn?|frau|familie|eheleute|sehr geehrte[rs]?)\b", line)
        for i, line in places
    )


def sender(value, text, known=()):
    value = " ".join(nfkc(value).split()).strip(" ,;·|")
    words = name_words(value)
    if not 2 <= len(value) <= 120 or not any(len(w) > 1 for w in words) or "[" in value:
        return ""
    lines = [fold(line) for line in text.splitlines() if line.strip()]
    folded = "\n".join(lines)
    there = set(re.findall(r"[^\W_]+", folded))
    # The recognition sometimes separates or joins words.
    joined = re.sub(r"[\W_]+", "", folded)
    found = sum(w in there or len(w) > 4 and w in joined for w in words)
    if found * 3 < len(words) * 2 or recipient(value, lines):
        return ""
    # One sender should not stand in the archive with several spellings.
    same = {name for name in known if name_words(name) == words}
    exact = {name for name in same if fold(name) == fold(value)}
    return min(exact or same) if len(exact or same) == 1 else value


def as_date(day, month, year):
    try:
        return date(full_year(year), int(month), int(day))
    except ValueError:
        return None


def dates(text, deadlines=True):
    """All dates of the text, except dates of birth and, if asked, those after "bis"."""
    text = norm(text)
    months = "|".join(sorted(MONTHS, key=len, reverse=True))
    found = set()
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s?[./]\s?(\d{1,2})\s?[./]\s?(\d{4}|\d\d)(?!\d)", text):
        found.add((as_date(*m.groups()), m.start()))
    for m in re.finditer(r"(?<!\d)(\d{4})-(\d\d)-(\d\d)(?!\d)", text):
        found.add((as_date(m[3], m[2], m[1]), m.start()))
    for m in re.finditer(rf"(?<!\d)(\d{{1,2}})\.?\s?({months})\.?\s?(\d{{4}})(?!\d)", text):
        found.add((as_date(m[1], MONTHS[m[2]], m[3]), m.start()))
    return {
        d
        for d, at in found
        if d
        and not re.search(r"\bgeb[a-z.]*\W+(?:am\W+)?$", text[:at][-20:])
        and (deadlines or not UNTIL.search(text[:at][-50:]))
    }


def day(value, text, deadlines=True):
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value.strip())
    if m:
        found = as_date(m[3], m[2], m[1])
    else:
        m = re.fullmatch(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", value.strip())
        found = as_date(*m.groups()) if m else None
    return found.isoformat() if found and found in dates(text, deadlines) else ""


def reference(value, text):
    value = " ".join(nfkc(value).split()).strip(" .,:;#")
    value = re.sub(r"(?i)^[a-zäöü. -]*(?:nummer|nr\.?|zeichen)\s*:?\s+", "", value)
    # At most the reference of a letter, no account and no sentence.
    if (
        not 3 <= len(value) <= 60
        or sum(c.isdigit() for c in value) < 2
        or re.match(r"(?i)[a-z]{2}\d{2}[ \d]{10,}$", value)
        or re.fullmatch(r"\d{1,2}\.\s?\d{1,2}\.\s?\d{4}", value)
    ):
        return ""

    def tight(s):
        return re.sub(r"\s", "", norm(s))

    return value if re.search(rf"(?<!\d){re.escape(tight(value))}(?!\d)", tight(text)) else ""


AMOUNT = r"-?\d{1,3}(?:[. ']\d{3})+,\d\d|-?\d{1,3}(?:[,']\d{3})+\.\d\d|-?\d+[.,]\d\d"


def cents(value):
    digits = re.sub(r"\D", "", value)
    return (-1 if value.strip().startswith("-") else 1) * int(digits)


def amount(value, text):
    m = re.fullmatch(rf"\D{{0,6}}({AMOUNT}|-?\d+)\D{{0,6}}", " ".join(value.split()))
    if not m:
        return ""
    wanted = cents(m[1]) * (1 if re.search(r"[.,]\d\d$", m[1]) else 100)
    if not wanted or not any(
        cents(found) == wanted
        for found in re.findall(rf"(?<![\d.,])(?:{AMOUNT})(?![.,]?\d)", nfkc(text))
    ):
        return ""
    whole, rest = divmod(abs(wanted), 100)
    return ("-" if wanted < 0 else "") + f"{whole:,}".replace(",", ".") + f",{rest:02d}"


def verified(answer, text, known=()):
    """What of the answer the text confirms. Unknown and missing values are simply left out."""
    given = {k: answer.get(k) for k in FIELDS}
    given = {k: v if isinstance(v, str) else "" for k, v in given.items()}
    text = text[: 5 * MAX_TITLE_TEXT]
    found = {
        "party": sender(given["absender"], text, known),
        "day": day(given["datum"], text, False),
        "reference": reference(given["referenz"], text),
        "amount": amount(given["betrag"], text),
        "due": day(given["faellig"], text),
    }
    code = {"€": "EUR", "EURO": "EUR"}.get(given["waehrung"].strip().upper()) or given[
        "waehrung"
    ].strip().upper()
    found["currency"] = (
        code
        if found["amount"] and code in CURRENCIES and re.search(CURRENCIES[code], norm(text))
        else ""
    )
    if found["due"] and found["day"] and found["due"] < found["day"]:
        found["due"] = ""
    return {k: v for k, v in found.items() if v}


def missing(db, d, found):
    """The part that the document does not have yet and that the owner has not refused."""
    refused = {
        (field, norm(value))
        for field, value in db.execute(
            "SELECT field,value FROM suggestions WHERE doc=? AND decision='rejected'", (d["id"],)
        )
    }
    left = {k: v for k, v in found.items() if not d[k] and (k, norm(v)) not in refused}
    if "currency" in left and "amount" not in left:
        # The amount from the text already stands there and may be in another currency.
        del left["currency"]
    return left


def parties(db):
    return [r[0] for r in db.execute("SELECT name FROM labels WHERE category='party'")]
