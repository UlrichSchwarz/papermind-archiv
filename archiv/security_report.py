"""Owner-only, local evidence. No network calls, shell commands or changes to the host."""

import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock

from . import access, dashboard, i18n, integrity, releases, update_review
from .core import BASE
from .search import AgentPolicy

DAY = 86400
LOCK = Lock()
MANUAL = (
    "firewall",
    "egress",
    "ssh",
    "patches",
    "tls",
    "isolation",
    "accounts",
    "offline",
    "alerts",
)


def stamp(t):
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M UTC")


def recent(value, window, now):
    return type(value) is int and 0 < value <= now + 60 and now - value <= window


def mark(home, name, checked):
    if name not in MANUAL:
        raise LookupError
    path = home / ("operator-" + name + ".check")
    ts = int(time.time()) if checked else 0
    with LOCK:
        access.write(path, str(ts).encode())
    return stamp(ts) if ts else ""


def confirmed(home, name, now):
    try:
        ts = int((home / ("operator-" + name + ".check")).read_text())
        return stamp(ts) if recent(ts, 30 * DAY, now) else ""
    except (OSError, ValueError):
        return ""


@lru_cache
def prompts(language):
    """A complete task for the agent of whoever runs the server, one for each manual check."""
    t = json.loads((BASE / "prompts" / f"{language}.json").read_text("utf-8"))
    titles = i18n.catalog(language)

    def section(name, lines):
        return f"{t[name]}:\n" + "\n".join(lines)

    def write(name):
        point, title = t["points"][name], TITLES[name]
        return "\n\n".join(
            [
                t["intro"],
                f"{t['point']}: {titles.get(title, title)}\n{t['goal']}: {point['goal']}",
                section("rules", [f"- {x}" for x in t["rule_list"]]),
                section("facts", [f"- {x}" for x in t["fact_list"]]),
                section("steps", [f"{i}. {x}" for i, x in enumerate(point["steps"], 1)]),
                section("report", [f"- {x}" for x in t["report_list"]]),
            ]
        )

    return {name: write(name) for name in MANUAL}


def privileges():
    if not sys.platform.startswith("linux"):
        return "unknown"
    fields = dict(
        line.split(":", 1)
        for line in Path("/proc/self/status").read_text().splitlines()
        if ":" in line
    )
    return "ok" if fields["NoNewPrivs"].strip() == "1" else "review"


def unrestricted(store):
    with store.connect() as db:
        policies = db.execute("""SELECT s.value FROM clients c JOIN settings s
                            ON s.key='agent_policy/'||c.digest""")
        for (raw,) in policies:
            p = AgentPolicy.model_validate_json(raw)
            if p.scope == "all" and not p.paused:
                return "review"
    return "ok"


def update_status(now, observed):
    if releases.container:
        # report() would trigger a network request on some installations.
        with releases.container.lock:
            data = vars(releases.container).copy()
    else:
        data = dashboard.updates(dashboard.UPDATES)
    if data:
        observed["update"] = data.get("checked")
    if data and data.get("pending"):
        return "review"
    if not data or data.get("error") or not recent(data.get("checked"), 2 * DAY, now):
        return "unknown"
    if not data.get("latest") or not data.get("installed"):
        return "unknown"
    return "ok" if data["installed"] == data["latest"] else "review"


def backup_status(host, now):
    if not host or host.get("stale", True):
        return dict.fromkeys(("backup", "key", "restore"), "unknown")
    daily = host.get("daily") or {}
    drill = host.get("drill") or {}

    def check(timer, error, valid):
        if error or not host.get(timer):
            return "action"
        return "ok" if valid else "review"

    restored = (
        drill.get("end") if drill.get("state") == "ok" else drill.get("last") or host.get("restore")
    )
    return {
        "backup": check(
            "daily_timer",
            host.get("daily_error") or host.get("storage_error"),
            recent(daily.get("at"), 36 * 3600, now)
            and recent(daily.get("checked"), 36 * 3600, now)
            and daily["checked"] >= daily["at"]
            and daily.get("size", 0) > 0,
        ),
        "key": check(
            "keys_timer", host.get("keys_error"), recent(host.get("keycheck"), 36 * 3600, now)
        ),
        "restore": check(
            "drill_timer",
            host.get("drill_error") or drill.get("state") in ("failed", "interrupted", "invalid"),
            recent(restored, 8 * DAY, now),
        ),
    }


