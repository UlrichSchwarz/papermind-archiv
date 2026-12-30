"""The languages of the interface.

The German text in templates, scripts and messages is the key. locales/<code>.json holds the
translations. Without one, the German text appears. The server keeps storing its messages in German,
because later steps read them. The browser translates them when it shows them.
"""

import json
import re
from functools import lru_cache

from jinja2.ext import Extension
from markupsafe import Markup, escape

from .core import BASE

LANGUAGES = {
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
}
KEY = "language"
# Written into a new archive. An archive from before the languages has no entry and stays German.
FIRST = "en"
BEFORE = "de"

TOKENS = re.compile(
    r"<!--.*?-->|<(?:script|style|pre)\b.*?</(?:script|style|pre)>|{%.*?%}|{#.*?#}"
    r"|(?P<value>{{.*?}})|(?P<inline></?(?:b|code)>)|(?P<tag><[/!a-zA-Z](?:{%.*?%}|{{.*?}}|[^>])*>)",
    re.DOTALL,
)
ATTRIBUTES = re.compile(r'(\s(?:title|aria-label|placeholder|alt)=")([^"{}]+)(")')
WORD = re.compile(r"[^\W\d_]{2,}")
# Names, commands and placeholders that show an address or a format.
PLAIN = re.compile(
    r"^(https?://\S*|\S+\.\S+\.\S+|/\S*|-----.*|Papermind( v)?|(<b>)?Paper(</b>)?|mind|Paper<b>mind</b>"
    r"|Demo|OCRmyPDF|Homebrew|veraPDF|MCP|MCP · {0}|&\w+;)$"
)


def load(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    return row[0] if row and row[0] in LANGUAGES else BEFORE


def save(db, code):
    if code not in LANGUAGES:
        raise ValueError("Diese Sprache gibt es nicht.")
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (KEY, code))


@lru_cache
def catalog(code):
    if code == BEFORE:
        return {}
    return json.loads((BASE / "locales" / f"{code}.json").read_text("utf-8"))


@lru_cache
def script(code):
    """Loaded before all other scripts of a page."""
    texts = json.dumps(catalog(code), ensure_ascii=False, separators=(",", ":"))
    return f'"use strict";\nconst LANGUAGE = "{code}", CATALOG = {texts};\n'


def translator(code):
    texts = catalog(code)

    def translate(key, *values):
        text = texts.get(key, key)
        for i, value in enumerate(values):
            text = text.replace(f"{{{i}}}", str(escape(value)))
        # Catalogs belong to the program, and a test limits their markup.
        return Markup(text)

    return translate


def context(code):
    return {"lang": code, "languages": LANGUAGES, "_": translator(code)}


def keys(source):
    """Every text in a template that has to be translated."""
    found = []
    replace_texts(source, lambda key, values: found.append(key) or "")
    return found + re.findall(r'\b_\("([^"]+)"\)', source)


def replace_texts(source, write):
    out, run = [], []

    def flush():
        text = "".join(run)
        run.clear()
        lead = re.match(r"(?:\s|[·＋+×←→])*", text)[0]
        rest = text[len(lead) :]
        tail = re.search(r"(?:\s|[·←→×])*$", rest)[0]
        key = rest[: len(rest) - len(tail)]
        values = []

        def number(found):
            values.append(found[1].strip())
            return f"{{{len(values) - 1}}}"

        key = " ".join(re.sub(r"{{(.*?)}}", number, key).split())
        words = re.sub(r"{\d}|</?\w+>|&\w+;", " ", key)
        plain = PLAIN.match(key) or re.fullmatch(r"<code>[^<]*</code>", key)
        if WORD.search(words) and not plain:
            out.append(lead + write(key, values) + tail)
        else:
            out.append(text)

    at = 0
    for token in TOKENS.finditer(source):
        run.append(source[at : token.start()])
        at = token.end()
        if token["value"] or token["inline"]:
            run.append(token[0])
            continue
        flush()
        out.append(
            ATTRIBUTES.sub(
                lambda a: (
                    a[0]
                    if PLAIN.match(a[2]) or not WORD.search(a[2])
                    else a[1] + write(a[2], []) + a[3]
                ),
                token[0],
            )
            if token["tag"]
            else token[0]
        )
    run.append(source[at:])
    flush()
    return "".join(out)


class Texts(Extension):
    """Translates the plain text of a template, so that the templates themselves stay readable."""

    def preprocess(self, source, name, filename=None):
        return replace_texts(
            source,
            lambda key, values: (
                "{{ _(" + ", ".join([json.dumps(key, ensure_ascii=False), *values]) + ") }}"
            ),
        )


def install(templates):
    templates.env.add_extension(Texts)
    # Also for templates that are rendered without a request.
    templates.env.globals.update(context(BEFORE))
