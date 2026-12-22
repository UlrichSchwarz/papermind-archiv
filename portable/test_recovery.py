import io
import secrets
import tarfile
from pathlib import Path

import pyrage
import pytest

import papermind as app
from archiv.transfer import backup, keygen


def test_recovery(tmp_path):
    try:
        app.age_tool("age-keygen")
        app.age_tool()
    except RuntimeError:
        pytest.skip("age fehlt")
    identity = tmp_path / app.KEYS[0]
    recipient = keygen(identity)
    legacy = pyrage.x25519.Identity.generate()
    (tmp_path / app.KEYS[2]).write_text(str(legacy))
    phrase = secrets.token_urlsafe(32)
    kit = tmp_path / "package.age"
    assert app.export_keys(tmp_path, kit, phrase) == 2
    assert kit.stat().st_mode & 0o777 == 0o600
    with pytest.raises(pyrage.DecryptError):
        app.read_package(kit, phrase + "x")
    with pytest.raises(pyrage.DecryptError):
        app.unlock(kit.read_bytes()[:-1], phrase)
    keys = app.read_package(kit, phrase)
    app.extract_keys(keys, tmp_path / "copy")
    assert (tmp_path / "copy" / app.KEYS[0]).read_bytes() == identity.read_bytes()
    source = tmp_path / "source"
    app.create(source, secrets.token_urlsafe(24))
    for n, r in enumerate((recipient, str(legacy.to_public()))):
        archive = tmp_path / f"{n}.age"
        backup(app.Archive(source), archive, r)
        target = tmp_path / f"restored{n}"
        proof = Path(str(archive) + ".sha256")
        proof.write_text("invalid")
        with pytest.raises(ValueError):
            app.restore(keys, archive, target)
        assert not target.exists()
        proof.write_text(app.checksum(archive))
        assert app.restore(keys, archive, target) == 0
        with pytest.raises(ValueError):
            app.restore(keys, archive, target)


def test_no_escape(tmp_path):
    for name in ("originale/../../outside", "other", "originale/link"):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name)
            if name.endswith("link"):
                info.type = tarfile.SYMTYPE
                info.linkname = "../../outside"
            tar.addfile(info)
        buf.seek(0)
        with pytest.raises(ValueError):
            app.receive(buf, tmp_path / "data")
        assert not list(tmp_path.iterdir())


def test_report(tmp_path):
    import json
    import time

    from archiv.dashboard import operations

    source = tmp_path / "report"
    kit = {"checked": int(time.time()), "tested": 0, "count": 7}
    source.write_text(
        json.dumps({"at": kit["checked"], "keykit": dict(kit, ignored="private"), "history": []})
    )
    assert operations(app.Archive(tmp_path / "empty"), source)["host"]["keykit"] == kit