def seal(store, observed):
    result = integrity.status(store)
    observed["integrity"] = (result.get("last_full") or {}).get("end")
    state = result["state"]
    return {
        "ok": "ok",
        "alarm": "action",
        "invalid": "action",
        "stale": "review",
        "pending": "review",
    }.get(state, "unknown")


def report(store, secure):
    now = int(time.time())

    def evaluate(fn):
        try:
            return fn()
        except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error):
            return "unknown"

    host = dashboard.host_status() or {}
    drill = host.get("drill") or {}
    observed = {
        "backup": (host.get("daily") or {}).get("checked"),
        "key": host.get("keycheck"),
        "restore": drill.get("end")
        if drill.get("state") == "ok"
        else drill.get("last") or host.get("restore"),
    }
    checks = {
        "integrity": evaluate(lambda: seal(store, observed)),
        **backup_status(host, now),
        "update": evaluate(lambda: update_status(now, observed)),
        "process": "unknown"
        if not hasattr(os, "geteuid")
        else ("action" if os.geteuid() == 0 else "ok"),
        "privileges": evaluate(privileges),
        "folder": evaluate(lambda: "action" if store.home.stat().st_mode & 0o077 else "ok"),
        "cookie": "ok" if secure else "review",
        "ocr": "unknown"
        if sys.platform != "linux"
        else ("ok" if shutil.which("bwrap") else "action"),
        "mcp": evaluate(lambda: unrestricted(store)),
    }
    daily_patches = update_review.review(store.home, now)
    if daily_patches["state"]:
        checks["daily_patches"] = daily_patches["state"]
    order = update_review.ORDER
    rows = sorted(checks.items(), key=lambda x: order.index(x[1]))
    manual = [(name, confirmed(store.home, name, now)) for name in MANUAL]
    return {
        "observed": {
            name: stamp(t) for name, t in observed.items() if type(t) is int and 0 < t <= now + 60
        },
        "titles": TITLES,
        "steps": STEPS,
        "reasons": REASONS,
        "at": stamp(now),
        "rows": rows,
        "daily_patches": daily_patches,
        "manual": manual,
        "counts": {v: list(checks.values()).count(v) for v in order},
        "remaining": sum(not ts for _, ts in manual),
    }


TITLES = {
    "integrity": "Integrität und Signaturen",
    "backup": "Tägliche Sicherung",
    "key": "Schlüsselprüfung",
    "restore": "Wiederherstellungsprobe",
    "update": "Papermind-Version",
    "process": "Dienstkonto",
    "privileges": "Linux · NoNewPrivileges",
    "folder": "Datenverzeichnis",
    "cookie": "Sitzungscookie",
    "ocr": "Linux · OCR-Isolation",
    "mcp": "MCP · Archivweiter Zugriff",
    "firewall": "Firewall und Zugriff",
    "egress": "Ausgehende Verbindungen",
    "ssh": "SSH und Fernwartung",
    "patches": "Systemupdates",
    "tls": "HTTPS und Zertifikate",
    "isolation": "Host und Container",
    "accounts": "Konten und Freigaben",
    "offline": "Notfallzugang und Originale",
    "alerts": "Protokolle und Warnungen",
}

