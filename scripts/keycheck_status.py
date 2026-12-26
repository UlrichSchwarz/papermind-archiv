"""Persist the result of an external key backup check for the Papermind dashboard."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path


def report(path):
    """Return only dashboard fields. Reading never renews a confirmation."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(1025)
        if len(raw) > 1024:
            raise ValueError
        record = json.loads(raw)
        checked, failed = record["checked"], record["failed"]
        if type(checked) is not int or not 0 <= checked <= time.time() or type(failed) is not bool:
            raise ValueError
    except FileNotFoundError:
        return {"keys_error": False}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {"keys_error": True}
    result = {"keys_error": failed}
    if checked:
        result["keycheck"] = checked
    return result


def record_result(path, verified):
    checked = int(time.time()) if verified else report(path).get("keycheck", 0)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        try:
            json.dump({"checked": checked, "failed": not verified}, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verified", "stopped", "report"))
    parser.add_argument("path", type=Path, help="Persistent state file in a private directory")
    args = parser.parse_args()
    if args.action == "report":
        print(json.dumps(report(args.path)))
    elif args.action == "verified":
        # ExecStartPost runs only after every check of the oneshot service succeeded.
        record_result(args.path, True)
    elif os.environ.get("SERVICE_RESULT") != "success":
        # ExecStopPost also runs after a failed start. Never count a stop as success.
        record_result(args.path, False)


if __name__ == "__main__":
    main()
