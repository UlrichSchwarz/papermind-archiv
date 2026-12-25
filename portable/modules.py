"""Fetch only locked browser modules during installation. No runtime network requests."""

import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

REGISTRY = "https://registry.npmjs.org/"
MAX_PACKAGE = 16_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The registry serves the pinned tarballs directly. Never follow a Location.
        return None


def package_path(root, relative):
    """Keep package reads and writes inside the private installation directory."""
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Ungültiger Paketpfad.")
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Symlink im Paketpfad.")
    return path


def unpack(root, name, payload):
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as tar:
        for entry in tar:
            path = Path(entry.name)
            if not entry.isfile() or path.suffix != ".js" and path.name != "LICENSE":
                continue
            if len(path.parts) < 2 or path.parts[0] != "package":
                raise ValueError("Ungültige Paketstruktur.")
            dest = package_path(root, Path("vendor") / name / Path(*path.parts[1:]))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(tar.extractfile(entry).read())


def install(root, *, offline):
    packages = json.loads((root / "modules.json").read_text())
    for name, (version, proof) in packages.items():
        # These fields become both URL components and local path components.
        if not re.fullmatch(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", name):
            raise ValueError("Ungültiger Paketname.")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError("Ungültige Paketversion.")
        filename = name.split("/")[-1] + "-" + version + ".tgz"
        item = package_path(root, Path("packages") / filename)
        cached = item.exists()
        if offline or cached:
            with item.open("rb") as stream:
                payload = stream.read(MAX_PACKAGE + 1)
        else:
            url = REGISTRY + name + "/-/" + filename
            with urllib.request.build_opener(NoRedirect()).open(url, timeout=60) as response:
                payload = response.read(MAX_PACKAGE + 1)
        if len(payload) > MAX_PACKAGE or hashlib.sha512(payload).digest() != base64.b64decode(
            proof, validate=True
        ):
            raise SystemExit("Bibliothek konnte nicht geprüft werden.")
        if not cached:
            item.parent.mkdir(exist_ok=True)
            with item.open("xb") as stream:
                stream.write(payload)
        unpack(root, name, payload)


if __name__ == "__main__":
    install(Path(__file__).resolve().parent, offline="--offline" in sys.argv)
