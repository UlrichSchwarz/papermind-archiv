"""IMAP mailboxes, explicit rules. No actions until every selected item is verified."""

import fcntl
import hashlib
import imaplib
import json
import os
import re
import secrets
import ssl
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from pathlib import Path

from cryptography.fernet import Fernet

from . import vault as owner_vault
from .core import Archive, checksum
from .isolation import read_file, sandbox


def ingest_message(store, raw, rule):
    if not 0 < len(raw) <= 40 * 1024**2:
        raise ValueError("Mailgröße außerhalb des Limits.")
    key = "IMAP/" + hashlib.sha256(raw).hexdigest() + "/" + str(int(rule["order"]))
    with tempfile.TemporaryDirectory(dir=store.home / "tmp") as tmp:
        folder = Path(tmp)
        src = folder / "input.eml"
        src.write_bytes(raw)
        sandbox(folder, src, unpack=True)
        data = json.loads(read_file(folder / "mail.json", 1024**2))
        meta = data["meta"]
        if rule.get("subject", "").casefold() not in meta["title"].casefold():
            return "skip"
        patterns = [s.strip().casefold() for s in (rule.get("include") or "*").split(",")]
        items = []
        damaged = []
        if rule["scope"] in (2, 3):
            items.append((src, "Nachricht.eml", 0))
        if rule["scope"] in (1, 3):
            for i, name in enumerate(data["files"], 1):
                wanted = any(fnmatchcase(name.casefold(), p) for p in patterns)
                # A damaged message can hide any file the rule asks for.
                if i in data["damaged"] and (wanted or name.lower().endswith(".eml")):
                    damaged.append(name)
                elif wanted:
                    items.append((folder / f"part-{i}", Path(name).name, i))
        if not items and not damaged:
            return "skip"
        ready = True
        blocked = False
        for path, name, number in items:
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError("Unsicherer Mailanhang.")
            source = key + "/" + str(number)
            digest = checksum(path)
            if not number and digest != hashlib.sha256(raw).hexdigest():
                raise ValueError("Mail verändert.")
            with store.connect() as db:
                row = db.execute("select doc,sha from imports where source=?", (source,)).fetchone()
                # It is in the vault now and must not return to the archive in plain text.
                moved = owner_vault.erased(db, digest)
            if moved:
                continue
            if row:
                doc = row[0]
                if row[1] != digest:
                    raise ValueError("Mailzuordnung geändert.")
            else:
                values = dict(
                    meta,
                    kind=rule.get("kind") or ("" if number else "E-Mail"),
                    tags=rule.get("tags", []),
                )
                with path.open("rb") as stream:
                    # Recurring attachments must not return after the user removed them.
                    doc, _ = store.ingest(
                        stream, name, source, expected=digest, mail_meta=values, revive=False
                    )
            with store.connect() as db:
                job = db.execute("select state from jobs where doc=?", (doc,)).fetchone()
                removed = db.execute("select 1 from trash where doc=?", (doc,)).fetchone()
                if checksum(store.original(db, doc)) != digest:
                    raise ValueError("Originalprüfung fehlgeschlagen.")
                # A document in the trash was decided by the user and needs no further attempt.
                if not removed and (not job or job[0] != "done"):
                    ready = False
                    blocked |= bool(job) and job[0] in ("error", "quarantine")
        if damaged:
            raise ValueError("Anhang nicht eindeutig lesbar: " + ", ".join(damaged)[:300])
        return "ready" if ready else "blocked" if blocked else "pending"


def checked(response):
    status, data = response
    if status != "OK":
        raise RuntimeError("IMAP-Anfrage nicht bestätigt.")
    return data


def postponed(store, key):
    """Fixed-width due time first, so that expired entries can be removed by comparison."""
    with store.connect() as db:
        row = db.execute("select value from settings where key=?", (key,)).fetchone()
    due, count, kind = row[0].split("/") if row else (0, 0, "")
    return int(due) > time.time(), int(count), kind


def postpone(store, key, count, kind):
    due = int(time.time()) + (600, 3600, 21600)[min(count, 2)]
    with store.connect(True) as db:
        db.execute(
            "insert or replace into settings values(?,?)", (key, f"{due:012d}/{count + 1}/{kind}")
        )


