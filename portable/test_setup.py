import secrets

import pytest
from fastapi.testclient import TestClient

from archiv.web import ph
from portable.setup import setup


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
    assert client.post("/setup/new").json() == {"total": 0}
    assert (tmp_path / "data/archiv.sqlite").is_file()
    assert client.post("/setup/new").status_code == 409
    assert not (tmp_path / "setup.hash").exists()


def test_upload(client, tmp_path):
    assert client.post("/setup/begin", content="999999999999999").status_code == 507
    assert client.post("/setup/begin", content="3").is_success
    assert client.post("/setup/chunk", content=b"bad", headers={"x-offset": "1"}).status_code == 409
    assert client.post("/setup/chunk", content=b"bad", headers={"x-offset": "0"}).is_success
    assert client.post("/setup/finish").status_code == 400
    assert not (tmp_path / "data").exists()
    assert client.post("/setup/cancel").is_success
    assert not any((tmp_path / "incoming").iterdir())
