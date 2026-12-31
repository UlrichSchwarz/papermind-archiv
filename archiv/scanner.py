"""One-shot polling. No recursive traversal and no source removal in copy mode."""

import contextlib
import fcntl
import os
import sqlite3
import tempfile
import time
from pathlib import Path

from .contracts import FileSize
from .core import checksum, event
from .isolation import sandbox


def identity(path):
    st = path.lstat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


# Files the built-in inbox could not take, by data folder. See inbox.py.
PROBLEMS = {}


def scan(store, directory, *, consume=False, test_directory=False, inbox=None):
    """The built-in inbox decides itself when a file is ready, and it remembers failures."""
    source = Path(directory).absolute()
    if (
        source.is_symlink()
        or not source.is_dir()
        or (not test_directory and not inbox and not source.is_mount())
    ):
        raise RuntimeError("Scannereingang ist nicht eingehängt.")
    if test_directory and not source.resolve().is_relative_to(store.home / "testeingang"):
        raise ValueError("Für Tests nur den separaten Testeingang im Datenverzeichnis verwenden.")
    results = []
    limit = store.limit()
    with (store.home / "scanner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in source.iterdir():
            if path.is_symlink() or path.suffix.lower() != ".pdf" or not path.is_file():
                continue
            # Names from old devices are not always UTF-8, and the database takes nothing else.
            label = Path(os.fsencode(path).decode("utf-8", "replace"))
            try:
                before = identity(path)
                if inbox:
                    if not inbox.ready(path, before):
                        continue
                elif time.time() - before[3] / 1e9 < 180:
                    continue
                limit.check(before[2])
                with tempfile.TemporaryDirectory(dir=store.home / "tmp") as work:
                    local = Path(work) / "scan.pdf"
                    with (
                        os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f,
                        local.open("xb") as temp,
                    ):
                        while block := f.read(1024**2):
                            limit.check(temp.tell() + len(block))
                            temp.write(block)
                    sha = checksum(local)
                    if before != identity(path) or sha != checksum(path):
                        raise ValueError("Datei hat sich verändert.")
                    with store.connect() as db:
                        imported = db.execute(
                            "SELECT doc FROM imports WHERE source=? AND sha=? AND doc IS NOT NULL LIMIT 1",
                            (str(label), sha),
                        ).fetchone()
                    if imported and not consume:
                        continue
                    sandbox(Path(work), local, check=True)
                    if local.is_symlink() or not local.is_file():
                        raise ValueError("Datei hat sich verändert.")
                    with local.open("rb") as f:
                        doc, status = store.ingest(
                            f, label.name, str(label), expected=sha, modified=before[3] / 1e9
                        )
                    if consume:
                        with store.connect() as db:
                            if checksum(store.original(db, doc)) != sha:
                                raise ValueError("Original nicht bestätigt.")
                        if (
                            before != identity(path)
                            or sha != checksum(path)
                            or before != identity(path)
                        ):
                            raise ValueError("Quelle hat sich verändert. Kein Entfernen.")
                        path.unlink()
                        with store.connect(True) as db:
                            event(db, doc, "Scanner quittiert")
                    results.append((doc, status))
            except (OSError, ValueError, RuntimeError) as exc:
                msg = (
                    str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__
                )
                results.append((None, msg))
                if inbox:
                    inbox.failed(path, msg)
                    continue
                with store.connect(True) as db:
                    previous = db.execute(
                        "SELECT status FROM imports WHERE source=? ORDER BY id DESC LIMIT 1",
                        (str(label),),
                    ).fetchone()
                    if not previous or previous[0] != msg:
                        db.execute(
                            "INSERT INTO imports(source,status) VALUES (?,?)", (str(label), msg)
                        )
    return results


def valid_folder(value):
    if not isinstance(value, str) or len(value) > 400:
        return False
    return value == "" or all(
        part
        and part == part.strip()
        and not part.startswith(".")
        and not any(ord(c) < 32 or c in '\\:*?"<>|' for c in part)
        and len(part.encode()) <= 255
        for part in value.split("/")
    )


def scanner_control(home, *, status=None, request=None):
    """Exchange only folder settings with the local distributor, outside the archive DB."""
    import json
    import secrets

    path = Path(home) / "scanner-control.json"
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else {}
        now = int(time.time())
        if status is not None:
            data["status"] = {**status, "at": now}
            if status["receipt"] == data.get("pending", {}).get("id"):
                data.pop("pending", None)
        if request is not None:
            last = data.get("status", {})
            if not 0 <= now - last.get("at", 0) <= 180:
                raise ValueError("Scannerverteiler nicht erreichbar. Bitte Verbindung prüfen.")
            if data.get("pending") and data["pending"]["expires"] >= now:
                raise ValueError("Ein Auftrag läuft bereits. Bitte kurz warten.")
            if not valid_folder(request.folder) or request.root not in last["roots"]:
                raise ValueError("Nur vorhandene Unterordner innerhalb der Freigabe angeben.")
            if request.revision != last["revision"]:
                raise ValueError("Der Eingang wurde geändert. Bitte neu laden.")
            if request.apply and not (
                last.get("result") == "checked"
                and last["receipt"] == request.check
                and last["target"] == [request.root, request.folder]
                and last["until"] >= now
            ):
                raise ValueError("Bitte den gewünschten Ordner erneut prüfen.")
            data["pending"] = {
                **request.model_dump(),
                "id": secrets.token_hex(16),
                "expires": now + 120,
            }
        if status is not None or request is not None:
            with tempfile.NamedTemporaryFile(dir=home, delete=False) as out:
                out.write(json.dumps(data).encode())
                out.flush()
                os.fsync(out.fileno())
            os.replace(out.name, path)
        return data


def scanner_bridge():
    import json
    import sys

    home = Path(os.environ["ARCHIV_HOME"])
    message = json.load(sys.stdin)
    # A distributor that can adjust its own limit says so. Older ones expect only the request.
    adjusts = message.pop("limits", False)
    pending = scanner_control(home, status=message).get("pending")
    if adjusts:
        with contextlib.closing(sqlite3.connect(home / "archiv.sqlite", timeout=5)) as db:
            pending = {"pending": pending, "limit": FileSize.load(db).bytes}
    print(json.dumps(pending))


EMPTY = "Die Datei hat keinen Inhalt. Wahrscheinlich wurde der Scan abgebrochen. Scanne das Dokument noch einmal."
LARGE = "Papermind nimmt gerade Dateien bis {limit} MB an. Erhöhe das Limit unter Einstellungen → Dateigröße, oder scanne in mehreren Teilen oder mit geringerer Auflösung."
OTHER = ("Nicht übernommen", "Der Scannerverteiler konnte diese Datei nicht übernehmen.")

WAITING = {
    "password": (
        "Passwortgeschütztes PDF",
        "Papermind kann diese PDF nicht öffnen, weil sie mit einem Passwort gesperrt ist. Speichere sie ohne Passwort und lege die neue Datei in den Scannerordner.",
    ),
    "pages": (
        "Mehr als 200 Seiten oder leer",
        "Papermind nimmt PDFs mit 1 bis 200 Seiten an. Teile die Datei auf und lege die Teile in den Scannerordner.",
    ),
    "empty": ("Leere Datei", EMPTY),
    "large": ("Datei zu groß", LARGE),
    # Sent by a distributor with a fixed limit of its own.
    "size": (
        "Leer oder größer als 100 MB",
        "Die Datei ist leer oder größer als 100 MB. Dein Scannerverteiler prüft die Größe noch selbst, das Limit in den Einstellungen gilt für ihn erst nach einer Aktualisierung.",
    ),
    "damaged": (
        "PDF beschädigt",
        "Teile dieser PDF lassen sich nicht lesen. Scanne das Dokument noch einmal, wenn du es noch hast.",
    ),
    "incomplete": (
        "PDF unvollständig",
        "Diese PDF hört mittendrin auf. Wahrscheinlich wurde der Scan unterbrochen. Scanne das Dokument noch einmal.",
    ),
    "server": (
        "Übernahme fehlgeschlagen",
        "Papermind konnte diese Datei seit mindestens 15 Minuten nicht übernehmen. Das liegt nicht an der Datei. Lass sie im Scannerordner liegen und prüfe, ob TrueNAS läuft.",
    ),
}


def distributor(home):
    """True once a separate distributor has reported. Then the built-in inbox stays off."""
    import json

    try:
        return "status" in json.loads((Path(home) / "scanner-control.json").read_bytes())
    except FileNotFoundError:
        return False


def waiting_scans(home, limit):
    """Files still in the scanner folder. Shown only to the owner, never stored in the archive."""
    import json

    if found := PROBLEMS.get(Path(home).resolve()):
        return found
    try:
        rows = json.loads((Path(home) / "scanner-control.json").read_bytes())["status"]["waiting"]
        found = [(Path(row["name"]).name[:240], WAITING.get(row["reason"], OTHER)) for row in rows]
        return [
            {
                "name": name,
                "reason": "Scannereingang · " + reason,
                "help": text.replace("{limit}", str(limit.megabytes))
                + " Die Datei liegt weiterhin im Scannerordner.",
            }
            for name, (reason, text) in found[:20]
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return []
