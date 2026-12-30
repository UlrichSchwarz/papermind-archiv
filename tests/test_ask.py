import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_questions_use_the_own_window():
    scripts = [*ROOT.glob("archiv/static/*.js"), ROOT / "portable/setup.js"]
    for path in scripts:
        code = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(confirm|alert|prompt)\(", code), path.name
        # Without await every question would count as a yes.
        for line in code.splitlines():
            if re.search(r"(?<!function )(?<![\w./])(mayLeave|canLeave)\(", line):
                assert "await " in line, (path.name, line)
    for page in ("archiv/templates/index.html", "archiv/templates/portal.html"):
        assert "/static/ask.js" in (ROOT / page).read_text(encoding="utf-8")
    assert '"/ask.js"' in (ROOT / "portable/setup.html").read_text(encoding="utf-8")
