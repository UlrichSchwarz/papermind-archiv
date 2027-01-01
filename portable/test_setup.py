import base64
import hashlib
import io
import json
import secrets
import tarfile
import urllib.error
import urllib.request
import urllib.response
from email.message import Message
from ipaddress import IPv4Address

import pytest
from fastapi.testclient import TestClient

import papermind as pm
from archiv import access
from archiv.web import ph
from portable import modules
from portable.setup import setup


def module_lock(root, name="@group/lib", version="1.2.3"):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        entry = tarfile.TarInfo("package/lib.js")
        entry.size = 2
        tar.addfile(entry, io.BytesIO(b"ok"))
    data = buffer.getvalue()
    proof = base64.b64encode(hashlib.sha512(data).digest()).decode()
    (root / "modules.json").write_text(json.dumps({name: [version, proof]}))
    return data


def test_module_redirect(tmp_path, monkeypatch):
    module_lock(tmp_path)
    calls = []

    def redirect(self, req):
        calls.append(req.full_url)
        assert len(calls) == 1
        headers = Message()
        headers["Location"] = "/other"
        res = urllib.response.addinfourl(io.BytesIO(), headers, req.full_url, 302)
        res.msg = "Found"
        return res

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", redirect)
    with pytest.raises(urllib.error.HTTPError) as err:
        modules.install(tmp_path, offline=False)
    assert err.value.code == 302
    assert calls == [modules.REGISTRY + "@group/lib/-/lib-1.2.3.tgz"]
    assert not (tmp_path / "packages").exists()
    assert not (tmp_path / "vendor").exists()


def test_module_integrity_and_offline(tmp_path, monkeypatch):
    payload = module_lock(tmp_path)
    calls = []

    def download(self, req):
        calls.append(req.full_url)
        res = urllib.response.addinfourl(io.BytesIO(payload), Message(), req.full_url, 200)
        res.msg = "OK"
        return res

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", download)
    with pytest.raises(FileNotFoundError):
        modules.install(tmp_path, offline=True)
    modules.install(tmp_path, offline=False)
    dest = tmp_path / "vendor/@group/lib/lib.js"
    assert dest.read_bytes() == b"ok"
    dest.unlink()
    modules.install(tmp_path, offline=True)
    assert dest.read_bytes() == b"ok"
    dest.unlink()
    (tmp_path / "packages/lib-1.2.3.tgz").write_bytes(b"invalid")
    with pytest.raises(SystemExit):
        modules.install(tmp_path, offline=True)
    assert not dest.exists()
    assert len(calls) == 1


@pytest.mark.parametrize("name, version", [("../lib", "1.2.3"), ("lib", "1.2.3/extra")])
def test_module_lock_paths(tmp_path, name, version):
    module_lock(tmp_path, name, version)
    with pytest.raises(ValueError):
        modules.install(tmp_path, offline=True)


def test_module_symlinks(tmp_path):
    data = module_lock(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    cache = tmp_path / "packages"
    cache.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        modules.install(tmp_path, offline=True)
    cache.unlink()
    cache.mkdir()
    (cache / "lib-1.2.3.tgz").write_bytes(data)
    (tmp_path / "vendor").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        modules.install(tmp_path, offline=True)
    assert not list(other.iterdir())


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("portable.setup.HERE", tmp_path)
    (tmp_path / "vendor").mkdir()
    phrase = secrets.token_urlsafe(24)
    (tmp_path / "setup.hash").write_text(ph.hash(phrase))
    base = "http://127.0.0.1:8741"
    with TestClient(setup(tmp_path, lambda: None), base_url=base) as c:
        assert c.post("/setup/new").status_code == 403
        c.headers.update({"origin": base, "x-setup": "1"})
        assert c.post("/setup/new").status_code == 401
        result = c.post("/setup/login", content=phrase)
        c.headers["x-session"] = result.json()["session"]
        yield c


def test_new(client, tmp_path):
    assert client.post("/setup/new").json() == {"total": 0, "links": []}
    assert (tmp_path / "data/archiv.sqlite").is_file()
    assert client.post("/setup/new").status_code == 409
    assert not (tmp_path / "setup.hash").exists()


def test_access_is_chosen_during_setup(client, tmp_path, monkeypatch):
    monkeypatch.setattr(access, "available", lambda: True)
    phone = str(IPv4Address(0xC0A80114))
    wrong = client.post("/setup/access", json={"mode": "devices", "devices": []})
    assert wrong.status_code == 400 and wrong.json()["detail"]
    rules = {"mode": "devices", "devices": [{"address": phone, "name": "Handy"}]}
    assert client.post("/setup/access", json=rules).json() == rules
    assert client.post("/setup/new").json()["total"] == 0
    assert access.load(tmp_path / "data").model_dump() == rules


def test_access_stays_closed_without_a_choice(client, tmp_path, monkeypatch):
    monkeypatch.setattr(access, "available", lambda: False)
    assert client.post("/setup/access", json={"mode": "network"}).status_code == 400
    client.post("/setup/new")
    assert access.load(tmp_path / "data").mode == "tunnel"
    assert not (tmp_path / "data" / access.FILE).exists()


def test_upload(client, tmp_path):
    assert client.post("/setup/begin", content="999999999999999").status_code == 507
    assert client.post("/setup/begin", content="3").is_success
    assert client.post("/setup/chunk", content=b"bad", headers={"x-offset": "1"}).status_code == 409
    assert client.post("/setup/chunk", content=b"bad", headers={"x-offset": "0"}).is_success
    assert client.post("/setup/finish").status_code == 400
    assert not (tmp_path / "data").exists()
    assert client.post("/setup/cancel").is_success
    assert not any((tmp_path / "incoming").iterdir())


def test_password_prompt(monkeypatch, capsys):
    good = secrets.token_urlsafe(18)
    answers = iter(["kurz", good, good + "x", good, good])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(pm.getpass, "getpass", lambda _: next(answers))
    assert pm.ask(True) == good
    text = capsys.readouterr().out
    assert "12 bis 256 Zeichen" in text and "stimmen nicht überein" in text
    assert good not in text
