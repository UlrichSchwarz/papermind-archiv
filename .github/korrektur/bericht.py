"""Collect the result as a check run. The local agent verifies everything again."""

import hashlib
import json
import os
import sys
from pathlib import Path

folder = Path(sys.argv[1])
env = os.environ
patch = folder / "korrektur.patch"
raw = patch.read_bytes() if patch.exists() else b""
text = raw.decode("utf-8", "replace")
note = folder / "kurz.md"
fits = len(raw) <= 55000 and text.encode() == raw
result = {
    "id": env["KENNUNG"],
    "lauf": env["GITHUB_RUN_ID"],
    "probe": env["PROBE"] == "true",
    "korrektur": env["KORREKTUR"],
    "tests": env["TESTS"],
    "pruefung": env["PRUEFUNG"],
    "urteil": env["URTEIL"][:12000],
    "antwort": note.read_text(errors="replace")[:6000] if note.exists() else "",
    "sha256": hashlib.sha256(raw).hexdigest(),
    "passt": fits,
}
output = {"title": "Korrektur " + env["KENNUNG"], "summary": json.dumps(result, ensure_ascii=False)}
if raw and fits:
    output["text"] = text
print(
    json.dumps(
        {
            "name": "Papermind-Korrektur",
            "head_sha": env["GITHUB_SHA"],
            "external_id": env["GITHUB_RUN_ID"],
            "status": "completed",
            "conclusion": "neutral",
            "output": output,
        }
    )
)
