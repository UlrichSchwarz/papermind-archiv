"""Publish an existing update job's validated result locally. Does not run an updater."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("target", choices=("host", "guest", "container"))
    parser.add_argument("outcome", choices=("checked", "failed", "blocked", "busy", "incomplete"))
    for name in ("security", "other", "installed"):
        parser.add_argument("--" + name, type=int)
    for name in ("reboot", "restart", "held"):
        parser.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    checked = args.outcome == "checked"
    if checked and None in (args.security, args.other):
        parser.error("Both update counts are required after a completed check")
    counts = {k: getattr(args, k) or 0 for k in ("security", "other", "installed")}
    if any(not 0 <= v < 100000 for v in counts.values()):
        parser.error("Invalid count")
    codes = [] if checked else [args.outcome]
    if args.security or args.other:
        codes.append("packages")
    codes.extend(name for name in ("reboot", "restart", "held") if getattr(args, name))
    state = "review" if codes else "ok"
    if not checked:
        state = "unknown" if args.outcome == "busy" else "action"
    data = {"state": state, "codes": codes, "at": int(time.time()), **counts}
    path = args.directory / (args.target + ".json")
    if args.directory.is_symlink() or args.directory.stat().st_mode & 0o002:
        parser.error("Use a protected directory")
    with tempfile.NamedTemporaryFile(dir=args.directory, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(json.dumps(data).encode())
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), 0o640)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
