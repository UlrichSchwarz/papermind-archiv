"""Version 2 detached signatures. Both signatures cover identical domain-separated bytes."""

import subprocess
import sys
import tempfile
from pathlib import Path

MAGIC = b"Archiv-2/Ed25519+ML-DSA-65\0"
ED_SIZE = 64
ML_SIZE = 3309
OFFSET = len(MAGIC) + ED_SIZE + ML_SIZE
OPENSSL = "/usr/bin/openssl" if sys.platform == "linux" else "openssl"


def _ml(key, message, signature=None):
    # OpenSSL requires a seekable input for one-shot signatures. Linux uses RAM only.
    with tempfile.TemporaryDirectory(dir="/dev/shm" if sys.platform == "linux" else None) as folder:
        root = Path(folder)
        (root / "in").write_bytes(message)
        cmd = [OPENSSL, "pkeyutl", "-rawin", "-in", root / "in", "-inkey", key]
        if signature is None:
            cmd += ["-sign"]
        else:
            (root / "sig").write_bytes(signature)
            cmd += ["-verify", "-pubin", "-sigfile", root / "sig"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=20, check=True)
        except subprocess.SubprocessError:
            raise ValueError("ML-DSA-65-Prüfung fehlgeschlagen") from None
        return r.stdout


def message(kind, body):
    if kind not in ("manifest", "status", "report", "ack", "history"):
        raise ValueError("Falscher Signaturzweck")
    return MAGIC + kind.encode("ascii") + b"\0" + body


def sign(ed, private, kind, body):
    data = message(kind, body)
    pq = _ml(private, data)
    if len(pq) != ML_SIZE:
        raise ValueError("Signaturformat")
    return MAGIC + ed.sign(data) + pq + body


def verify(ed, public, kind, envelope):
    if not envelope.startswith(MAGIC) or len(envelope) <= OFFSET:
        raise ValueError("Hybridsignatur erforderlich")
    body = envelope[OFFSET:]
    data = message(kind, body)
    ed.verify(envelope[len(MAGIC) : len(MAGIC) + ED_SIZE], data)
    _ml(public, data, envelope[len(MAGIC) + ED_SIZE : OFFSET])
    return body
