"""Public verification only. The signing key never enters the container."""

import hashlib
import json
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import hybrid
from .core import checksum, event

ROOT = Path("/var/lib/archiv-seal")
ERRORS = (ValueError, TypeError, KeyError, OSError, InvalidSignature)


def verified(name):
    key = Ed25519PublicKey.from_public_bytes((ROOT / "public").read_bytes())
    raw = (ROOT / (name + ".v2")).read_bytes()
    body = hybrid.verify(key, ROOT / "ml65.pub", name, raw)
    return json.loads(body), hashlib.sha256(raw).hexdigest()


KEEP = "Lösche und ändere vorerst nichts im Archiv. Die vorhandenen Sicherungen aufbewahren."
CHANGED = {
    "title": "Archiv weicht vom gesicherten Stand ab",
    "what": "Mindestens ein bereits gesicherter Eintrag fehlt oder wurde verändert.",
    "step": KEEP + " Lass die Abweichung mit der letzten Sicherung vergleichen.",
}
HELP = {
    "document": {
        "title": "Dokument beschädigt oder verändert",
        "what": "Bei der Prüfung eines Dokuments fehlte eine Datei oder sie passte nicht mehr zum gesicherten Stand.",
        "step": KEEP + " Lass das betroffene Dokument mit der letzten Sicherung vergleichen.",
    },
    "docs": CHANGED,
    "files": CHANGED,
    "chain": CHANGED,
    "database": {
        "title": "Archiv nicht vollständig geprüft",
        "what": "Papermind konnte die Dateien oder das Verzeichnis des Archivs nicht vollständig lesen. Ob etwas beschädigt ist, steht noch nicht fest.",
        "step": KEEP
        + " Verschwindet der Hinweis nicht innerhalb von 15 Minuten, muss die Ursache geprüft werden.",
    },
    "vault": {
        "title": "Zweitkopie der Originale prüfen",
        "what": "Die geschützte Zweitkopie der Originale auf TrueNAS war nicht erreichbar oder passte nicht zum Archiv.",
        "step": "Prüfe, ob TrueNAS eingeschaltet und im Netzwerk erreichbar ist. Lösche dort nichts.",
    },
    "mount": {
        "title": "TrueNAS nicht erreichbar",
        "what": "Papermind erreicht den Speicher mit der Zweitkopie der Originale gerade nicht.",
        "step": "Prüfe, ob TrueNAS eingeschaltet und im Netzwerk erreichbar ist. Danach prüft Papermind von selbst erneut.",
    },
    "lock": {
        "title": "Bestätigung von TrueNAS fehlt",
        "what": "TrueNAS hat seit mindestens 20 Minuten keinen aktuellen Stand des Archivs bestätigt. Hinweise auf fehlende oder veränderte Dokumente gab es bei dieser Prüfung nicht.",
        "step": "Prüfe, ob TrueNAS läuft und im Netzwerk erreichbar ist. Bleibt der Hinweis länger als 30 Minuten bestehen, muss der Schutzdienst auf TrueNAS geprüft werden.",
    },
    "stale": {
        "title": "Sicherheitsprüfung überfällig",
        "what": "Es gibt seit einiger Zeit kein neues Prüfergebnis. Das bedeutet nicht, dass Dokumente beschädigt sind.",
        "step": "Prüfe, ob der Server und TrueNAS laufen. Danach prüft Papermind von selbst erneut.",
    },
    "invalid": {
        "title": "Prüfergebnis nicht bestätigt",
        "what": "Papermind konnte den letzten Prüfbericht nicht lesen oder seine Echtheit nicht bestätigen. Ob die Dokumente in Ordnung sind, ist deshalb gerade offen.",
        "step": KEEP + " Lass den Prüfdienst und seine Schlüssel kontrollieren.",
    },
    "service": {
        "title": "Sicherheitsprüfung abgebrochen",
        "what": "Die Prüfung konnte nicht zu Ende laufen. Ob etwas beschädigt ist, steht dadurch nicht fest.",
        "step": KEEP
        + " Verschwindet der Hinweis nicht innerhalb von 15 Minuten, muss der Prüfdienst kontrolliert werden.",
    },
}


