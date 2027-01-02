"""Installation-local daily review. The web service never runs the host's updater."""

import hashlib
import json
import os
import stat
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import access

PROFILES = {"off": (), "pi": ("host",), "lxc": ("host", "guest"), "docker": ("host", "container")}
NAMES = {"host": "Host", "guest": "LXC", "container": "Docker", "pi": "Raspberry Pi"}
ORDER = ("action", "review", "unknown", "ok")
MESSAGES = {
    "first": "Erster regulärer Lauf steht noch aus.",
    "missing": "Nachweis fehlt. Zeitplan und Leserechte prüfen.",
    "busy": "Die Prüfung läuft noch.",
    "disabled": "Zeitplan aktivieren.",
    "failed": "Fehlgeschlagenen Lauf prüfen.",
    "invalid": "Berichtsformat und Leserechte prüfen.",
    "time": "Veralteter Nachweis. Zeitplan und Uhrzeit prüfen.",
    "lists": "Paketlisten prüfen.",
    "backup": "Sicherungsnachweis prüfen.",
    "app": "Papermind-Version prüfen.",
    "reboot": "Systemneustart prüfen.",
    "restart": "Dienstneustarts prüfen.",
    "held": "Zurückgehaltene Pakete prüfen.",
    "packages": "Offene Updates prüfen.",
    "service": "Dienststatus prüfen.",
    "blocked": "Sperrgrund und Sicherung prüfen.",
    "incomplete": "Unvollständige Installation prüfen.",
    "pending": "Automatische Nachprüfung steht aus.",
    "config": "Konfiguration prüfen und erneut speichern.",
}
ALIASES = {"unavailable": "missing", "dpkg": "incomplete"}
LOCK = threading.Lock()
CONFIG = "update-review.json"
LAST = "update-review-last.json"
LIMIT = 8192


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: Literal["off", "pi", "lxc", "docker"] = "off"
    clock: str = Field(default="09:30", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    zone: str = Field(default="UTC", max_length=80, pattern=r"^[a-zA-Z0-9_+/-]+$")

    @field_validator("zone")
    @classmethod
    def validate_zone(cls, key):
        try:
            ZoneInfo(key)
        except (ValueError, ZoneInfoNotFoundError, OSError, ImportError):
            raise ValueError from None
        return key


def save(home, schedule):
    with LOCK:
        access.write(home / CONFIG, schedule.model_dump_json().encode())
        (home / LAST).unlink(missing_ok=True)


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def read(path):
    # No URL, user-provided path, symlink, FIFO or unbounded file read.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o002:
            raise ValueError
        raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError
    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise TypeError
    return data


ERRORS = (OSError, ValueError, TypeError, RecursionError, OverflowError, KeyError)


def part(key, state="unknown", codes=("missing",), at=0, counts=(0, 0, 0)):
    return {
        "name": NAMES[key],
        "state": state,
        "messages": [MESSAGES[c] for c in codes],
        "at": at,
        "security": counts[0],
        "other": counts[1],
        "installed": counts[2],
    }


def examine(key, item, day, tz, until, now):
    if not isinstance(item, dict) or set(item) != {
        "state",
        "codes",
        "at",
        "security",
        "other",
        "installed",
    }:
        raise ValueError
    state, codes, at = item["state"], item["codes"], item["at"]
    counts = [item[k] for k in ("security", "other", "installed")]
    if (
        state not in ORDER
        or not isinstance(codes, list)
        or len(codes) > 24
        or any(type(n) is not int or not 0 <= n < 100000 for n in counts)
        or type(at) is not int
        or not 0 <= at <= until
        or (state == "ok") != (not codes)
        or (state == "ok" and (not at or any(counts[:2])))
    ):
        raise ValueError
    codes = [ALIASES.get(c, c) for c in codes]
    if "pending" in codes or "config" in codes:
        raise ValueError
    if at and (datetime.fromtimestamp(at, tz).date() < day or now - at > 26 * 3600):
        return part(key, codes=["time"], at=at)
    return part(key, state, codes, at, counts)


def evidence(schedule, now, day, tz):
    root = Path(os.environ.get("PAPERMIND_REVIEW_DIR") or "/var/lib/pm-review")
    keys = PROFILES[schedule.profile]
    names = ("pi",) if schedule.profile == "pi" else keys
    try:
        if not root.is_absolute() or root.is_symlink() or root.stat().st_mode & 0o002:
            raise ValueError
        # A combined report is authoritative if present. Never fall back on error.
        bundle = read(root / "status.json")
        if (
            set(bundle) != {"at", *keys}
            or type(bundle["at"]) is not int
            or not 0 < bundle["at"] <= now
        ):
            raise ValueError
        outdated = datetime.fromtimestamp(bundle["at"], tz).date() < day
    except FileNotFoundError:
        bundle = None
    except ERRORS:
        return [part(k, codes=["invalid"]) for k in names]
    parts = []
    for key, name in zip(keys, names, strict=True):
        try:
            if bundle is not None and outdated:
                row = part(name, codes=["time"])
            else:
                item = bundle[key] if bundle is not None else read(root / (key + ".json"))
                row = examine(name, item, day, tz, bundle["at"] if bundle else now, now)
        except FileNotFoundError:
            row = part(name)
        except ERRORS:
            row = part(name, codes=["invalid"])
        parts.append(row)
    return parts


def review(home, now, *, automatic=False):
    """Match current evidence to the last scheduled observation, never trust cached success."""
    with LOCK:
        try:
            schedule = Schedule.model_validate(read(home / CONFIG))
        except FileNotFoundError:
            schedule = Schedule()
        except ERRORS:
            return {
                "schedule": Schedule(),
                "state": "unknown",
                "message": MESSAGES["config"],
                "parts": [],
            }
        result = {"schedule": schedule, "state": None, "parts": [], "message": "", "checked": ""}
        if schedule.profile == "off":
            return result
        tz = ZoneInfo(schedule.zone)
        local = datetime.fromtimestamp(now, tz)
        # Compare wall times so a missed spring hour runs afterwards. One slot per local day.
        day = local.date()
        hour, minute = map(int, schedule.clock.split(":"))
        if (
            now
            < local.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0).timestamp()
        ):
            day -= timedelta(days=1)
        parts = evidence(schedule, now, day, tz)
        state = next(v for v in ORDER if any(p["state"] == v for p in parts))
        signature = hashlib.sha256(
            json.dumps([schedule.model_dump(), day.isoformat(), parts], sort_keys=True).encode()
        ).hexdigest()
        try:
            last = read(home / LAST)
        except ERRORS:
            last = {}
        checked = last.get("at")
        if last.get("signature") != signature or type(checked) is not int or not 0 < checked <= now:
            checked = 0
            if automatic:
                access.write(
                    home / LAST,
                    json.dumps({"signature": signature, "at": now, "state": state}).encode(),
                )
                checked = now

        def stamp(t):
            return datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d %H:%M") if t else ""

        if not checked and state == "ok":
            state = "unknown"
            result["message"] = MESSAGES["pending"]
        for p in parts:
            p["stamp"] = stamp(p["at"])
        return dict(result, state=state, parts=parts, checked=stamp(checked))


def run(home, stop):
    """Check once per minute, including late arrivals and startup after downtime."""
    while not stop.is_set():
        try:
            review(home, int(time.time()), automatic=True)
        except ERRORS:
            # Retry a read-only volume or transient file error. The page never assumes success.
            pass
        stop.wait(60 - time.time() % 60)
