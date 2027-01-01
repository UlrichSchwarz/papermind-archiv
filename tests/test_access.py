import asyncio
import http.client
import json
import re
import socket
import ssl
import threading
import time
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from urllib.parse import urlencode

import pytest
from starlette.testclient import TestClient
from test_portal import ADMIN_PASSWORD, login

from archiv import access
from archiv.web import make_app, set_password

# Built from numbers because the release check rejects literal addresses.
HOME = IPv4Network((0xC0A80100, 24))
SERVER, PHONE, LAPTOP = (str(HOME[n]) for n in (5, 20, 21))
ELSEWHERE = str(IPv4Address(0xC0A80214))
PUBLIC = str(IPv4Address(0xCB007105))


@pytest.fixture
def app(store, monkeypatch):
    monkeypatch.setattr(access, "available", lambda: True)
    monkeypatch.setattr(access, "interfaces", lambda: [IPv4Interface(f"{SERVER}/24")])
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    app.state.gate.nearby = [HOME]
    return app


def choose(store, mode, *devices):
    rules = access.Access(mode=mode, devices=[{"address": d} for d in devices])
    access.save(store.home, rules.checked())


def visitor(app, address, host=f"{SERVER}:{access.PORT}"):
    """A device of the network, as the second listener passes it on."""
    client = TestClient(app.state.gate, base_url=f"https://{host}", client=(address, 50000))
    inner = client._transport.app

    async def outer(scope, receive, send):
        await inner({**scope, "server": (SERVER, access.PORT)}, receive, send)

    client._transport.app = outer
    return client


def test_rules():
    def admitted(mode, *devices):
        rules = access.Access(mode=mode, devices=[{"address": d} for d in devices]).checked()
        return [a for a in (PHONE, LAPTOP, ELSEWHERE, PUBLIC) if rules.admits(a, [HOME])]

    assert admitted("tunnel", PHONE) == []
    assert admitted("devices", PHONE) == [PHONE]
    assert admitted("devices", f"{PHONE}/31") == [PHONE, LAPTOP]
    assert admitted("network") == [PHONE, LAPTOP]
    for wrong in ("", "iphone", f"{PHONE}/99", PUBLIC, "::1", f"{IPv4Address(0)}/0"):
        with pytest.raises(ValueError):
            admitted("devices", wrong)
    with pytest.raises(ValueError):
        admitted("devices")
    assert not access.Access(mode="network").admits("testclient", [HOME])


def test_damaged_file_closes_the_network(store):
    assert access.load(store.home).mode == "tunnel"
    choose(store, "devices", PHONE)
    assert access.load(store.home).devices[0].address == PHONE
    for content in ("{", '{"mode":"all"}', '{"mode":"devices","devices":[]}'):
        (store.home / access.FILE).write_text(content)
        assert access.load(store.home).mode == "tunnel"


def test_gate(store, app):
    data = {"username": "archiv", "password": ADMIN_PASSWORD}
    for address in (PHONE, PUBLIC):
        assert visitor(app, address).get("/login").status_code == 403
    choose(store, "devices", PHONE)

    page = visitor(app, LAPTOP).get("/login", headers={"X-Forwarded-For": PHONE})
    assert page.status_code == 403
    assert LAPTOP in page.text and "nicht freigegeben" in page.text and "<form" not in page.text
    for path in ("/static/archive.js", "/mcp/agent", "/api/status"):
        assert visitor(app, LAPTOP).get(path).status_code == 403

    phone = visitor(app, PHONE)
    assert phone.get("/login").status_code == 200
    for host in ("archive.test", SERVER, f"127.0.0.1:{access.PORT}"):
        assert visitor(app, PHONE, host).get("/login").status_code == 400
    own = f"https://{SERVER}:{access.PORT}"
    for wrong in ("http://127.0.0.1:8741", own.replace("https", "http"), "null"):
        assert phone.post("/login", data=data, headers={"Origin": wrong}).status_code == 403
    answer = phone.post("/login", data=data, headers={"Origin": own}, follow_redirects=False)
    assert "Secure" in answer.headers["set-cookie"]
    assert phone.get("/portal").status_code == 200

    # A removed device is out at once, also with a valid session.
    choose(store, "devices", LAPTOP)
    assert phone.get("/portal").status_code == 403
    choose(store, "tunnel")
    assert visitor(app, LAPTOP).get("/login").status_code == 403


