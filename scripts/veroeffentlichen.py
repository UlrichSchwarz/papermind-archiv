"""Publish the version of this commit on GitHub, unless it has already been published.

Runs in GitHub Actions after the tests on main. The text comes from the notes in the dashboard.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def notes(version):
    script = (ROOT / "archiv/static/archive.js").read_text()
    found = re.search(rf'^  "{re.escape(version)}":("(?:[^"\\]|\\.)*")', script, re.MULTILINE)
    if not found:
        sys.exit(f"In archive.js fehlt der Text zu Version {version}.")
    return json.loads(found[1])


def gh(*args, **options):
    return subprocess.run(["gh", *args], text=True, capture_output=True, check=False, **options)


def main():
    version = (ROOT / "archiv/templates/version.html").read_text().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit("Unerwartete Versionsnummer.")
    repo, sha, tag = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"], "v" + version
    refs = gh("api", f"repos/{repo}/git/matching-refs/tags/{tag}")
    if refs.returncode:
        sys.exit(refs.stderr)
    if f"refs/tags/{tag}" in [r["ref"] for r in json.loads(refs.stdout)]:
        raw = "Accept: application/vnd.github.raw"
        path = f"repos/{repo}/contents/archiv/templates/version.html?ref={tag}"
        there = gh("api", "-H", raw, path)
        if there.returncode or there.stdout.strip() != version:
            sys.exit(
                f"{tag} gibt es schon, enthält aber eine andere Version. "
                "Die Versionsnummer erhöhen oder das Release samt Tag löschen."
            )
        print(f"{tag} ist schon veröffentlicht.")
        return
    made = gh(
        "release", "create", tag, "--repo", repo, "--target", sha,
        "--title", f"Papermind {version}", "--notes-file", "-", input=notes(version),
    )  # fmt: skip
    if made.returncode:
        sys.exit(made.stderr)
    print(made.stdout.strip())


if __name__ == "__main__":
    main()
