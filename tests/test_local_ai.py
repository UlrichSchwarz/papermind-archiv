import json
import socket
import ssl
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError
from test_portal import ADMIN_PASSWORD, login
from test_refile import work

from archiv import ai_fields, local_ai
from archiv.core import UNCHECKED, event
from archiv.local_ai import Assistant, BadAnswer, Service, Unavailable, parse
from archiv.processing import process_one
from archiv.web import make_app, set_password

LETTER = """Muster Verein
Sehr geehrte Mitglieder,
das Sommerfest beginnt am Vereinsheim. Bitte bringt Kuchen und Getränke mit.
Mit freundlichen Grüßen
"""
ANSWER = {
    "titel": "Sommerfest Muster Verein",
    "zusammenfassung": "Der Verein lädt zum Sommerfest am Vereinsheim und bittet um Kuchen.",
    "typ": "Brief",
    "tags": ["Sommerfest", "Verein"],
}


@pytest.fixture
def ai():
    """Any AI of any owner: it knows nothing about Papermind."""

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            for name, value in server.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            server.seen.append((self.path, dict(self.headers), None))
            self.reply(server.status, {"data": [{"id": "modell-b"}, {"id": "modell-a"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.seen.append((self.path, dict(self.headers), body))
            if server.plain and "response_format" in body:
                return self.reply(400, {"error": "unknown"})
            content = server.answer
            if not isinstance(content, str):
                content = json.dumps(content)
            data = {"choices": [{"message": {"content": content}}]}
            self.reply(server.status, data | server.extra)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen, server.headers, server.status, server.extra = [], {}, 200, {}
    server.answer, server.plain = ANSWER, False
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def switch(store, ai, **more):
    with store.connect(True) as db:
        Service(**{"active": True, "address": ai.url, "model": "modell-a"} | more).save(db)


def add(store, text=LETTER, source="Import"):
    doc = store.ingest(BytesIO(text.encode()), f"{hash(text)}.txt", source)[0]
    assert process_one(store)
    return doc


def test_plain_service_is_enough(store, ai):
    doc = add(store)
    assistant = Assistant(store)
    assert not assistant.step() and not ai.seen
    switch(store, ai, key="geheim")
    assert assistant.step() and not assistant.step()
    path, headers, body = ai.seen[0]
    assert (path, headers["Authorization"]) == ("/v1/chat/completions", "Bearer geheim")
    assert body["model"] == "modell-a" and "Sommerfest" in body["messages"][1]["content"]
    assert body["messages"][0] == {"role": "system", "content": local_ai.PROMPT}
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"], d["title"]) == ("filed", "Brief", ANSWER["titel"]), d
    assert sorted(d["tags"]) == ["Sommerfest", "Verein"]


def test_wrong_type_is_corrected(store, ai):
    ai.answer = ANSWER | {"typ": "Bescheid"}
    doc = add(store)
    switch(store, ai)
    Assistant(store).step()
    work(store)
    assert (store.detail(doc)["state"], store.detail(doc)["kind"]) == ("filed", "Brief")


def test_service_without_fixed_format(store, ai):
    ai.plain = True
    ai.answer = "<think>{Ein Brief?}</think>Gern:\n```json\n" + json.dumps(ANSWER) + "\n```"
    doc = add(store)
    switch(store, ai)
    assert Assistant(store).step() and len(ai.seen) == 2
    assert store.detail(doc)["title"] == ANSWER["titel"]


def test_own_work_and_other_proposals_stay(store, ai):
    first, second = add(store), add(store, LETTER + "Zweiter Text")
    with store.connect(True) as db:
        event(db, first, "Bearbeitet", actor="Nutzer")
        event(db, second, "KI-Scan eingeordnet", "Anderer Dienst")
    switch(store, ai)
    assert not Assistant(store).step() and not ai.seen


def test_change_during_the_request_wins(store, ai, monkeypatch):
    doc = add(store)
    switch(store, ai)

    def slow(*args):
        with store.connect(True) as db:
            event(db, doc, "Bearbeitet", actor="Nutzer")
        return parse(json.dumps(ANSWER))

    monkeypatch.setattr(local_ai, "ask", slow)
    assert Assistant(store).step()
    assert store.detail(doc)["title"] != ANSWER["titel"]


def test_bad_answers_do_not_block_the_others(store, ai):
    ai.answer = "Das weiß ich nicht."
    add(store)
    switch(store, ai)
    assistant = Assistant(store)
    assert assistant.step() and assistant.step() and not assistant.step()
    assert "Form" in assistant.report()["error"]
    ai.answer = ANSWER
    assistant.changed()
    assert assistant.step() and not assistant.report()["error"]


def test_failures(store, ai):
    add(store)
    switch(store, ai)
    assistant = Assistant(store)
    ai.status = 500
    for _ in range(2):
        with pytest.raises(Unavailable, match="ausgelastet"):
            assistant.step()
    assert not assistant.step()
    assistant.changed()
    # A redirect could lead out of the local network.
    ai.status, ai.headers = 302, {"Location": "http://example.org/"}
    with pytest.raises(Unavailable):
        assistant.step()
    ai.shutdown()
    ai.server_close()
    for _ in range(3):
        with pytest.raises(Unavailable, match="antwortet keine KI"):
            assistant.step()


def test_slow_service(store, ai, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(ai.RequestHandlerClass, "do_GET", lambda self: release.wait(5))
    with pytest.raises(Unavailable, match="nicht rechtzeitig"):
        local_ai.call(Service(address=ai.url), "/v1/models", timeout=0.2)
    release.set()


@pytest.mark.parametrize(
    "ip,allowed",
    [
        ("192.168.1.20", True),
        ("10.0.0.5", True),
        ("100.100.1.1", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("fd00::5", True),
        ("8.8.8.8", False),
        ("::ffff:8.8.8.8", False),
        ("2001:4860:4860::8888", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
    ],
)
def test_only_the_own_network(monkeypatch, ip, allowed):
    monkeypatch.setattr(local_ai.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 80))])
    if allowed:
        assert local_ai.checked_address("ki", 80) == ip
    else:
        with pytest.raises(Unavailable, match="eigenen Netzwerk"):
            local_ai.checked_address("ki", 80)


@pytest.mark.parametrize(
    "given,address",
    [
        ("192.168.1.20:11434", "http://192.168.1.20:11434"),
        (" http://ki:1234/v1/ ", "http://ki:1234"),
        ("https://ki/api/v1/chat/completions", "https://ki/api"),
        ("http://[fd00::5]:80", "http://[fd00::5]:80"),
        ("", ""),
        ("file:///etc/passwd", None),
        ("http://name:wort@ki", None),
        ("http://ki/?a=1", None),
        ("http://ki:99999", None),
        ("http://ki/\r\nX: 1", None),
    ],
)
def test_addresses(given, address):
    if address is None:
        with pytest.raises(ValidationError):
            Service(address=given)
    else:
        assert Service(address=given).address == address


def test_parse():
    a = parse(
        json.dumps(
            ANSWER
            | {
                "typ": "Verdienstabrechnung",
                "tags": "Lohn, Mai",
                "zusammenfassung": "Zahlung an DE12 3456 7890 1234 5678 90 und muster@example.org.",
            }
        )
    )
    assert a["kind"] == "Lohnabrechnung" and a["tags"] == ["Lohn", "Mai"]
    assert a["summary"] == "Zahlung an [IBAN] und [E-Mail]."
    assert parse(json.dumps(ANSWER | {"typ": "Quatsch"}))["kind"] == ""
    for bad in (
        "",
        "{}",
        "[1]",
        json.dumps(ANSWER | {"titel": 5}),
        json.dumps(ANSWER | {"titel": ""}),
    ):
        with pytest.raises(BadAnswer):
            parse(bad)
    assert len(local_ai.excerpt("Wort " * 5000)) < local_ai.EXCERPT


def test_settings(store, ai):
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = "/portal/ai-service"
    empty = {"active": False, "online": False, "agreed": False}
    empty |= {"address": "", "model": "", "ca": ""}
    assert admin.get(url).json()["settings"] == empty
    assert admin.put(url, json={"active": True}).status_code == 400
    r = admin.put(url, json={"address": "http://a:b@ki"})
    assert r.status_code == 400 and "Zugangsdaten" in r.json()["detail"]
    data = {"address": ai.url + "/v1", "model": "modell-a", "active": True, "key": "geheim"}
    r = admin.put(url, json=data)
    assert r.json()["key"] is True and "geheim" not in r.text + admin.get(url).text
    del data["key"]
    assert admin.post(url + "/test", json=data).json() == {
        "address": ai.url,
        "models": ["modell-a", "modell-b"],
    }
    assert ai.seen[-1][1]["Authorization"] == "Bearer geheim"
    assert admin.put(url, json=data).json()["key"] is True
    # Whoever changes the address must not receive the key.
    other = data | {"address": ai.url.replace("127.0.0.1", "localhost")}
    admin.post(url + "/test", json=other)
    assert "Authorization" not in ai.seen[-1][1]
    assert admin.put(url, json=other).json()["key"] is False
    assert admin.post(url + "/test", json={"address": "8.8.8.8"}).status_code == 400
    page = admin.get("/portal").text
    assert 'id="aiService"' in page


HETZNER = "https://inference.hetzner.com"


@pytest.fixture
def online(monkeypatch):
    """What an online service gets, and what it answers."""
    replies, seen = [], []

    def call(service, path, body=None, timeout=15):
        seen.append(json.loads(json.dumps(body)))
        return replies.pop(0)

    monkeypatch.setattr(local_ai, "call", call)
    return replies, seen


def rent(store, **more):
    with store.connect(True) as db:
        data = {"active": True, "online": True, "agreed": True, "address": HETZNER, "model": "m"}
        Service(**data | more).save(db)


GOOD = 200, {"choices": [{"message": {"content": json.dumps(ANSWER)}}]}


def test_online_only_with_consent(store, online):
    replies, seen = online
    doc = add(store)
    rent(store, agreed=False)
    assert not Assistant(store).step() and not seen
    rent(store)
    replies.append(GOOD)
    assert Assistant(store).step()
    assert seen[0]["reasoning_effort"] == "low" and seen[0]["max_tokens"] > 1500
    assert "inference.hetzner.com" in store.detail(doc)["summary_source"]


def test_online_service_that_knows_less(store, online):
    replies, seen = online
    add(store)
    rent(store)
    replies.extend([(400, None), (422, None), GOOD])
    assert Assistant(store).step()
    assert "response_format" in seen[1] and "temperature" not in seen[1]
    assert set(seen[2]) == {"model", "messages", "stream"}


@pytest.mark.parametrize("status,reason", [(401, "Schlüssel"), (402, "Limit"), (429, "Limit")])
def test_online_limits_are_not_the_fault_of_a_document(store, online, status, reason):
    replies, _ = online
    add(store)
    rent(store)
    assistant = Assistant(store)
    for _ in range(3):
        replies.append((status, None))
        with pytest.raises(Unavailable, match=reason):
            assistant.step()
    replies.append(GOOD)
    assert assistant.step()


def test_online_addresses(monkeypatch):
    assert Service(online=True, address="inference.hetzner.com/v1").address == HETZNER
    with pytest.raises(ValidationError, match="https"):
        Service(online=True, address="http://inference.hetzner.com")
    for ip, allowed in [
        ("8.8.8.8", True),
        ("2001:4860:4860::8888", True),
        ("192.168.1.20", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("::ffff:10.0.0.5", False),
    ]:
        found = [(0, 0, 0, "", (ip, 443))]
        monkeypatch.setattr(local_ai.socket, "getaddrinfo", lambda *a, found=found, **k: found)
        if allowed:
            assert local_ai.checked_address("ki", 443, True) == ip
        else:
            with pytest.raises(Unavailable, match="nicht im Internet"):
                local_ai.checked_address("ki", 443, True)


def test_online_settings(store):
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = "/portal/ai-service"
    data = {"active": True, "online": True, "address": HETZNER, "model": "m", "key": "geheim"}
    r = admin.put(url, json=data)
    assert r.status_code == 400 and "inference.hetzner.com" in r.json()["detail"]
    assert admin.put(url, json=data | {"active": False}).status_code == 200
    r = admin.put(url, json=data | {"agreed": True})
    assert r.json()["settings"]["agreed"] and "geheim" not in r.text
    with store.connect() as db:
        log = [tuple(r) for r in db.execute("SELECT * FROM events WHERE action='KI geändert'")]
    assert "online bei inference.hetzner.com" in str(log) and "geheim" not in str(log)


def issue(name, signer=None, days=30, authority=False):
    """A certificate as a home network makes it, with its key."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    issuer, signing_key = (signer[0].subject, signer[1]) if signer else (subject, key)
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=60))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=authority, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(signing_key, hashes.SHA256())
    )
    return cert, key


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def private(key):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def encrypt(ai, tmp_path, cert, key):
    file = tmp_path / "server.pem"
    file.write_text(pem(cert) + private(key))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(file)
    ai.socket = context.wrap_socket(ai.socket, server_side=True, do_handshake_on_connect=False)
    ai.url = ai.url.replace("http://127.0.0.1", "https://localhost")


@pytest.fixture
def home(monkeypatch):
    real = socket.getaddrinfo
    monkeypatch.setattr(
        local_ai.socket, "getaddrinfo", lambda host, *a, **k: real("127.0.0.1", *a, **k)
    )
    return issue("Heimnetz CA", authority=True)


def test_own_certificate(ai, tmp_path, home):
    server = issue("localhost", home)
    encrypt(ai, tmp_path, *server)
    with pytest.raises(Unavailable, match="Eigenes Zertifikat"):
        local_ai.models(Service(address=ai.url))
    # The authority or the computer itself, both are what people find.
    for cert in (home[0], server[0]):
        service = Service(address=ai.url, ca="Text davor\n" + pem(cert))
        assert local_ai.models(service) == ["modell-a", "modell-b"]
    other = issue("Fremde CA", authority=True)[0]
    with pytest.raises(Unavailable, match="passt nicht"):
        local_ai.models(Service(address=ai.url, ca=pem(other)))
    with pytest.raises(Unavailable, match="anderen Namen"):
        local_ai.models(Service(address=ai.url.replace("localhost", "ki"), ca=pem(home[0])))


def test_certificate_without_formal_details(ai, tmp_path, home, monkeypatch):
    """Home-made ones often lack the identifier that Python requires since 3.13."""
    real = ssl.create_default_context

    def strict(**kwargs):
        context = real(**kwargs)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        return context

    monkeypatch.setattr(local_ai.ssl, "create_default_context", strict)
    encrypt(ai, tmp_path, *issue("localhost", home))
    assert local_ai.models(Service(address=ai.url, ca=pem(home[0])))
    # Without an own certificate, everything stays as strict as Python has it.
    assert local_ai.trust(Service()).verify_flags & ssl.VERIFY_X509_STRICT


def test_expired_certificate(ai, tmp_path, home):
    encrypt(ai, tmp_path, *issue("localhost", home, days=-1))
    with pytest.raises(Unavailable, match="abgelaufen"):
        local_ai.models(Service(address=ai.url, ca=pem(home[0])))


def test_plain_service_behind_https(ai, home):
    with pytest.raises(Unavailable, match="verschlüsselte Verbindung"):
        local_ai.models(Service(address=ai.url.replace("http:", "https:"), ca=pem(home[0])))


def test_online_service_needs_a_public_certificate(monkeypatch, home):
    used = []
    real = ssl.create_default_context
    monkeypatch.setattr(
        local_ai.ssl, "create_default_context", lambda **k: used.append(k) or real(**k)
    )
    local_ai.trust(Service(online=True, address="https://ki.example", ca=pem(home[0])))
    assert used == [{}]


def test_certificate_settings(store, home):
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = "/portal/ai-service"
    for bad, reason in (
        (private(home[1]), "privater Schlüssel"),
        (pem(home[0]) + private(home[1]), "privater Schlüssel"),
        ("kein Zertifikat", "kein lesbares"),
        (pem(home[0]) * 6, "Mehr als 5"),
    ):
        r = admin.put(url, json={"ca": bad})
        assert r.status_code == 400 and reason in r.json()["detail"]
    r = admin.put(url, json={"address": "https://ki", "ca": pem(home[0])}).json()
    assert r["settings"]["ca"] == pem(home[0]) and r["certificate"]["name"] == "Heimnetz CA"
    # Missing keeps the stored one, empty removes it.
    assert admin.put(url, json={"address": "https://ki"}).json()["certificate"]
    assert admin.put(url, json={"address": "https://ki", "ca": ""}).json()["certificate"] is None


def test_small_model_refuses_long_answers(store, ai, monkeypatch):
    seen = []

    def call(service, path, body, timeout):
        seen.append(dict(body))
        if "max_tokens" in body:
            return 400, {}
        return 200, {"choices": [{"message": {"content": json.dumps(ANSWER)}}]}

    monkeypatch.setattr(local_ai, "call", call)
    assert local_ai.ask(Service(model="klein"), LETTER, 9)["title"] == ANSWER["titel"]
    assert seen[0]["max_tokens"] == local_ai.MAX_TOKENS and len(seen) == 3


def test_usage(store, ai):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    client = login(app, "archiv", ADMIN_PASSWORD)

    def live():
        return client.get("/api/dashboard").json()["ai"]

    empty = {"requests": 0, "silent": 0, "prompt": 0, "completion": 0}
    assert not live()["active"] and live()["today"] == empty
    assistant = Assistant(store)
    switch(store, ai, key="geheim")
    ai.extra = {"usage": {"prompt_tokens": 900, "completion_tokens": 100}}
    # A useless answer has cost tokens as well.
    ai.answer = "Das weiß ich nicht."
    add(store)
    assert assistant.step()
    ai.answer = ANSWER
    assert assistant.step() and assistant.current is None
    # Without or with a wrong number, only the request counts.
    for n, extra in enumerate(({}, {"usage": {"prompt_tokens": -5, "completion_tokens": True}})):
        ai.extra = extra
        add(store, LETTER + "Ausgabe " + "ab"[n])
        assert assistant.step()
    # A failed request reports nothing.
    ai.status = 500
    add(store, LETTER + "Ausgabe c")
    with pytest.raises(Unavailable):
        assistant.step()
    total = {"requests": 4, "silent": 2, "prompt": 1800, "completion": 200}
    report = live()
    assert report["active"] and report["today"] == report["month"] == total
    assert report["last"] > 0
    assert report["models"] == [{"model": "modell-a", "place": "", "last": report["last"]} | total]
    assert "geheim" not in json.dumps(report) and ai.url not in json.dumps(report)
    with store.connect(True) as db:
        db.execute("UPDATE ai_usage SET day=date('now','-20 days')")
    assert live()["today"] == empty and live()["month"] == total
    with store.connect(True) as db:
        db.execute("UPDATE ai_usage SET day=date('now','-40 days')")
    assert live()["month"] == empty and live()["models"] == []


def test_running_request_is_visible(store, ai, monkeypatch):
    doc = add(store)
    switch(store, ai)
    assistant = Assistant(store)
    seen = []

    def ask(*args):
        with store.connect() as db:
            seen.append(assistant.live(db)["current"])
        raise BadAnswer("nein")

    monkeypatch.setattr(local_ai, "ask", ask)
    assert assistant.step()
    assert seen == [{"doc": doc, "seconds": 0}] and assistant.current is None


def test_owner_asks_again(store, ai):
    ai.answer = ANSWER | {"typ": "Mitteilung", "tags": ["Falsch"]}
    doc, own = add(store), add(store, LETTER + "Zweiter Text")
    switch(store, ai, model="alt")
    old = Assistant(store)
    assert old.step() and old.step()
    work(store)
    assert store.detail(doc)["state"] == "inbox"
    with store.connect(True) as db:
        event(db, own, "Bearbeitet", actor="Nutzer")
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    # The same AI would only say the same again.
    assert admin.get("/api/catalog").json()["ask"]["count"] == 0
    switch(store, ai, model="neu")
    ai.answer, assistant = ANSWER, Assistant(store)
    assert not assistant.step()
    offer = admin.get("/api/catalog").json()["ask"]
    assert (offer["count"], offer["model"], offer["place"]) == (1, "neu", "")
    body = {"origin": offer["origin"]}
    assert admin.post("/api/inbox/ask", json={"origin": "Andere"}).status_code == 400
    assert admin.post("/api/inbox/ask", json=body).json() == {"count": 1}
    assert admin.post("/api/inbox/ask", json=body).json() == {"count": 0}
    # Consent was for this AI. Another one gets nothing.
    switch(store, ai, model="dritte")
    assert not assistant.step()
    switch(store, ai, model="neu")
    assert admin.post("/api/inbox/ask", json=body).json() == {"count": 1}
    ai.answer = "Unsinn"
    assert assistant.step() and store.detail(doc)["tags"] == ["Falsch"]
    ai.answer = ANSWER
    assert assistant.step() and not assistant.step()
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"], sorted(d["tags"])) == (
        "filed",
        "Brief",
        ["Sommerfest", "Verein"],
    )
    assert store.detail(own)["tags"] == ["Falsch"]


def test_owner_accepts_a_type_that_the_text_does_not_name(store, ai):
    ai.answer = ANSWER | {"typ": "Bescheinigung"}
    doc = add(store)
    headed = add(store, "Lieferschein\n" + LETTER + "Zweiter Text")
    ai.answer |= {"titel": "Sommerfest Muster Verein"}
    switch(store, ai)
    assistant = Assistant(store)
    while assistant.step():
        ai.answer = ANSWER | {"typ": "Bescheinigung", "titel": "Rakete Mondbasis"}
    wrong = add(store, LETTER + "Dritter Text")
    assert assistant.step()
    work(store)
    assert {store.detail(i)["state"] for i in (doc, wrong)} == {"inbox"}
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = "/portal/ai-service"
    data = {"address": ai.url, "model": "modell-a", "active": True}
    assert admin.get(url).json()["any_kind"] is False
    assert admin.put(url, json=data | {"any_kind": True}).json()["any_kind"] is True
    # Whoever does not mention it keeps it.
    assert admin.put(url, json=data).json()["any_kind"] is True
    work(store)
    d = store.detail(doc)
    assert (d["state"], d["kind"]) == ("filed", "Bescheinigung")
    assert UNCHECKED in d["tags"]
    assert store.detail(wrong)["state"] == "inbox"
    assert UNCHECKED not in store.detail(headed)["tags"]
    store.save(doc, d | {"day": "2024-08-01"}, d["revision"])
    d = store.detail(doc)
    assert UNCHECKED in d["tags"]
    store.save(doc, d | {"kind": "Brief"}, d["revision"])
    assert UNCHECKED not in store.detail(doc)["tags"]


SCATTERED = """Arbeitszeitkonto Dezember 2026
Druckdatum 04.12.2026
Seite 1 von 1
Muhlbach Technik GmbH & Co. KG, Am Hafen 3
Herrn
Kurt Beispiel
Stand des Kontos zum Ende des Monats nach Abzug der Fehlzeiten und Pausen
Personalnummer 004711
"""


def test_sender_from_the_context(store, ai):
    """The name stands below the date block, small and with a misread umlaut."""
    ai.answer = {
        "titel": "Arbeitszeitkonto Dezember Muhlbach Technik",
        "zusammenfassung": "Stand des Kontos am Ende des Monats nach Abzug der Fehlzeiten.",
        "typ": "Arbeitszeitkonto",
        "tags": ["Fehlzeiten"],
        "absender": "Mühlbach Technik GmbH & Co. KG",
        "datum": "2026-12-04",
        "referenz": "999999",
        "betrag": "12,00",
        "waehrung": "EUR",
        "faellig": "",
    }
    doc = add(store, SCATTERED)
    assert store.detail(doc)["party"] == ""
    switch(store, ai)
    assert Assistant(store).step()
    d = store.detail(doc)
    assert (d["party"], d["day"], d["kind"]) == (
        "Mühlbach Technik GmbH & Co. KG",
        "2026-12-04",
        "Arbeitszeitkonto",
    )
    # Neither the number nor the amount is in the text.
    assert d["reference"] == d["amount"] == d["currency"] == ""
    # The lines show where the address ends.
    assert "Herrn\nKurt Beispiel" in ai.seen[0][2]["messages"][1]["content"]
    # Reading the document again does not lose the value.
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued'")
    assert process_one(store) and store.detail(doc)["party"].startswith("Mühlbach")


def test_archive_without_senders_can_be_asked_again(store, ai):
    doc = add(store)
    switch(store, ai)
    helper = Assistant(store)
    assert helper.step()
    with store.connect(True) as db:
        assert helper.offer(db)["count"] == 0
        # As an earlier release has left it: the AI was never asked for the sender.
        db.execute("DELETE FROM events WHERE action=?", (local_ai.READ,))
        assert helper.repeat(db, helper.offer(db)["origin"]) == {"count": 1}
    ai.answer = ANSWER | {"absender": "Muster Verein"}
    assert helper.step() and store.detail(doc)["party"] == "Muster Verein"
    assert not helper.step()


def test_ask_for_one_document(store, ai):
    doc = add(store)
    set_password(store, ADMIN_PASSWORD)
    admin = login(make_app(store, False), "archiv", ADMIN_PASSWORD)
    url = f"/api/documents/{doc}/ask"
    assert "keine KI" in admin.post(url).json()["detail"]
    switch(store, ai)
    ai.answer = ANSWER | {"absender": "Muster Verein", "datum": "2026-01-01", "betrag": 5}
    before = store.detail(doc)
    answer = admin.post(url).json()
    assert answer["fields"] == {
        "party": "Muster Verein",
        "title": ANSWER["titel"],
        "kind": "Brief",
    }
    assert store.detail(doc) == before
    assert admin.post("/api/documents/999/ask").status_code == 404


def test_own_types_are_offered(store, ai):
    first, second = add(store), add(store, LETTER + "Noch ein Text")
    with store.connect(True) as db:
        db.execute(
            "UPDATE documents SET kind='Vereinspost',state='filed',confirmed=1 WHERE id=?", (first,)
        )
    switch(store, ai)
    ai.answer = ANSWER | {"typ": "vereinspost"}
    Assistant(store).step()
    body = ai.seen[0][2]
    assert "Notiz, Vereinspost, Unklar" in body["messages"][0]["content"]
    kinds = body["response_format"]["json_schema"]["schema"]["properties"]["typ"]["enum"]
    assert "Vereinspost" in kinds and store.detail(second)["kind"] == "Vereinspost"


@pytest.mark.parametrize(
    "field,value,text,expected",
    [
        ("absender", "Stadtwerke Süd", "STADTWERKE SUED\nRechnung", "Stadtwerke Süd"),
        ("absender", "Stadtwerke Nord", "Stadtwerke Nord", "Stadtwerke Nord GmbH"),
        ("absender", "Kurt Beispiel", "Verein\nHerrn\nKurt Beispiel", ""),
        ("absender", "Kurt Beispiel", "Lieber Paul,\nviele Grüße\nKurt Beispiel", "Kurt Beispiel"),
        ("absender", "Erfundene Bank AG", "Eine Bank", ""),
        ("datum", "2026-03-05", "Hamburg, 5. März 2026", "2026-03-05"),
        ("datum", "05.03.2026", "vom 05.03.26", "2026-03-05"),
        ("datum", "1980-03-05", "geb. am 05.03.1980", ""),
        ("datum", "2026-13-05", "2026-13-05", ""),
        ("datum", "1998-03-05", "vom 05.03.98", "1998-03-05"),
        ("datum", "2013-04-02", "Anzahlung EUR 30.00 bis 02.04.13", ""),
        ("datum", "2013-04-02", "Kiel, 02.04.13\nZahlbar bis zum 02.04.13", "2013-04-02"),
        ("faellig", "2013-04-02", "Anzahlung EUR 30.00 bis 02.04.13", "2013-04-02"),
        ("referenz", "Aktenzeichen: 12 C 34/26", "Az. 12 C 34/26", "12 C 34/26"),
        ("referenz", "4711", "Nummer 147112", ""),
        ("betrag", "1234.5", "1.234,50 €", ""),
        ("betrag", "1234.50 €", "Summe 1.234,50 €", "1.234,50"),
        ("betrag", "234,50", "Summe 1.234,50 €", ""),
    ],
)
def test_values_have_to_be_in_the_text(field, value, text, expected):
    found = ai_fields.verified({field: value}, text, ["Stadtwerke Nord GmbH"])
    assert found.get(ai_fields.FIELDS[field], "") == expected
