"""The built-in scanner folder. Collects new PDF files without a separate distributor."""

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from .core import event
from .scanner import PROBLEMS, distributor, scan

# Two looks must find the same file. The scanner may still be writing, and the clock of a
# network storage can be wrong, so only our own clock counts.
POLL = 60
SETTLE = 120
RETRY = 900
DAY = 24 * 3600
INSTALLED = "/var/lib/papermind-lxc/data/scannereingang"

MISSING = "Diesen Ordner gibt es nicht. Prüfe die Schreibweise und ob der Speicher erreichbar ist."
DENIED = (
    "Papermind darf diesen Ordner nicht lesen und ändern. Es braucht dort Schreibrechte, um "
    "übernommene Dateien zu entfernen. Die Anleitung zeigt, wie das geht."
)


def pdfs(folder):
    with os.scandir(folder) as entries:
        return sum(
            e.name.lower().endswith(".pdf") and e.is_file(follow_symlinks=False) for e in entries
        )


class Inbox:
    def __init__(self, store):
        self.store = store
        self.home = store.home.resolve()
        # Kept outside the database. A backup restored on another machine must not start to
        # empty the folder of the first one.
        self.config = self.home / "scanner-inbox.json"
        self.standard = Path(os.getenv("PAPERMIND_SCANS") or self.home / "scannereingang")
        self.files = {}
        self.current = {}
        self.state = {}
        self.wake = threading.Event()

    def chosen(self):
        try:
            return Path(json.loads(self.config.read_bytes())["path"])
        except FileNotFoundError:
            return None

    def inspect(self, value="", probe=True):
        """Return the folder and its number of PDF files, or say what is wrong with it."""
        if value:
            if not value.startswith("/") or any(ord(c) < 32 for c in value):
                raise ValueError("Bitte den ganzen Pfad angeben, zum Beispiel „/mnt/scans“.")
            folder = Path(value)
        else:
            folder = self.standard
            if folder.is_relative_to(self.home):
                folder.mkdir(mode=0o700, exist_ok=True)
        try:
            folder = folder.resolve(strict=True)
            if not folder.is_dir():
                raise ValueError("Das ist kein Ordner.")
            if folder != self.standard.resolve() and (
                folder.is_relative_to(self.home) or self.home.is_relative_to(folder)
            ):
                raise ValueError("Dort liegt das Archiv selbst. Bitte einen anderen Ordner wählen.")
            count = pdfs(folder)
            # Permissions alone say little on network storage and below read-only mounts.
            if probe or count:
                with tempfile.NamedTemporaryFile(dir=folder, prefix=".papermind-"):
                    pass
        except (FileNotFoundError, NotADirectoryError):
            raise ValueError(MISSING) from None
        except (OSError, RuntimeError):
            raise ValueError(DENIED) from None
        return folder, count

    def look(self):
        """Update the state shown in the settings. Returns the folder if it can be used."""
        chosen = self.chosen()
        try:
            # Writing every minute would keep the disks of a network storage awake.
            probe = not self.state.get("available")
            folder, count = self.inspect(str(chosen) if chosen else "", probe)
            self.state = {"available": True, "count": count, "error": ""}
            return folder
        except ValueError as exc:
            self.state = {"available": False, "count": 0, "error": str(exc)}
            return None

    def report(self):
        chosen = self.chosen()
        docker = bool(os.getenv("PAPERMIND_DOCKER"))
        return {
            "standard": str(self.standard),
            "path": str(chosen or self.standard),
            "custom": bool(chosen),
            "docker": docker,
            # The guide also describes the installation without Docker.
            "installed": INSTALLED if docker else str(self.standard),
            **self.state,
        }

    def choose(self, value, apply):
        if distributor(self.home):
            raise ValueError("Der Eingang wird vom Scannerverteiler gesteuert.")
        folder, count = self.inspect(value)
        if apply:
            if value and folder != self.standard.resolve():
                with tempfile.NamedTemporaryFile(dir=self.home, delete=False) as out:
                    out.write(json.dumps({"path": str(folder)}).encode())
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(out.name, self.config)
            else:
                self.config.unlink(missing_ok=True)
            with self.store.connect(True) as db:
                event(db, None, "Scannerordner geändert", str(folder), "Nutzer")
            self.state = {"available": True, "count": count, "error": ""}
            self.wake.set()
        return {"path": str(folder), "count": count}

    def ready(self, path, identity):
        """Called for every PDF file in the folder. Failed files are tried again less and less."""
        now = time.monotonic()
        entry = self.files.get(path)
        if not entry or entry["identity"] != identity:
            entry = {"identity": identity, "next": now + SETTLE, "wait": 0, "error": ""}
        self.current[path] = entry
        if now < entry["next"]:
            return False
        entry["wait"] = min(max(RETRY, entry["wait"] * 2), DAY)
        entry["next"] = now + entry["wait"]
        return True

    def limit_changed(self):
        """Files that were too large need not wait for their next turn."""
        for entry in list(self.files.values()):
            if entry["error"].startswith("Datei größer als"):
                entry.update(next=0, wait=0)
        self.wake.set()

    def failed(self, path, message):
        self.current[path]["error"] = message

    def poll(self):
        if distributor(self.home):
            PROBLEMS.pop(self.home, None)
            self.state = {}
            return []
        folder = self.look()
        self.current = {}
        results = []
        if folder:
            try:
                results = scan(self.store, folder, consume=True, inbox=self)
            except BlockingIOError:
                return []  # Another import holds the lock.
            except OSError:
                self.state = {"available": False, "count": 0, "error": MISSING}
        self.files = self.current
        problems = [
            {
                "name": os.fsencode(path.name).decode("utf-8", "replace")[:240],
                "reason": "Scannereingang · " + entry["error"],
            }
            for path, entry in self.files.items()
            if entry["error"] and path.exists()
        ]
        if self.chosen() and not self.state["available"]:
            text = "Scans werden gerade nicht abgeholt. " + self.state["error"]
            problems.insert(
                0,
                {
                    "name": "Scannerordner nicht erreichbar",
                    "reason": "Scannereingang · " + str(self.chosen()),
                    "help": text,
                },
            )
        PROBLEMS[self.home] = problems[:20]
        if any(doc for doc, _ in results):
            self.look()
        return results

    def run(self, stop):
        while not stop.is_set():
            self.wake.clear()
            try:
                self.poll()
            except Exception:
                logging.getLogger(__name__).exception("Scannereingang")
            self.wake.wait(POLL)
