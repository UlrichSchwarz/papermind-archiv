"""While an update waits for its turn, the background work begins nothing new."""

import json
import time
from pathlib import Path

STATUS = Path("/var/lib/papermind-update/status.json")
# From the moment the new version is ready until it has proven itself.
HOLDING = ("waiting-idle", "backup", "installing")
# Longer than any of these steps takes. An update that was killed must not stop the work forever.
LIMIT = 20 * 60


def updating():
    """Written by the update program. Missing on every system without it."""
    try:
        last = json.loads(STATUS.read_bytes())["history"][0]
        return last["state"] in HOLDING and abs(time.time() - last["at"]) < LIMIT
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return False