def poll(store, client, rules, *, ack=False, mailbox=""):
    checked(client.select("INBOX", readonly=not ack))
    counts = {"skip": 0, "pending": 0, "ready": 0, "errors": 0, "blocked": 0}
    validity = client.response("UIDVALIDITY")[1][0] if hasattr(client, "response") else None
    for rule in sorted(rules, key=lambda r: r["order"]):
        if not rule.get("active", True):
            continue
        days = int(rule["days"])
        if not 1 <= days <= 365:
            raise ValueError("Ungültiger Abrufzeitraum.")
        since = datetime.now(UTC) - timedelta(days=days)
        date = f"{since.day:02}-{['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][since.month - 1]}-{since.year}"
        flag = rule.get("keyword", "")
        if rule["action"] == 3:
            criterion = "UNSEEN"
            mark = r"(\Seen)"
        elif rule["action"] == 5 and re.fullmatch("[a-zA-Z0-9_-]+", flag):
            criterion = "UNKEYWORD " + flag
            mark = "(" + flag + ")"
        else:
            raise ValueError("Nicht unterstützte Mailaktion.")
        ids = checked(client.uid("SEARCH", None, "SINCE", date, criterion))[0].split()
        namespace = hashlib.sha256(
            mailbox.encode() + json.dumps(rule, sort_keys=True).encode() + b"/" + (validity or b"")
        ).hexdigest()
        for uid in ids:
            cache = "mail-ignore/" + namespace + "/" + uid.decode("ascii")
            if validity:
                with store.connect() as db:
                    if db.execute("select 1 from settings where key=?", (cache,)).fetchone():
                        counts["skip"] += 1
                        continue
            # Do not download a message again every few minutes when nothing can have changed.
            retry = "mail-retry/" + namespace + "/" + uid.decode("ascii")
            waiting, tries, kind = postponed(store, retry)
            if validity and waiting:
                counts[kind] += 1
                continue
            try:
                info = checked(client.uid("FETCH", uid, "(RFC822.SIZE)"))[0]
                size = int(re.search(rb"RFC822.SIZE (\d+)", info)[1])
                if size > 40 * 1024**2:
                    raise ValueError("Nachricht zu groß.")
                raw = checked(client.uid("FETCH", uid, "(BODY.PEEK[])"))[0][1]
                # Some servers only estimate the size. imaplib itself checks the announced length.
                if not isinstance(raw, bytes) or not raw:
                    raise ValueError("Abruf unvollständig.")
                status = ingest_message(store, raw, rule)
                if validity and status == "skip":
                    with store.connect(True) as db:
                        db.execute(
                            "insert or replace into settings values(?,date('now','+35 days'))",
                            (cache,),
                        )
                if ack and status == "ready":
                    checked(client.uid("STORE", uid, "+FLAGS.SILENT", mark))
                counts[status] += 1
                if validity and status == "blocked":
                    postpone(store, retry, tries, "blocked")
                elif tries:
                    with store.connect(True) as db:
                        db.execute("delete from settings where key=?", (retry,))
            except (OSError, imaplib.IMAP4.abort):
                # The connection or the storage failed. In case this message is the reason,
                # the next run starts with the one after it.
                counts["errors"] += 1
                if validity:
                    postpone(store, retry, tries, "errors")
                return counts
            except (ValueError, RuntimeError, IndexError, TypeError, imaplib.IMAP4.error):
                counts["errors"] += 1
                if validity:
                    postpone(store, retry, tries, "errors")
    return counts


def vault():
    folder = Path(os.environ["PAPERMIND_MAIL"])
    key = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "mail.key"
    return folder / "accounts.enc", Fernet(key.read_bytes())


def accounts():
    path, cipher = vault()
    return json.loads(cipher.decrypt(path.read_bytes()))


def write_accounts(data):
    path, cipher = vault()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(cipher.encrypt(json.dumps(data).encode()))
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


@contextmanager
def locked():
    path, _ = vault()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def connect(cfg):
    return imaplib.IMAP4_SSL(cfg["host"], 993, ssl_context=ssl.create_default_context(), timeout=20)


def visible_rule(rule):
    return {
        "order": rule["order"],
        "active": rule.get("active", True),
        "scope": rule["scope"],
        "action": rule["action"],
        "days": rule["days"],
        "subject": rule.get("subject") or "",
        "include": rule.get("include") or "*",
        "keyword": rule.get("keyword") or "",
        "kind": rule.get("kind") or "",
        "tags": rule.get("tags") or [],
    }


def save_rule(item):
    with locked():
        boxes = accounts()
        box = boxes.get(item["id"])
        if not box or box["revision"] != item["revision"]:
            raise ValueError("Das Postfach wurde geändert. Bitte Seite neu laden.")
        rules = box["rules"]
        rule = item["rule"]
        if rule["action"] == 5:
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", rule["keyword"]):
                raise ValueError(
                    "Kennzeichen mit Buchstaben A–Z, Ziffern, Bindestrich oder Unterstrich eingeben."
                )
        else:
            rule["keyword"] = ""
        if rule["scope"] != 2 and not all(s.strip() for s in rule["include"].split(",")):
            raise ValueError("Dateimuster angeben. Ein Stern erlaubt alle Anhänge.")
        if rule["order"] is None:
            rule["order"] = max(r["order"] for r in rules) + 1
            rules.append(rule)
        else:
            existing = next((r for r in rules if r["order"] == rule["order"]), None)
            if existing is None:
                raise ValueError("Regel nicht gefunden. Bitte neu laden.")
            previous = visible_rule(existing)
            existing.update({k: v for k, v in rule.items() if previous[k] != v})
        box["revision"] = secrets.token_hex(16)
        write_accounts(boxes)


