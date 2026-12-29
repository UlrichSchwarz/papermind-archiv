"""Search for a new version inside a Docker container, where nobody can install it for the owner.

With install.sh a separate service searches and installs. A container cannot replace itself, so
it only looks at GitHub with the same rules and the dashboard shows the commands for the host.
"""

import os
import threading
import time
from pathlib import Path

DAY = 24 * 3600
HOUR = 3600


class Releases:
    def __init__(self, automatic=True):
        self.automatic = automatic
        self.installed = (Path(__file__).parent / "templates/version.html").read_text().strip()
        self.latest = ""
        self.checked = 0
        self.error = ""
        self.pending = ""
        self.tried = None
        self.running = False
        self.lock = threading.Lock()

    def search(self):
        """Start one search in the background. GitHub may take a while to answer."""
        with self.lock:
            if self.running:
                return
            self.running = True
            self.tried = time.monotonic()
        threading.Thread(target=self._search, daemon=True).start()

    def _search(self):
        from portable.update import Pending, Stop, newest

        latest, error, pending = "", "", ""
        try:
            found = newest(self.installed)
            latest = found[0] if found else self.installed
        except Pending as e:
            latest, pending = self.installed, str(e)
        except Stop as e:
            error = str(e)
        except Exception:  # noqa: BLE001
            error = "Unerwarteter Fehler bei der Suche nach einer neuen Version."
        with self.lock:
            self.running = False
            self.error = error
            if latest:
                self.latest = latest
                self.pending = pending
                self.checked = int(time.time())

    def report(self):
        """Same fields as the report of the update service. Searches at most once a day."""
        wait = HOUR if self.error else DAY
        if self.automatic and (self.tried is None or time.monotonic() - self.tried > wait):
            self.search()
        with self.lock:
            return {
                "docker": True,
                "installed": self.installed,
                "latest": self.latest,
                "checked": self.checked,
                "error": self.error,
                "pending": self.pending,
                "kept": [],
                "history": [],
                "requested": self.running,
            }


# The Dockerfile sets the first variable, the owner may set the second one in .env.
container = (
    Releases(os.environ.get("PAPERMIND_UPDATE_CHECK", "").lower() not in ("aus", "off", "0"))
    if os.environ.get("PAPERMIND_DOCKER")
    else None
)
