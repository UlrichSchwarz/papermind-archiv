import argparse
import asyncio
import os
import resource
import secrets
import sys
import tempfile
import threading
import webbrowser
from contextlib import suppress
from getpass import getpass
from pathlib import Path

from . import access, vault
from .core import Archive, event
from .processing import process_one
from .scanner import scan
from .transfer import backup, export, keygen, paperless, restore, verify
from .web import digest, make_app, set_password


def private(path, secret):
    with open(path, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
        f.write(secret + "\n")


def setup(store):
    password = getpass("Neues Archivpasswort (mind. 12 Zeichen): ")
    if password != getpass("Passwort wiederholen: "):
        raise ValueError("Passwörter stimmen nicht überein.")
    set_password(store, password)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Persönliches Dokumentenarchiv")
    subs = parser.add_subparsers(dest="cmd", required=True)
    serve = subs.add_parser("serve")
    serve.add_argument("--port", type=int, default=8741)
    serve.add_argument("--open", action="store_true")
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        choices=("127.0.0.1", "0.0.0.0"),
        help="0.0.0.0 nur im Container, der den Port selbst auf Loopback begrenzt.",
    )
    for command in ("password", "verify", "process", "examples", "vault-reset"):
        subs.add_parser(command)
    key = subs.add_parser("keygen")
    key.add_argument("keyfile", type=Path)
    client = subs.add_parser("client")
    client.add_argument("name")
    client.add_argument("keyfile", type=Path)
    revoke = subs.add_parser("revoke")
    revoke.add_argument("name")
    exp = subs.add_parser("export")
    exp.add_argument("target", type=Path)
    imp = subs.add_parser("reimport")
    imp.add_argument("source", type=Path)
    imp.add_argument("target", type=Path)
    b = subs.add_parser("backup")
    b.add_argument("target", type=Path)
    b.add_argument("recipient")
    r = subs.add_parser("restore")
    r.add_argument("source", type=Path)
    r.add_argument("target", type=Path)
    r.add_argument("keyfile", type=Path)
    p = subs.add_parser("paperless")
    p.add_argument("directory", type=Path)
    p.add_argument("--apply", action="store_true")
    s = subs.add_parser("scan")
    s.add_argument("directory", type=Path)
    s.add_argument(
        "--consume",
        action="store_true",
        help="Erst nach Abschaltung des alten Abholers aktivieren.",
    )
    s.add_argument("--test-directory", action="store_true")
    args = parser.parse_args()
    if args.cmd == "reimport":
        from .transfer import reimport

        print(reimport(args.source, args.target), "Dokumente rückimportiert.")
        return
    if args.cmd == "restore":
        print(restore(args.source, args.target, args.keyfile), "Dokumente wiederhergestellt.")
        return
    if args.cmd == "keygen":
        print(keygen(args.keyfile))
        return
    home = Path(os.environ.get("ARCHIV_HOME", Path.home() / ".dokumentenarchiv")).expanduser()
    if args.cmd in ("verify", "backup", "export") and not (home / "archiv.sqlite").is_file():
        raise ValueError("Datenbank fehlt.")
    store = Archive()
    if args.cmd == "examples":
        from .demo import populate

        populate(store)
    if args.cmd == "password":
        setup(store)
    if args.cmd == "serve":
        with store.connect() as db:
            configured = db.execute("SELECT 1 FROM settings WHERE key='password'").fetchone()
        if not configured:
            if not sys.stdin.isatty():
                raise RuntimeError("Zuerst 'python -m archiv password' ausführen.")
            setup(store)
        origin = os.environ.setdefault("ARCHIV_URL", "http://127.0.0.1:" + str(args.port))
        if args.open:
            threading.Timer(1.3, webbrowser.open, args=[origin]).start()
        # Idle connections count as open files. The usual limit of 1024 is reached quickly.
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        wanted = 65536 if hard == resource.RLIM_INFINITY else min(hard, 65536)
        if soft != resource.RLIM_INFINITY and soft < wanted:
            # Some systems report a higher limit than they accept.
            with suppress(OSError, ValueError):
                resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
        # Large uploads wait on disk. The usual place is often a small part of the memory.
        tempfile.tempdir = str(store.home / "tmp")
        with suppress(KeyboardInterrupt):
            if not asyncio.run(access.serve(make_app(), store.home, args.host, args.port)):
                sys.exit(3)
    if args.cmd == "client":
        token = secrets.token_urlsafe(36)
        with store.connect(True) as db:
            db.execute("INSERT INTO clients VALUES (?,?)", (args.name, digest(token)))
            private(args.keyfile, token)
            event(db, None, "Agent angelegt", args.name, "Nutzer")
    if args.cmd == "revoke":
        with store.connect(True) as db:
            db.execute(
                "DELETE FROM settings WHERE key=(SELECT 'agent_policy/'||digest FROM clients WHERE name=?)",
                (args.name,),
            )
            if not db.execute("DELETE FROM clients WHERE name=?", (args.name,)).rowcount:
                raise ValueError("Kein Agent mit diesem Namen.")
            event(db, None, "Agent entfernt", args.name, "Nutzer")
    if args.cmd == "verify":
        print(verify(store.home), "Dokumente geprüft.")
    if args.cmd == "export":
        export(store, args.target)
        with store.connect() as db:
            if db.execute("SELECT 1 FROM vault_entries LIMIT 1").fetchone():
                print("Der Tresor ist nicht im Export enthalten, nur in Sicherungen.")
    if args.cmd == "vault-reset":
        print("Löscht den Tresor mit allem Inhalt. Das lässt sich nicht zurücknehmen.")
        if input("Zum Bestätigen LÖSCHEN eingeben: ").strip() != "LÖSCHEN":
            raise SystemExit("Abgebrochen. Es wurde nichts gelöscht.")
        print(vault.reset(store), "Einträge gelöscht.")
    if args.cmd == "backup":
        if not args.recipient.startswith("age1pq1"):
            raise ValueError("Für neue Sicherungen ist ein hybrider age-Empfänger erforderlich.")
        backup(store, args.target, args.recipient)
    if args.cmd == "paperless":
        result = paperless(store, args.directory, args.apply)
        print(result)
        if args.apply and result["skipped"]:
            sys.exit(1)
    if args.cmd == "scan":
        results = scan(
            store, args.directory, consume=args.consume, test_directory=args.test_directory
        )
        print(results)
        if any(item[0] is None for item in results):
            sys.exit(1)
    if args.cmd == "process":
        store.reconcile()
        while process_one(store):
            pass


if __name__ == "__main__":
    main()
