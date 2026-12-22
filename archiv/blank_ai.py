"""Local scanner review. Only confirmed pages may be removed."""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

from .isolation import sandbox

KEY = Path.home() / ".config" / "papermind" / "blank-review"
LABELS = ("blank", "edge", "bleed", "content", "uncertain")


def read_file(p, limit):
    if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > limit:
        raise ValueError("Ungültige Prüfdatei")
    return p.read_bytes()


def classify(images):
    if not os.environ.get("PAPERMIND_BLANK_SSH") or os.environ["PAPERMIND_BLANK_SSH"].startswith("-"):
        raise ValueError("Keine lokale Bildprüfung konfiguriert")
    command = [
        "/usr/bin/ssh",
        "-F",
        "/dev/null",
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "UserKnownHostsFile=" + str(KEY / "known_hosts"),
        "-i",
        str(KEY / "key"),
        os.environ["PAPERMIND_BLANK_SSH"],
        "blank",
    ]
    data = b"".join(
        json.dumps({"id": n, "img": base64.b64encode(read_file(p, 2_000_000)).decode()}).encode()
        + b"\n"
        for n, p in images
    )
    r = subprocess.run(
        command,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=140,
    )
    replies = [json.loads(line) for line in r.stdout.splitlines()]
    if len(replies) != len(images):
        raise ValueError("Unvollständige Prüfung")
    accepted = []
    for (n, _), answer in zip(images, replies, strict=True):
        if (
            not isinstance(answer, dict)
            or set(answer) != {"id", "label"}
            or type(answer["id"]) is not int
            or answer["id"] != n
            or answer["label"] not in LABELS
        ):
            raise ValueError("Ungültige Antwort")
        if answer["label"] in ("blank", "edge"):
            accepted.append(n)
    return accepted


def review(work, src, heartbeat):
    """Leave the original OCR result intact for every fallback."""
    fallback = "KI-Prüfung nicht abgeschlossen. Alle Seiten behalten."
    try:
        rows = json.loads(read_file(work / "pages.json", 64 * 1024**2))
        images = [
            (n, work / f"candidate-{n}.jpg")
            for n, row in enumerate(rows, 1)
            if not row["text"] and (work / f"candidate-{n}.jpg").exists()
        ]
        if not images:
            return work, ""
        if len(images) == len(rows):
            return work, "Alle Seiten möglicherweise leer. Vollständig behalten."
        approved = []
        for start in range(0, len(images), 5):
            heartbeat()
            approved.extend(classify(images[start : start + 5]))
        msg = f"KI-Mac · {len(images)} geprüft · {len(approved)} als leer bestätigt"
        if not approved:
            return work, msg
        heartbeat()
        dest = work / "filtered"
        dest.mkdir(mode=0o700)
        for p in (src, work / "ocr.pdf", work / "pages.json"):
            if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
                return work, fallback
            shutil.copyfile(p, dest / p.name)
        sandbox(dest, dest / src.name, decisions=approved)
        if json.loads(read_file(dest / "removed.json", 1500)) != approved:
            return work, fallback
        filtered = json.loads(read_file(dest / "pages.json", 64 * 1024**2))
        keep = [n for n in range(1, len(rows) + 1) if n not in approved]
        if len(filtered) != len(keep):
            return work, fallback
        for k, n in enumerate(keep, 1):
            if filtered[k - 1]["text"] != rows[n - 1]["text"]:
                return work, fallback
            old = work / f"{n}.jpg"
            if old.is_symlink() or not old.is_file() or old.stat().st_nlink != 1:
                return work, fallback
            with (dest / f"{k}.jpg").open("xb") as target, old.open("rb") as source:
                shutil.copyfileobj(source, target)
        return dest, msg
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):
        return work, fallback
