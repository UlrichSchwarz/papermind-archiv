import json
import threading
import time
from io import BytesIO

import pytest

from archiv import pause, processing


@pytest.fixture
def status(monkeypatch, tmp_path):
    path = tmp_path / "status.json"
    monkeypatch.setattr(pause, "STATUS", path)

    def write(state, age=0):
        entry = {"version": "0.28.0", "state": state, "at": int(time.time()) - age}
        path.write_text(json.dumps({"history": [entry]}))

    return write


def test_only_while_an_update_needs_it(status):
    assert not pause.updating()
    for state in pause.HOLDING:
        status(state)
        assert pause.updating()
    for state in ("preflight", "installed", "stopped", "rolled-back"):
        status(state)
        assert not pause.updating()
    status("waiting-idle", pause.LIMIT + 1)
    assert not pause.updating()
    pause.STATUS.write_text('{"history": []}')
    assert not pause.updating()


def test_queue_waits_and_goes_on(status, store):
    doc = store.ingest(BytesIO(b"Ein Beleg"), "a.txt")[0]
    status("waiting-idle")
    stop = threading.Event()
    thread = threading.Thread(target=processing.worker, args=(store, stop), daemon=True)
    thread.start()
    try:
        time.sleep(1.5)
        assert store.detail(doc)["job"] == "queued"
        status("stopped")
        end = time.monotonic() + 20
        while store.detail(doc)["job"] != "done" and time.monotonic() < end:
            time.sleep(0.1)
        assert store.detail(doc)["job"] == "done"
    finally:
        stop.set()
        thread.join(5)
