import importlib
import re
import tomllib
from pathlib import Path

from archiv.web import templates


def test_visible_version():
    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    packages = tomllib.loads((root / "uv.lock").read_text())["package"]
    assert [p["version"] for p in packages if p["name"] == "dokumentenarchiv"] == [version]
    for name in ("login", "index", "portal"):
        page = templates.env.get_template(name + ".html").render(
            admin=True, users=[], demo=False, blank_pages={}, file_size={}, look={}
        )
        assert f"v{version}" in page and "Testkopie" not in page
    assert "Installierte Papermind-Version" in templates.env.get_template("brand.html").render(
        demo=False
    )
    assert "Demo · v" in templates.env.get_template("brand.html").render(demo=True)


def test_server_scripts_match_application():
    """Server scripts are installed separately. Catch removed or renamed functions early."""
    folder = Path(__file__).resolve().parents[1] / "deploy"
    for path in folder.rglob("*.py"):
        found = re.findall(
            r"^\s*from archiv(?:\.(\w+))? import (\([^)]*\)|[^\n#]+)",
            path.read_text(),
            re.MULTILINE,
        )
        for module, names in found:
            source = importlib.import_module("archiv" + ("." + module if module else ""))
            for name in re.findall(r"(\w+)(?: as \w+)?\s*(?:,|$)", names.strip("()")):
                if module:
                    assert hasattr(source, name), f"{path.name} benötigt {module}.{name}"
                else:
                    importlib.import_module("archiv." + name)


def test_every_release_has_a_text():
    """The release on GitHub is made from it as soon as the version reaches main."""
    import runpy

    root = Path(__file__).resolve().parents[1]
    version = (root / "archiv/templates/version.html").read_text().strip()
    script = runpy.run_path(str(root / "scripts/veroeffentlichen.py"))
    assert len(script["notes"](version)) > 20
