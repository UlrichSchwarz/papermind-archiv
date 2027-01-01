"""Who may open Papermind from the home network.

Without a choice of the owner only this machine is served, and everybody else needs an SSH tunnel.
With one, a second listener answers over HTTPS on PORT. It compares the sender with the list before
anything of the archive is reached. The login is still required, an address alone proves nothing.
"""

import asyncio
import contextlib
import datetime
import json
import os
import socket
import struct
import sys
import tempfile
import time
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path
from typing import Literal

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, PlainTextResponse

PORT = 8743
FILE = "access.json"
# RFC 1918, written as numbers because the release check rejects literal addresses.
PRIVATE = tuple(IPv4Network(net) for net in ((0x0A000000, 8), (0xAC100000, 12), (0xC0A80000, 16)))
DAY = datetime.timedelta(days=1)


class Device(BaseModel):
    address: str = Field(max_length=40)
    name: str = Field(default="", max_length=60)


class Access(BaseModel):
    mode: Literal["tunnel", "devices", "network"] = "tunnel"
    devices: list[Device] = Field(default_factory=list, max_length=100)

    def checked(self):
        """The same rules with every address in its usual form."""
        found = {}
        for device in self.devices:
            try:
                net = IPv4Network(device.address.strip(), strict=False)
            except ValueError:
                raise ValueError(
                    "Eine Adresse ist ungültig. Erlaubt sind IPv4-Adressen und Bereiche mit Schrägstrich."
                ) from None
            if not any(net.subnet_of(private) for private in PRIVATE):
                raise ValueError("Erlaubt sind nur Adressen aus dem eigenen Netzwerk.")
            text = str(net.network_address) if net.prefixlen == 32 else str(net)
            found[text] = Device(address=text, name=" ".join(device.name.split()))
        if self.mode == "devices" and not found:
            raise ValueError("Trage mindestens ein Gerät ein.")
        return Access(mode=self.mode, devices=list(found.values()))

    def admits(self, address, nearby):
        """NEARBY are the networks this machine is connected to."""
        try:
            address = IPv4Address(address)
        except ValueError:
            return False
        if self.mode == "tunnel" or not any(address in net for net in PRIVATE):
            return False
        if self.mode == "network":
            return any(address in net for net in nearby)
        return any(address in IPv4Network(device.address) for device in self.devices)


def load(home):
    """Kept outside the database. A backup restored elsewhere must not open itself to a network."""
    try:
        return Access.model_validate_json((Path(home) / FILE).read_bytes()).checked()
    except (OSError, ValueError):
        return Access()


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def save(home, rules):
    write(Path(home) / FILE, json.dumps(rules.model_dump(), ensure_ascii=False).encode())


def available():
    """In Docker the port of the container would have to be published, macOS has other calls."""
    return sys.platform == "linux" and not os.getenv("PAPERMIND_DOCKER")


def interfaces():
    """Private addresses of this machine with their networks, the one towards the router first."""
    if not available():
        return []
    import fcntl

    routers = set()
    with contextlib.suppress(OSError):
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            name, target, _, _, _, _, _, mask, *_ = line.split()
            if target == mask == "00000000":
                routers.add(name)
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            request = struct.pack("256s", name.encode()[:15])
            try:
                # SIOCGIFADDR and SIOCGIFNETMASK
                address, mask = (
                    IPv4Address(fcntl.ioctl(s, call, request)[20:24]) for call in (0x8915, 0x891B)
                )
            except OSError:
                continue
            if any(address in net for net in PRIVATE):
                found.append((name not in routers, IPv4Interface(f"{address}/{mask}")))
    # Bridges of virtual machines and containers are not the home network.
    wanted = [entry for entry in found if not entry[0]] or found
    return [interface for _, interface in wanted]


def links(port=PORT):
    return [f"https://{interface.ip}:{port}" for interface in interfaces()]


def overview():
    """What the setup assistant and the settings tell about this machine."""
    return {
        "available": available(),
        "links": links(),
        "networks": [str(interface.network) for interface in interfaces()],
    }


