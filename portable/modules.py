"""Fetch only locked browser modules during installation. No runtime network requests."""

import base64
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parent
cache = root / "packages"
cache.mkdir(exist_ok=True)
for name, (version, proof) in json.loads((root / "modules.json").read_text()).items():
    filename = name.split("/")[-1] + "-" + version + ".tgz"
    item = cache / filename
    if not item.exists() and "--offline" not in sys.argv:
        url = "https://registry.npmjs.org/" + name + "/-/" + filename
        with urllib.request.urlopen(url, timeout=60) as response:
            payload = response.read(16000000)
    else:
        payload = item.read_bytes()
    if hashlib.sha512(payload).digest() != base64.b64decode(proof):
        raise SystemExit("Bibliothek konnte nicht geprüft werden.")
    if not item.exists():
        item.write_bytes(payload)
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as tar:
        for entry in tar:
            path = Path(entry.name)
            if not entry.isfile() or path.suffix != ".js" and path.name != "LICENSE":
                continue
            if path.parts[0] != "package" or ".." in path.parts:
                raise SystemExit(1)
            dest = root / "vendor" / name / Path(*path.parts[1:])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(tar.extractfile(entry).read())