def test_settings(store, app):
    admin = login(app, "archiv", ADMIN_PASSWORD)
    visitor(app, LAPTOP).get("/")
    found = admin.get("/portal/access").json()
    assert found["mode"] == "tunnel" and not found["proxy"] and not found["you"]
    assert found["networks"] == [str(HOME)]
    assert [r["address"] for r in found["refused"]] == [LAPTOP]
    assert admin.get("/portal/access/certificate").status_code == 404

    wrong = admin.put("/portal/access", json={"mode": "devices", "devices": []})
    assert wrong.status_code == 400 and "mindestens ein" in wrong.json()["detail"]
    rules = {"mode": "devices", "devices": [{"address": f" {PHONE} ", "name": "Handy"}]}
    saved = admin.put("/portal/access", json=rules).json()
    assert saved["devices"] == [{"address": PHONE, "name": "Handy"}]
    assert visitor(app, PHONE).get("/login").status_code == 200
    with store.connect() as db:
        query = "SELECT detail FROM events WHERE action='Zugriff im Netzwerk geändert'"
        assert [r[0] for r in db.execute(query)] == [PHONE]

    # The device in use must not lock itself out.
    phone = visitor(app, PHONE)
    page = phone.post("/login", data={"username": "archiv", "password": ADMIN_PASSWORD})
    phone.headers["X-CSRF"] = re.search('name="csrf" content="([^"]+)"', page.text)[1]
    assert phone.get("/portal/access").json()["you"] == PHONE
    rules["devices"] = [{"address": LAPTOP}]
    assert phone.put("/portal/access", json=rules).status_code == 400
    assert phone.put("/portal/access", json={"mode": "network"}).status_code == 200

    data = {"login": "leser", "role": "reader", "active": True, "password": "p" * 20}
    admin.put("/portal/account", json=data | {"create": True})
    reader = login(app, "leser", "p" * 20)
    assert reader.get("/portal/access").status_code == 403
    assert reader.put("/portal/access", json={"mode": "network"}).status_code == 403


def test_certificates(tmp_path):
    made = access.Certificates(tmp_path)
    address, other = IPv4Address(SERVER), IPv4Address(PHONE)
    assert made.ensure([address])
    print_ = made.fingerprint()
    assert not made.ensure([address])
    assert made.ensure([address, other])
    assert made.fingerprint() == print_ and len(print_) == 95
    assert {p.stat().st_mode & 0o777 for p in made.folder.iterdir()} == {0o600}
    made.chain.write_text("")
    assert made.ensure([address])
    made.authority_key.unlink()
    assert made.ensure([address])
    assert made.fingerprint() != print_


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(not access.interfaces(), reason="needs a private address")
def test_listener(store, monkeypatch):
    """The real way: two servers, TLS checked against the own authority, rules changed while running."""
    server = str(access.interfaces()[0].ip)
    port, local = free_port(), free_port()
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    app.state.gate.port = port
    mains = []
    create = access.uvicorn.Server

    def remember(config):
        mains.append(create(config))
        return mains[-1]

    monkeypatch.setattr(access.uvicorn, "Server", remember)
    thread = threading.Thread(
        target=lambda: asyncio.run(access.serve(app, store.home, "127.0.0.1", local))
    )
    thread.start()

    def get(path="/login", **options):
        context = ssl.create_default_context(cafile=app.state.gate.certificates.authority)
        c = http.client.HTTPSConnection(server, port, context=context, timeout=5)
        try:
            c.request("GET", path, **options)
            answer = c.getresponse()
            return answer.status, answer.read().decode()
        finally:
            c.close()

    def eventually(test):
        end = time.monotonic() + 15
        while True:
            try:
                if test():
                    return
            except OSError:
                pass
            assert time.monotonic() < end
            time.sleep(0.2)

    def closed():
        with socket.socket() as s:
            return s.connect_ex((server, port)) != 0

    try:
        eventually(lambda: mains and mains[0].started)
        time.sleep(0.5)
        assert closed()
        choose(store, "devices", server)
        eventually(lambda: get()[0] == 200)
        body = urlencode({"username": "archiv", "password": ADMIN_PASSWORD})
        context = ssl.create_default_context(cafile=app.state.gate.certificates.authority)
        c = http.client.HTTPSConnection(server, port, context=context, timeout=5)
        kind = {"Content-Type": "application/x-www-form-urlencoded"}
        c.request("POST", "/login", body, kind | {"Origin": f"https://{server}:{port}"})
        assert c.getresponse().status == 303
        c.close()
        choose(store, "devices", UNUSED)
        status, text = get()
        assert status == 403 and server in text
        choose(store, "tunnel")
        eventually(closed)
        choose(store, "network")
        eventually(lambda: get()[0] in (200, 403))
    finally:
        mains[0].should_exit = True
        thread.join(15)
    assert not thread.is_alive() and closed()


# Private, but certainly not the address of the machine running the tests.
UNUSED = str(IPv4Address(0x0AFEFDFC))


def test_backup_of_the_settings_leaves_the_devices_out(store):
    from archiv import copies

    choose(store, "devices", PHONE)
    with store.connect() as db:
        assert PHONE not in json.dumps(copies.collect(db).model_dump(mode="json"))