def configure(action, item):
    with locked():
        data = accounts()
        uid = item["id"]
        old = data.get(uid)
        if uid and (not old or old["revision"] != item["revision"]):
            raise ValueError("Das Konto wurde geändert. Bitte Seite neu laden.")
        if action == "delete":
            if not old or old["mode"] == "active":
                raise ValueError("Bitte zuerst den Abruf pausieren.")
            del data[uid]
            write_accounts(data)
            return
        host = item["host"].strip().lower()
        user = item["user"].strip()
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", host)
            or not user
            or any(c in user + item["password"] for c in "\r\n\0")
        ):
            raise ValueError("Servername und Zugangsdaten prüfen.")
        same = old and (host, user) == (old["host"].lower(), old["user"])
        password = item["password"] or (old["password"] if same else "")
        if not password:
            raise ValueError("Bei einem neuen Zugang bitte das App-Passwort eingeben.")
        if any(
            other != uid and (host, user) == (v["host"].lower(), v["user"])
            for other, v in data.items()
        ):
            raise ValueError("Dieses Postfach ist bereits eingerichtet.")
        cfg = dict(
            old or {},
            host=host,
            user=user,
            password=password,
            port=993,
            revision=secrets.token_hex(16),
            mode="active" if item["active"] else "paused",
        )
        if not old:
            cfg["rules"] = [
                {
                    "order": 1,
                    "scope": item["scope"],
                    "action": 3,
                    "days": item["days"],
                    "subject": item["subject"].strip(),
                    "include": item["include"].strip() or "*",
                }
            ]
        if action == "test" or item["active"]:
            try:
                with connect(cfg) as client:
                    checked(client.login(user, password))
                    checked(client.select("INBOX", readonly=True))
            except Exception:  # noqa: BLE001 - never return mail data
                raise ValueError(
                    "Verbindung fehlgeschlagen. IMAP-Freigabe, Server, Benutzername und App-Passwort prüfen."
                ) from None
        if action == "save":
            data[uid or secrets.token_hex(16)] = cfg
            write_accounts(data)


def report(store, uid, text):
    with store.connect(True) as db:
        for key in ("mail_status", "mail_status/" + uid):
            db.execute(
                "insert or replace into settings values(?,datetime('now') || ' UTC · ' || ?)",
                (key, text),
            )


def main():
    os.umask(0o077)
    if os.getenv("PAPERMIND_MAIL"):
        boxes = accounts()
    else:
        boxes = {
            "legacy": json.loads(
                (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "mail.json").read_text()
            )
        }
    store = Archive()
    with store.connect(True) as db:
        db.execute("delete from settings where key like 'mail-ignore/%' and value<date('now')")
        db.execute(
            "delete from settings where key like 'mail-retry/%' and value<?",
            (f"{int(time.time()) - 35 * 86400:012d}",),
        )
    failed = False
    for uid, cfg in boxes.items():
        if cfg["mode"] != "active":
            continue
        if os.getenv("PAPERMIND_MAIL") and accounts().get(uid) != cfg:
            continue
        report(store, uid, "Abruf gestartet")
        try:
            with connect(cfg) as client:
                checked(client.login(cfg["user"], cfg["password"]))
                # Another server or user reuses message numbers.
                mailbox = "" if uid == "legacy" else "/".join((uid, cfg["host"], cfg["user"]))
                counts = poll(store, client, cfg["rules"], ack=True, mailbox=mailbox)
            text = f"{counts['ready']} übernommen · {counts['pending']} in Bearbeitung"
            if counts["blocked"]:
                text = (
                    f"{counts['blocked']} Nachricht(en) mit einem Dokument, das deine Hilfe braucht. "
                    "Öffne dafür den Eingang. · Technisch: " + text
                )
            if counts["errors"]:
                text = text.replace(" · Technisch: ", " · ")
                text = (
                    "Einige Nachrichten konnten nicht gelesen werden. Sie bleiben im Postfach, "
                    "Papermind versucht es weiter. · Technisch: "
                    f"{counts['errors']} Fehler · {text}"
                )
            failed |= bool(counts["errors"])
        except Exception as exc:  # noqa: BLE001 - never return mail data
            failed = True
            text = (
                "Der Abruf hat nicht geklappt. Prüfe die Internetverbindung, das App-Passwort "
                "und die Importregeln. · Technisch: " + type(exc).__name__
            )
        report(store, uid, text)
    return int(failed)


if __name__ == "__main__":
    try:
        result = main()
    except Exception:  # noqa: BLE001 - never return mail data
        raise SystemExit("Mailabruf fehlgeschlagen.") from None
    raise SystemExit(result)
