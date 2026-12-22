"""Named archive searches with Berlin calendar boundaries."""

import json
import secrets
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

ZONE = ZoneInfo("Europe/Berlin")
KEY = "saved_filters_v1"
ONE = timedelta(days=1)


SortOrder = Literal["", "day_desc", "day_asc", "imported_desc", "imported_asc"]


class Preset(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    basis: Literal["imported", "day"] = "imported"
    period: str = "lastweek"
    sort: SortOrder = ""
    q: str = Field(default="", max_length=250)
    tag: str = Field(default="", max_length=250)
    party: str = Field(default="", max_length=250)
    kind: str = Field(default="", max_length=250)


def periods(today=None):
    today = today or datetime.now(ZONE).date()
    monday = today - today.weekday() * ONE
    month = today.replace(day=1)
    year = month.replace(month=1)
    return {
        "today": ("Heute", today, today),
        "yesterday": ("Gestern", today - ONE, today - ONE),
        "week": ("Diese Woche", monday, today),
        "lastweek": ("Letzte Woche", monday - 7 * ONE, monday - ONE),
        "seven": ("Letzte 7 Tage", today - 6 * ONE, today),
        "thirty": ("Letzte 30 Tage", today - 29 * ONE, today),
        "month": ("Dieser Monat", month, today),
        "lastmonth": ("Letzter Monat", (month - ONE).replace(day=1), month - ONE),
        "year": ("Dieses Jahr", year, today),
        "lastyear": ("Letztes Jahr", year.replace(year=year.year - 1), year - ONE),
        "any": ("Alle Zeiträume", None, None),
    }


def bounds(period, basis, today=None):
    if isinstance(period, str):
        period = period.strip()
    options = periods(today)
    if period not in options or basis not in ("day", "imported"):
        raise ValueError("Ungültiger Datumsfilter.")
    _, start, end = options[period]
    if start is None:
        return {}
    if basis == "day":
        return {"start": start, "end": end}

    def midnight(day):
        return datetime.combine(day, time.min, ZONE).astimezone(UTC).isoformat()

    return {"imported_range": (midnight(start), midnight(end + ONE))}


def saved(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    if row:
        return json.loads(row[0])
    return [dict(id="lastweek", **Preset(name="Letzte Woche").model_dump())]


def change(db, fid, preset=None):
    items = saved(db)
    if fid == "new" and preset:
        fid = secrets.token_hex(12)
        items.append({"id": fid})
    target = next((x for x in items if x["id"] == fid), None)
    if target is None:
        raise ValueError("Filter nicht mehr vorhanden.")
    if preset is None:
        items.remove(target)
    else:
        bounds(preset.period, preset.basis)
        if preset.period == "any" and not any((preset.q, preset.kind, preset.tag, preset.party)):
            raise ValueError("Wähle einen Zeitraum oder gib ein Suchkriterium an.")
        if any(x is not target and x["name"].casefold() == preset.name.casefold() for x in items):
            raise ValueError("Dieser Filtername ist bereits vergeben.")
        target.update(preset.model_dump())
    db.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (KEY, json.dumps(items)),
    )
    return target
