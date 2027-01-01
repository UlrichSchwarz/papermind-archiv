"""Portable offline setup. Only the local process handles recovery secrets."""

import getpass
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pyrage
from pyrage import passphrase

from archiv.core import Archive, checksum
from archiv.transfer import age_tool, verify, x25519_identity

VERSION = Path(__file__).with_name("archiv").joinpath("templates/version.html").read_text().strip()
KEYS = ("archive.agekey", "signing.agekey", "legacy.agekey")
PUBLIC = ("integrity.pub", "ml65.pub", "nas.pub", "nas-ml65.pub")
INFO = "Anleitung.txt"
DEFAULT = Path.home() / ".config" / "dokumentenarchiv"
MAX = 512000
GUIDE = """Papermind • Wiederherstellung
Dieses Paket enthält Schlüssel, keine Dokumente. Nur lokal öffnen.
Eine separate verschlüsselte Datensicherung mit der passenden Prüfdatei bereithalten.
Papermind installieren und mit python papermind.py die Wiederherstellung starten.
In ein neues Verzeichnis auf einem verschlüsselten Laufwerk wiederherstellen.
Vor Freigabe den unabhängigen signierten Bestand prüfen. Die bisherigen
Systemdienste erst nach Abschaltung der alten Abholung aktivieren.
Die zwei Schlüssel für Archiv und Signaturkopien erfüllen verschiedene Aufgaben.
Die Prüfdateien mit Endung .pub dienen zur Kontrolle der Signaturkette.
Ein alter Schlüssel ist nur für frühere Sicherungen erforderlich.
"""


def require(cond):
    if not cond:
        raise ValueError("Prüfung fehlgeschlagen")