def explain(state, report=None, *, document=False, lost=False):
    """Plain language for the user. The most serious cause wins over later ones."""
    if state in ("stale", "invalid"):
        return HELP[state]
    if state != "alarm":
        return None
    if document:
        return HELP["document"]
    if lost:
        return HELP["docs"]
    report = report or {}
    full = report.get("last_full") or {}
    if full and not full.get("ok"):
        item = HELP.get(full.get("reason"), HELP["service"])
        return {**item, "what": "Aus der letzten nächtlichen Prüfung · " + item["what"]}
    return HELP.get(report.get("reason"), HELP["service"])


def status(store):
    if not ROOT.exists():
        return {"state": "unconfigured"}
    try:
        r, _ = verified("status")
        if r["ok"] and verified("manifest")[1] != r["seal"]:
            return {"state": "invalid", "help": explain("invalid")}
        full = r["last_full"]
        now = time.time()
        state = "ok"
        if not r["ok"] or (full and not full["ok"]):
            state = "alarm"
        elif not full or not -60 <= now - r["end"] <= 1500 or not -60 <= now - full["end"] <= 97200:
            state = "stale"
        elif not r.get("anchored"):
            state = "pending"
        document = lost = False
        with store.connect() as db:
            total = db.execute("select count(*) from documents").fetchone()[0]
            # What moved to the vault left the archive on purpose.
            moved = db.execute("select count(*) from erased").fetchone()[0]
            count = db.execute("select count(*) from events").fetchone()[0]
            if db.execute(
                "SELECT 1 FROM events WHERE action='Integritätsalarm' AND at>=datetime(?, 'unixepoch') LIMIT 1",
                ((full or {}).get("at", 0),),
            ).fetchone():
                state = "alarm"
                document = True
        if state == "ok" and (total + moved != r["count"] or count != r["events"]):
            lost = total + moved < r["count"] or count < r["events"]
            state = "alarm" if lost else "pending"
        return {
            **r,
            "state": state,
            "total": total,
            "dual_verified": bool(r["ok"]),
            "help": explain(state, r, document=document, lost=lost),
        }
    except ERRORS:
        return {"state": "invalid", "help": explain("invalid")}


def verify_document(store, doc):
    with store.connect() as db:
        docrow = db.execute("select sha from documents where id=?", (doc,)).fetchone()
        if not docrow:
            raise LookupError
        entries = db.execute(
            "SELECT role,version,path,sha FROM files WHERE doc=?", (doc,)
        ).fetchall()
    try:
        signed, seal = verified("manifest")
        report, _ = verified("status")
    except ERRORS:
        return {"state": "invalid", "help": explain("invalid")}
    prefix = f"{doc}/"
    expected = {k: v for k, v in signed["files"].items() if k.startswith(prefix)}
    found = {}
    damaged = 0
    for role, version, path, sha in entries:
        found[f"{prefix}{version}/{role}"] = sha
        p = store.home / path
        try:
            if not (
                p.is_relative_to(store.home)
                and p.resolve() == p
                and p.is_file()
                and checksum(p) == sha
            ):
                damaged += 1
        except OSError:
            damaged += 1
    original = found.get(prefix + "0/original")
    if (
        original != docrow[0]
        or signed["docs"].get(str(doc), original) != original
        or any(found.get(k) != h for k, h in expected.items())
    ):
        damaged += 1
    if damaged:
        with store.connect(True) as db:
            event(db, doc, "Integritätsalarm", "Datei oder Prüfsumme abweichend")
        state = "alarm"
    elif not report.get("ok"):
        state = "alarm"
    elif (
        not expected
        or found != expected
        or str(doc) not in signed["docs"]
        or seal != report.get("seal")
    ):
        state = "pending"
    elif not -60 <= time.time() - report["end"] <= 1500:
        state = "stale"
    else:
        state = "ok"
    help_text = explain(state, report, document=bool(damaged))
    if state == "alarm" and not damaged:
        help_text = {
            "title": "Dieses Dokument ist unverändert",
            "what": "Seine Dateien passen zum gespeicherten Stand. Die Prüfung des gesamten Archivs meldet aber ein Problem.",
            "step": "Die Erklärung dazu steht im Dashboard unter Sicherheit.",
        }
    return {
        "state": state,
        "help": help_text,
        "files": len(entries),
        "damaged": damaged,
        "dual_verified": state == "ok",
    }