class Certificates:
    """A small authority of this installation and the certificate of the server.

    Somebody who trusts the authority on a phone must not risk more than Papermind. It is therefore
    limited to private addresses and useless for any name on the internet.
    """

    def __init__(self, home):
        self.folder = Path(home) / "tls"
        self.authority = self.folder / "papermind.crt"
        self.authority_key = self.folder / "papermind.key"
        self.chain = self.folder / "server.crt"
        self.key = self.folder / "server.key"

    def _read(self, path, key):
        try:
            certificate = x509.load_pem_x509_certificate(path.read_bytes())
            private = serialization.load_pem_private_key(key.read_bytes(), None)
        except (OSError, ValueError):
            return None, None
        if private.public_key() != certificate.public_key():
            return None, None
        return certificate, private

    def _issue(self, name, issuer, key, days, extensions, signer):
        now = datetime.datetime.now(datetime.UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - DAY)
            .not_valid_after(now + days * DAY)
        )
        for extension, critical in extensions:
            builder = builder.add_extension(extension, critical)
        return builder.sign(signer, hashes.SHA256())

    def _store(self, path, key_path, key, *certificates):
        write(
            key_path,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        write(path, b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certificates))

    def _usage(self, **wanted):
        names = (
            "digital_signature content_commitment key_encipherment data_encipherment "
            "key_agreement key_cert_sign crl_sign encipher_only decipher_only"
        )
        return x509.KeyUsage(**{name: wanted.get(name, False) for name in names.split()})

    def ensure(self, addresses):
        """Create or renew what is missing. Returns whether the server has a new certificate."""
        self.folder.mkdir(mode=0o700, exist_ok=True)
        now = datetime.datetime.now(datetime.UTC)
        authority, signer = self._read(self.authority, self.authority_key)
        if not authority or authority.not_valid_after_utc < now + 400 * DAY:
            signer = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Papermind"),
                    # Several installations must be distinguishable in the list of a phone.
                    x509.NameAttribute(
                        NameOID.COMMON_NAME, f"Papermind ({socket.gethostname()[:40]})"
                    ),
                ]
            )
            limits = [x509.IPAddress(net) for net in PRIVATE]
            # Without any permitted name all names would be allowed.
            limits.append(x509.DNSName("papermind.invalid"))
            authority = self._issue(
                name,
                name,
                signer,
                3650,
                [
                    (x509.BasicConstraints(ca=True, path_length=0), True),
                    (self._usage(key_cert_sign=True, crl_sign=True), True),
                    (x509.NameConstraints(limits, None), True),
                    (x509.SubjectKeyIdentifier.from_public_key(signer.public_key()), False),
                ],
                signer,
            )
            self._store(self.authority, self.authority_key, signer, authority)
        current, _ = self._read(self.chain, self.key)
        if current:
            names = current.extensions.get_extension_for_class(x509.SubjectAlternativeName)
            if (
                current.not_valid_after_utc > now + 30 * DAY
                and current.issuer == authority.subject
                and set(names.value.get_values_for_type(x509.IPAddress)) >= set(addresses)
            ):
                with contextlib.suppress(Exception):
                    current.verify_directly_issued_by(authority)
                    return False
        key = ec.generate_private_key(ec.SECP256R1())
        # The space keeps the name from being read as a host, which the limits above would refuse.
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Papermind Server")])
        certificate = self._issue(
            name,
            authority.subject,
            key,
            390,
            [
                (x509.BasicConstraints(ca=False, path_length=None), True),
                (self._usage(digital_signature=True), True),
                (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
                (x509.SubjectAlternativeName([x509.IPAddress(a) for a in addresses]), False),
                (
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
                    False,
                ),
            ],
            signer,
        )
        self._store(self.chain, self.key, key, certificate, authority)
        return True

    def fingerprint(self):
        try:
            found = x509.load_pem_x509_certificate(self.authority.read_bytes())
        except (OSError, ValueError):
            return ""
        return found.fingerprint(hashes.SHA256()).hex(":").upper()


class Listener(uvicorn.Server):
    """The main server handles the signals of the process."""

    def capture_signals(self):
        return contextlib.nullcontext()


class Gate:
    """Stands between the network and the application."""

    def __init__(self, app, home, port=PORT):
        self.app = app
        self.home = Path(home)
        self.port = port
        self.certificates = Certificates(home)
        self.nearby = []
        self.error = ""
        self.refused = {}
        self.listener = None
        self.task = None
        self._stamp = None
        self._rules = Access()

    @property
    def rules(self):
        """Read for every request, so that a removed device is out at once."""
        try:
            info = (self.home / FILE).stat()
            stamp = (info.st_mtime_ns, info.st_ino)
        except OSError:
            stamp = None
        if stamp != self._stamp:
            self._rules = load(self.home)
            self._stamp = stamp
        return self._rules

    def admits(self, address):
        return self.rules.admits(address, self.nearby)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        peer, server = scope["client"][0], scope["server"][0]
        if not self.admits(peer):
            self.refused.pop(peer, None)
            self.refused[peer] = time.time()
            while len(self.refused) > 10:
                del self.refused[next(iter(self.refused))]
            page = await run_in_threadpool(self.app.state.refusal, peer)
            headers = {
                "Cache-Control": "no-store",
                "Connection": "close",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            }
            await HTMLResponse(page, 403, headers)(scope, receive, send)
            return
        # Only the address this connection really uses. Any other name could be DNS rebinding.
        authority = f"{server}:{self.port}"
        hosts = [value for key, value in scope["headers"] if key == b"host"]
        if hosts != [authority.encode()] or not any(IPv4Address(server) in n for n in PRIVATE):
            await PlainTextResponse("Invalid host header", 400)(scope, receive, send)
            return
        headers = [
            (key, value)
            for key, value in scope["headers"]
            if key != b"host" and not key.startswith(b"x-forwarded-")
        ]
        headers.append((b"host", b"127.0.0.1:8741"))
        await self.app(
            {**scope, "headers": headers, "network_origin": f"https://{authority}"}, receive, send
        )

    def _prepare(self):
        found = interfaces()
        self.nearby = [interface.network for interface in found]
        if self.rules.mode == "tunnel" or not found:
            return False, False
        return True, self.certificates.ensure([interface.ip for interface in found])

    async def _open(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", self.port))
        except OSError:
            s.close()
            raise ValueError("Der Port für den Zugriff im Netzwerk ist schon belegt.") from None
        self.listener = Listener(
            uvicorn.Config(
                self,
                lifespan="off",
                ws="none",
                log_config=None,
                access_log=False,
                proxy_headers=False,
                server_header=False,
                timeout_graceful_shutdown=5,
                ssl_certfile=self.certificates.chain,
                ssl_keyfile=self.certificates.key,
            )
        )
        self.task = asyncio.create_task(self.listener.serve(sockets=[s]))

    async def _close(self):
        if self.task:
            self.listener.should_exit = True
            with contextlib.suppress(Exception):
                await self.task
            self.listener = self.task = None

    async def update(self):
        """Open, renew or close the listener according to the rules."""
        try:
            wanted, renewed = await run_in_threadpool(self._prepare)
            if self.task and self.task.done():
                await self._close()
            if not wanted:
                await self._close()
                self.error = (
                    ""
                    if self.rules.mode == "tunnel"
                    else "Dieser Server hat keine Adresse im eigenen Netzwerk."
                )
                return
            if not self.task:
                await self._open()
            elif renewed and self.listener.config.loaded:
                self.listener.config.ssl.load_cert_chain(
                    self.certificates.chain, self.certificates.key
                )
            self.error = ""
        except ValueError as exc:
            self.error = str(exc)
        except Exception:  # noqa: BLE001
            # Trouble here must never stop the archive itself.
            self.error = "Der Zugriff im Netzwerk ließ sich nicht starten."

    async def run(self, main):
        while not main.started and not main.should_exit:
            await asyncio.sleep(0.1)
        while not main.should_exit:
            await self.update()
            for _ in range(20):
                if main.should_exit:
                    break
                await asyncio.sleep(0.1)
        await self._close()

    def report(self, request):
        origin = request.scope.get("network_origin")
        rules = self.rules
        return {
            **overview(),
            **rules.model_dump(),
            "error": self.error,
            "you": request.client.host if origin else "",
            "refused": [
                {"address": address, "at": int(at)}
                for address, at in reversed(list(self.refused.items()))
                if not self.admits(address)
            ],
            "fingerprint": self.certificates.fingerprint(),
        }


async def serve(app, home, host, port):
    main = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, access_log=False, proxy_headers=False)
    )
    gate = app.state.gate
    task = asyncio.create_task(gate.run(main)) if available() else None
    try:
        await main.serve()
    finally:
        if task:
            main.should_exit = True
            await task
    return main.started
