"""Offline smoke test for the installed platform, using an empty temporary archive."""

import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path.cwd()))

from archiv import update_review as review
from archiv.core import Archive
from archiv.web import make_app, set_password


def smoke(profile, folder):
    home = folder / "data"
    source = folder / "reports"
    source.mkdir()
    os.environ["PAPERMIND_REVIEW_DIR"] = str(source)
    os.environ["PAPERMIND_UPDATE_CHECK"] = "aus"
    store = Archive(home)
    password = secrets.token_urlsafe(24)
    set_password(store, password)
    with TestClient(make_app(store, False)) as client:
        page = client.post("/login", data={"username": "archiv", "password": password})
        client.headers["X-CSRF"] = re.search('name="csrf" content="([^"]+)"', page.text)[1]
        url = "/api/security/update-review"
        payload = {"profile": profile, "clock": "00:00", "zone": "Europe/Paris"}
        assert client.put(url, json=payload).status_code == 200
        assert client.get("/sicherheit").context["daily_patches"]["state"] == "unknown"
        item = {
            "at": int(time.time()),
            "state": "ok",
            "codes": [],
            "security": 0,
            "other": 0,
            "installed": 0,
        }
        for key in review.PROFILES[profile]:
            (source / (key + ".json")).write_text(json.dumps(item))
        stop = threading.Event()
        thread = threading.Thread(target=review.run, args=(home, stop), daemon=True)
        thread.start()
        try:
            for _ in range(50):
                page = client.get("/sicherheit")
                if page.context["daily_patches"]["state"] == "ok":
                    break
                time.sleep(0.1)
            assert page.context["daily_patches"]["state"] == "ok"
            assert page.text.count('id="daily-patches"') == 1
            assert len(page.context["daily_patches"]["parts"]) == len(review.PROFILES[profile])
            (source / "host.json").unlink()
            assert client.get("/sicherheit").context["daily_patches"]["state"] == "unknown"
        finally:
            stop.set()
            thread.join(2)
        assert not thread.is_alive()
        assert client.put(url, json={"profile": "off"}).is_success
    print(profile, "OK")


if __name__ == "__main__":
    for kind in sys.argv[1:] or ["docker"]:
        with tempfile.TemporaryDirectory() as work:
            smoke(kind, Path(work))