def write_private(path, data):
    with open(path, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def public(identity):
    return subprocess.run(
        [age_tool("age-keygen"), "-y"], input=identity, capture_output=True, check=True, timeout=20
    ).stdout.strip()


def validate(files):
    require(set(files) <= set(KEYS + PUBLIC + (INFO,)) and KEYS[0] in files and INFO in files)
    for name in KEYS:
        if name not in files:
            continue
        if name == KEYS[2]:
            x25519_identity(files[name].decode())
        else:
            require(public(files[name]).startswith(b"age1pq1"))


def pack(files, phrase):
    require(len(phrase) >= 20)
    files = {**files, INFO: GUIDE.encode()}
    validate(files)
    meta = {
        "format": 1,
        "version": VERSION,
        "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
    }
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, value in {**files, "manifest.json": json.dumps(meta).encode()}.items():
            entry = tarfile.TarInfo(name)
            entry.mode = 0o600
            entry.size = len(value)
            tar.addfile(entry, io.BytesIO(value))
    require(stream.tell() < MAX)
    return passphrase.encrypt(stream.getvalue(), phrase)


def unlock(binary, phrase):
    require(0 < len(binary) < MAX and binary.startswith(b"age-encryption.org/v1\n-> scrypt "))
    payload = passphrase.decrypt(binary, phrase)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tar:
        for item in tar:
            require(item.isfile() and item.name not in files and 0 < item.size < MAX)
            files[item.name] = tar.extractfile(item).read()
    manifest = json.loads(files.pop("manifest.json"))
    require(
        manifest["format"] == 1
        and manifest["sha256"] == {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    )
    validate(files)
    return files


def read_package(path, phrase):
    require(path.is_file() and path.stat().st_size < MAX)
    return unlock(path.read_bytes(), phrase)


def export_keys(folder, path, phrase):
    require(not path.exists())
    files = {}
    for name in KEYS + PUBLIC:
        f = folder / name
        if f.is_file():
            require(not f.is_symlink() and f.stat().st_size < MAX)
            files[name] = f.read_bytes()
    encrypted = pack(files, phrase)
    write_private(path, encrypted)
    verified = read_package(path, phrase)
    require(all(verified[k] == v for k, v in files.items()))
    return len(files)


def extract_keys(files, target):
    # Explicit offline export only. Never merge keys into an existing installation.
    target.mkdir(mode=0o700)
    for name, data in files.items():
        require(name in KEYS + PUBLIC + (INFO,))
        write_private(target / name, data)


def receive(stream, target):
    target = target.absolute()
    require(not os.path.lexists(target) and target.parent.is_dir())
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        home = Path(tmp) / "data"
        home.mkdir(mode=0o700)
        remaining = shutil.disk_usage(home).free - 512 * 1024**2
        with tarfile.open(fileobj=stream, mode="r|", bufsize=1024**2) as tar:
            for item in tar:
                remaining -= item.size
                require(
                    remaining > 0
                    and item.isfile()
                    and item.size >= 0
                    and (
                        item.name == "archiv.sqlite"
                        or item.name.startswith(("originale/", "ableitungen/", "tresor/"))
                    )
                    and ".." not in Path(item.name).parts
                    and not os.path.lexists(home / item.name)
                )
                tar.extract(item, home, filter="data")
        while stream.read(1024**2):
            pass
        total = verify(home)
        db = sqlite3.connect(home / "archiv.sqlite")
        try:
            require(db.execute("pragma user_version").fetchone()[0] <= 5)
            with db:
                db.execute("update jobs set state='queued' where state='working'")
        finally:
            db.close()
        require(not os.path.lexists(target))
        home.rename(target)
    return total


def decrypt_stream(identity, source, output):
    # The identity is provided on an inherited pipe, never in argv or a plaintext file.
    r, w = os.pipe()
    try:
        require(len(identity) < 16000)
        with subprocess.Popen(
            [age_tool(), "-d", "-i", f"/dev/fd/{r}"],
            pass_fds=(r,),
            stdin=source,
            stdout=output,
            stderr=subprocess.DEVNULL,
        ) as proc:
            os.close(r)
            r = None
            with os.fdopen(w, "wb") as pipe:
                w = None
                pipe.write(identity)
            require(proc.wait() == 0)
    finally:
        if r is not None:
            os.close(r)
        if w is not None:
            os.close(w)


def restore(files, archive, target):
    require(not os.path.lexists(target) and target.parent.is_dir())
    proof = Path(str(archive) + ".sha256")
    if proof.exists():
        require(proof.stat().st_size < 4096 and checksum(archive) == proof.read_text().split()[0])
    else:
        # age itself detects any change. The proof only finds damage earlier.
        print("Keine Prüfdatei gefunden. Wiederherstellung ohne Vorabprüfung.")
    with (
        tempfile.TemporaryDirectory(dir=target.parent) as tmp,
        archive.open("rb", buffering=0) as src,
        tempfile.TemporaryFile(dir=tmp) as plain,
    ):
        require(shutil.disk_usage(tmp).free > archive.stat().st_size * 2 + 512 * 1024**2)
        require(src.readline(64) == b"age-encryption.org/v1\n")
        hybrid = src.readline(4096).startswith(b"-> mlkem768x25519 ")
        src.seek(0)
        if hybrid:
            decrypt_stream(files[KEYS[0]], src, plain)
        else:
            key = x25519_identity(files[KEYS[2]].decode())
            pyrage.decrypt_io(src, plain, [key])
        plain.seek(0)
        return receive(plain, target)


def create(target, phrase):
    from archiv.web import set_password

    require(not os.path.lexists(target) and len(phrase) >= 12)
    target.mkdir(mode=0o700)
    set_password(Archive(target), phrase)


def ask(confirm=False, minimum=12):
    require(sys.stdin.isatty())
    while True:
        first = getpass.getpass("Passwort: ")
        if not confirm:
            return first
        if not minimum <= len(first) <= 256:
            print(f"Das Passwort muss {minimum} bis 256 Zeichen lang sein. Bitte erneut eingeben.")
        elif first != getpass.getpass("Wiederholen: "):
            print("Die Passwörter stimmen nicht überein. Bitte erneut eingeben.")
        else:
            return first


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Papermind – Installation und Notfallpaket")
    parser.add_argument(
        "action",
        choices=("new", "export", "check", "unpack", "restore", "receive", "serve"),
        nargs="?",
    )
    parser.add_argument("paths", type=Path, nargs="*")
    a = parser.parse_args()
    args = a.paths
    if not a.action:
        from portable.wizard import start

        start()
    elif a.action == "new":
        create(args[0], ask(True))
    elif a.action == "export":
        export_keys(args[0], args[1], ask(True, 20))
    elif a.action == "receive":
        require(not sys.stdin.isatty())
        print(receive(sys.stdin.buffer, args[0]))
    elif a.action == "serve":
        require((args[0] / "archiv.sqlite").is_file())
        os.environ["ARCHIV_HOME"] = str(args[0].absolute())
        os.execl(sys.executable, sys.executable, "-m", "archiv", "serve")
    else:
        files = read_package(args[0], ask())
        if a.action == "unpack":
            extract_keys(files, args[1])
        elif a.action == "restore":
            print(restore(files, args[1], args[2]), "Dokumente")
        print("Prüfung bestanden.")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception:  # noqa: BLE001
        sys.exit(
            "Vorgang fehlgeschlagen. Paket, Passwort, Prüfdatei, Werkzeuge, Speicher und Ziel prüfen."
        )
