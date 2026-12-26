import json
import os
import subprocess
import sys
import time

import pytest

from archiv.dashboard import operations
from scripts import keycheck_status


def invoke(path, action, result="success"):
    return subprocess.check_output(
        [sys.executable, "-IB", keycheck_status.__file__, action, str(path)],
        env={**os.environ, "SERVICE_RESULT": result},
    )


def test_restart_and_failed_check(store, tmp_path):
    state = tmp_path / "keycheck"
    source = tmp_path / "operations.json"

    def dashboard():
        # A fresh collector process with no previous report or systemd timestamps.
        fields = json.loads(invoke(state, "report"))
        source.write_text(json.dumps({"at": int(time.time()), "history": [], **fields}))
        return operations(store, source, tmp_path)["host"]

    assert "keycheck" not in dashboard()
    invoke(state, "verified")
    checked = dashboard()["keycheck"]
    assert checked > 0 and state.stat().st_mode & 0o777 == 0o600
    invoke(state, "stopped")
    source.unlink()
    host = dashboard()
    assert host["keycheck"] == checked and not host["keys_error"]
    invoke(state, "stopped", "exit-code")
    host = dashboard()
    assert host["keys_error"] and host["keycheck"] == checked
    invoke(state, "verified")
    assert not dashboard()["keys_error"]


def test_no_success_from_stop_or_first_failure(tmp_path):
    state = tmp_path / "keycheck"
    invoke(state, "stopped")
    assert not state.exists()
    invoke(state, "stopped", "timeout")
    assert keycheck_status.report(state) == {"keys_error": True}


def test_reading_does_not_refresh_old_confirmation(tmp_path):
    state = tmp_path / "keycheck"
    old = int(time.time()) - 37 * 3600
    state.write_text(json.dumps({"checked": old, "failed": False, "extra": "ignored"}))
    assert json.loads(invoke(state, "report")) == {"keycheck": old, "keys_error": False}
    invoke(state, "stopped", "signal")
    assert json.loads(invoke(state, "report")) == {"keycheck": old, "keys_error": True}


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b"null",
        b'{"checked":true,"failed":false}',
        b'{"checked":-1,"failed":false}',
        b'{"checked":99999999999,"failed":false}',
        b'{"checked":1,"failed":0}',
        b'{"checked":1,"failed":false}' + b" " * 1024,
    ],
)
def test_invalid_record_never_confirms_success(tmp_path, raw):
    state = tmp_path / "keycheck"
    state.write_bytes(raw)
    assert keycheck_status.report(state) == {"keys_error": True}


def test_failed_replace_preserves_previous_status(tmp_path, monkeypatch):
    state = tmp_path / "keycheck"
    keycheck_status.record_result(state, True)
    before = state.read_bytes()

    def fail(*args):
        raise OSError()

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        keycheck_status.record_result(state, False)
    assert state.read_bytes() == before
    assert list(tmp_path.iterdir()) == [state]
