"""Which tiles the dashboard shows, in which order and size. The owner decides."""

import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator

KEY = "dashboard"
Size = Literal["small", "medium", "large", "wide"]
SIZES = {"small": "Klein", "medium": "Mittel", "large": "Groß", "wide": "Extragroß"}
SMALL, ALL = ("small", "medium"), tuple(SIZES)
# Name, possible sizes, size at the start. Small and medium tiles show less than the large ones.
TILES = {
    "mix": ("Dokumenttypen", ("wide",), "wide"),
    "todo": ("Aufgaben", ALL, "small"),
    "security": ("Sicherheit", ALL[:3], "small"),
    "backup": ("Sicherungen", ALL[:3], "small"),
    "updates": ("Updates", ALL[:3], "small"),
    "sent": ("Anfragen gesendet", ALL, "small"),
    "received": ("Anfragen erhalten", ALL, "small"),
    "twins": ("Dubletten", ALL[:3], "small"),
    "checks": ("Suchläufe", ALL[:3], "small"),
    "service": ("Hintergrunddienst", ALL[:3], "medium"),
    "work": ("Arbeitslisten", ALL[:3], "medium"),
    "arrivals": ("Eingänge", ALL, "medium"),
    "load": ("Auslastung", SMALL, "medium"),
    "processing": ("Verarbeitung", SMALL, "medium"),
    "documents": ("Dokumente", SMALL, "small"),
    "filed": ("Abgelegt", SMALL, "small"),
    "summaries": ("Kurzfassungen", SMALL, "small"),
    "tags": ("Verwendete Tags", ALL[:3], "small"),
    "types": ("Häufigste Dokumenttypen", ALL, "large"),
    "log": ("Ereignisprotokoll", ALL[1:], "large"),
}


class Tile(BaseModel, extra="forbid"):
    key: str = Field(max_length=20)
    size: Size


class Layout(BaseModel, extra="forbid"):
    tiles: list[Tile] = Field(max_length=len(TILES))
    # Hints that the owner has marked as settled.
    done: list[Literal["backup", "check"]] = Field(default_factory=list, max_length=2)
    # An arrangement from before version 2 does not know the strip with the document types,
    # one from before version 3 not the service in the background.
    version: int = 1

    @field_validator("tiles")
    @classmethod
    def known(cls, tiles):
        """A copy from another version may name tiles or sizes that do not exist here."""
        found = {}
        for tile in tiles:
            if tile.key in TILES and tile.key not in found:
                _, sizes, normal = TILES[tile.key]
                found[tile.key] = Tile(
                    key=tile.key, size=tile.size if tile.size in sizes else normal
                )
        return list(found.values())


class Done(BaseModel, extra="forbid"):
    done: list[Literal["backup", "check"]] = Field(max_length=2)


def standard():
    return Layout(
        version=3, tiles=[Tile(key=key, size=size) for key, (_, _, size) in TILES.items()]
    )


def load(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    try:
        layout = Layout.model_validate_json(row[0]) if row else standard()
    except ValueError:
        return standard()
    if layout.version < 2:
        others = [t for t in layout.tiles if t.key != "mix"]
        layout = layout.model_copy(
            update={"version": 2, "tiles": [Tile(key="mix", size="wide"), *others]}
        )
    if layout.version < 3:
        tiles = [t for t in layout.tiles if t.key != "service"]
        # Below the strip, where the owner sees that it is new.
        at = 1 if tiles and tiles[0].key == "mix" else 0
        tiles.insert(at, Tile(key="service", size="medium"))
        layout = layout.model_copy(update={"version": 3, "tiles": tiles})
    return layout


def save(db, layout):
    db.execute(
        "INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (KEY, layout.model_dump_json())
    )


def arrange(db, tiles):
    save(db, load(db).model_copy(update={"tiles": tiles}))


def settle(db, done):
    save(db, load(db).model_copy(update={"done": sorted(set(done))}))


def report(db):
    return load(db).model_dump() | {
        "available": [
            {"key": key, "name": name, "sizes": sizes, "size": size}
            for key, (name, sizes, size) in TILES.items()
        ],
        "sizes": SIZES,
        "standard": [t.model_dump() for t in standard().tiles],
    }


def embedded(db):
    """For the page itself, so that the tiles do not jump after loading."""
    return json.dumps(report(db), ensure_ascii=False)