STEPS = {
    "integrity": "Bei Alarm nichts ändern. Sicherungen aufbewahren und unter Sicherheit die letzte Vollprüfung prüfen.",
    "backup": "Unter Sicherungen das Ziel und den Zeitplan prüfen. Neue Kopie erstellen und zurücklesen lassen.",
    "key": "Prüfdienst und Zugriff auf die Schlüsselablage kontrollieren. Schlüssel nicht in das Archiv kopieren.",
    "restore": "Eine Sicherung auf einem getrennten Testsystem wiederherstellen und Anmeldung sowie Lesbarkeit prüfen.",
    "update": "Unter Updates die Version prüfen und vor der Installation eine Sicherung verifizieren.",
    "process": "Ein eigenes Dienstkonto verwenden. Nur notwendige Verzeichnisse zum Schreiben freigeben.",
    "privileges": "Unter Linux den Schutz vor zusätzlichen Rechten im Dienst oder Container aktivieren und OCR testen.",
    "folder": "Eigentümer und Modus 0700 des Archivordners prüfen. Rechte nicht pauschal rekursiv ändern.",
    "cookie": "Im Netzwerk HTTPS einrichten und die Archivadresse anpassen. Lokales HTTP nur am eigenen Gerät oder im sicheren Tunnel nutzen.",
    "ocr": "Unter Linux Bubblewrap und das Containerprofil prüfen. Einen künstlichen Scan verarbeiten.",
    "mcp": "Unter Agenten die Freigaben und Datenwege prüfen. Wenn möglich auf Einzelrechte oder Filter begrenzen.",
    "firewall": "Nur benötigte Zugänge für erlaubte Geräte oder VPN öffnen. IPv4 und IPv6 prüfen. Vor Änderungen einen Konsolenzugang sicherstellen.",
    "egress": "Ziele für KI, Mail, DNS und Updates je Dienst begrenzen. Sicherstellen, dass vertrauliche Inhalte lokal bleiben.",
    "ssh": "Unnötige Fernzugänge abschalten. Schlüsselanmeldung in einer zweiten Sitzung testen, bevor du Passwörter deaktivierst.",
    "patches": "Sicherheitsupdates für Host, Gast und Container einplanen. Letzte Installation und notwendigen Neustart prüfen.",
    "tls": "Am Endgerät Namen, Vertrauen und Ablauf prüfen. Erneuerung planen und direkten Zugriff am Proxy vorbei sperren.",
    "isolation": "Unprivilegierten Betrieb, Schutzprofil, Speichergrenzen und notwendige Einbindungen prüfen. Zugriff auf den Host begrenzen.",
    "accounts": "Alte Konten sperren, nicht benötigte Schlüssel widerrufen und Rechte mit einem Testkonto kontrollieren.",
    "offline": "Eine unabhängige Kopie vor Änderung schützen. Schlüssel getrennt verwahren und Wiederherstellung ohne das bisherige Gerät testen.",
    "alerts": "Fehlgeschlagene Dienste und Anmeldungen kontrollieren. Warnweg testen und sensible Daten aus Protokollen fernhalten.",
}

REASONS = {
    "integrity": {
        "ok": "Der signierte Prüfbericht ist aktuell und stimmt mit dem Archivstand überein.",
        "action": "Abweichung oder ungültiger Prüfnachweis.",
        "review": "Der aktuelle Stand ist noch nicht bestätigt.",
    },
    "backup": {"ok": "Zeitplan aktiv, Sicherung und Rückleseprüfung innerhalb von 36 Stunden."},
    "key": {"ok": "Schlüsselprüfung aktiv und innerhalb von 36 Stunden bestätigt."},
    "restore": {"ok": "Zeitplan aktiv und erfolgreiche Probe innerhalb von acht Tagen."},
    "update": {
        "ok": "Die installierte Version entspricht dem letzten Vergleich innerhalb von 48 Stunden.",
        "review": "Versionsunterschied oder ausstehende Aktualisierung.",
    },
    "process": {
        "ok": "Der Webdienst läuft ohne Root-Identität.",
        "action": "Der Webdienst läuft als root.",
    },
    "privileges": {
        "ok": "Die Prozesssperre ist aktiv.",
        "review": "Der Prozess meldet keine aktive Sperre.",
    },
    "folder": {
        "ok": "Der Dateimodus erlaubt nur dem Eigentümer Zugriff.",
        "action": "Gruppen oder andere Benutzer haben Rechte am Ordner.",
    },
    "cookie": {
        "ok": "Papermind setzt für diesen Zugang das Secure-Attribut.",
        "review": "Lokaler Zugang ohne Secure-Attribut.",
    },
    "ocr": {
        "ok": "Bubblewrap ist verfügbar. Die Ausführung muss separat getestet werden.",
        "action": "Bubblewrap ist nicht im Suchpfad.",
    },
    "mcp": {
        "ok": "Keine aktive MCP-Regel mit pauschalem Zugriff auf alle Dokumente.",
        "review": "Mindestens eine aktive MCP-Regel umfasst das gesamte Archiv.",
    },
}

for name in ("backup", "key", "restore"):
    REASONS[name]["action"] = "Zeitplan inaktiv oder Fehler gemeldet."
    REASONS[name]["review"] = "Kein rechtzeitiger Erfolgsnachweis."
for choices in REASONS.values():
    choices["unknown"] = (
        "Keine aktuelle, auswertbare Meldung. Die Funktion kann auch extern eingerichtet sein."
    )
