"""Portable export, encrypted archive snapshots and offline Paperless import."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

import pyrage

from .core import activate, checksum, event, label, sync_dir, tags, update_meta
from .filters import ZONE
from .vault import erased


def file_inside(root, raw):
    if not raw or Path(raw).is_absolute():
        raise ValueError("Relativer Dateipfad erforderlich.")
    p = (root / raw).resolve(strict=True)
    if not p.is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError("Ungültiger Archivpfad.")
    return p


def snapshot(store, work):
    snap = work / "archiv.sqlite"
    with store.connect() as db:
        target = sqlite3.connect(snap)
        try:
            db.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            files = target.execute("SELECT path,sha FROM files ORDER BY doc").fetchall()
            files += target.execute("SELECT path,sha FROM vault_files ORDER BY id").fetchall()
        finally:
            target.close()
    return snap, files


def verify(home):
    home = Path(home)
    if not (home / "archiv.sqlite").is_file():
        raise ValueError("Datenbank fehlt.")
    db = sqlite3.connect((home / "archiv.sqlite").as_uri() + "?mode=ro", uri=True)
    try:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("Datenbankprüfung fehlgeschlagen.")
        if db.execute("""SELECT count(*) FROM documents d WHERE NOT EXISTS(
          SELECT 1 FROM files WHERE role='original' AND doc=d.id AND sha=d.sha)""").fetchone()[0]:
            raise ValueError("Unvollständige Originale.")
        files = db.execute("SELECT path,sha FROM files").fetchall()
        # Missing in backups from before the vault existed.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='vault_files'").fetchone():
            files += db.execute("SELECT path,sha FROM vault_files").fetchall()
        for path, sha in files:
            if checksum(file_inside(home, path)) != sha:
                raise ValueError("Dateiprüfung fehlgeschlagen: " + path)
        return db.execute("SELECT count(*) FROM documents").fetchone()[0]
    finally:
        db.close()


def export(store, target):
    target = Path(target).absolute()
    if target.is_relative_to(store.home):
        raise ValueError("Export außerhalb des Datenverzeichnisses ablegen.")
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=store.home / "tmp") as work:
        snap, files = snapshot(store, Path(work))
        db = sqlite3.connect(snap)
        db.row_factory = sqlite3.Row
        try:
            for path, sha in files:
                source = file_inside(store.home, path)
                out = target / path
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, out)
                if checksum(out) != sha:
                    raise ValueError("Exportprüfung fehlgeschlagen.")
            with (target / "dokumente.json").open("x") as f:
                f.write("[")
                for i, row in enumerate(db.execute("SELECT * FROM documents ORDER BY id")):
                    item = dict(row)
                    if i:
                        f.write(",")
                    item["tags"] = tags(db, row["id"])
                    item["job"] = db.execute(
                        "select state from jobs where doc=?", (row["id"],)
                    ).fetchone()[0]
                    removed = db.execute(
                        "select removed from trash where doc=?", (row["id"],)
                    ).fetchone()
                    if removed:
                        item["removed"] = removed[0]
                    summary = db.execute(
                        "SELECT body,source FROM summaries_fts WHERE rowid=?", (row["id"],)
                    ).fetchone()
                    if summary:
                        item["summary"], item["summary_source"] = tuple(summary)
                    photo = db.execute(
                        "SELECT body,source FROM photos_fts WHERE rowid=?", (row["id"],)
                    ).fetchone()
                    if photo:
                        item["description"], item["description_source"] = tuple(photo)
                    known = db.execute(
                        "SELECT modified,made,altered FROM file_dates WHERE doc=?", (row["id"],)
                    ).fetchone()
                    if known:
                        item["file_dates"] = dict(known)
                    legacy = db.execute(
                        "SELECT body FROM legacy_text WHERE doc=?", (row["id"],)
                    ).fetchone()
                    if legacy:
                        item["paperless_text"] = legacy[0]
                    for name in ("files", "pages", "suggestions"):
                        item[name] = [
                            dict(r)
                            for r in db.execute(
                                "SELECT * FROM " + name + " WHERE doc=?", (row["id"],)
                            )
                        ]
                    json.dump(item, f, ensure_ascii=False, indent=2)
                f.write("]")
            (target / "manifest.json").write_text(
                json.dumps({"format": 1, "sha256": checksum(target / "dokumente.json")})
            )
        finally:
            db.close()


def age_tool(name="age"):
    for base in (Path("/usr/local/lib/papermind-pq"), Path.home() / ".config/dokumentenarchiv/pq/bin"):
        if (base / name).is_file():
            return str(base / name)
    cmd = shutil.which(name)
    if cmd:
        return cmd
    raise RuntimeError("age mit Unterstützung für Post-Quanten-Schlüssel fehlt.")


def x25519_identity(text):
    """Accept the bare key and the file of age-keygen, which starts with comments."""
    lines = (line.strip() for line in text.splitlines())
    key = next((line for line in lines if line.startswith("AGE-SECRET-KEY-1")), "")
    return pyrage.x25519.Identity.from_str(key)


def keygen(target):
    """Create a fresh hybrid identity without printing the secret."""
    subprocess.run(
        [age_tool("age-keygen"), "-pq", "-o", str(Path(target).absolute())],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    public = subprocess.check_output(
        [age_tool("age-keygen"), "-y", str(Path(target).absolute())],
        stderr=subprocess.DEVNULL,
        text=True,
    ).strip()
    if not public.startswith("age1pq1"):
        raise ValueError("Kein hybrider Empfänger")
    return public


def backup(store, target, recipient):
    target = Path(target).absolute()
    if target.exists() or target.is_relative_to(store.home):
        raise ValueError("Neues Sicherungsziel außerhalb des Archivs wählen.")
    recipient = recipient.strip()
    key = None if recipient.startswith("age1pq1") else pyrage.x25519.Recipient.from_str(recipient)
    with tempfile.TemporaryDirectory(dir=store.home / "tmp") as work:
        work = Path(work)
        snap, files = snapshot(store, work)
        # The unencrypted copy and the result exist side by side for a moment.
        size = sum(file_inside(store.home, path).stat().st_size for path, _ in files)
        size += snap.stat().st_size + 64 * 1024**2
        same = work.stat().st_dev == target.parent.stat().st_dev
        for folder, need in ((work, size * (1 + same)), (target.parent, size)):
            if shutil.disk_usage(folder).free < need:
                raise ValueError(
                    f"Zu wenig freier Speicherplatz in {folder.parent if folder == work else folder}."
                    f" Benötigt werden etwa {need // 1024**2} MiB."
                )
        with tarfile.open(work / "snapshot.tar", "w") as tar:
            tar.add(snap, arcname="archiv.sqlite")
            for path, sha in files:
                src = file_inside(store.home, path)
                if checksum(src) != sha:
                    raise ValueError("Abbruch wegen falscher Prüfsumme: " + path)
                tar.add(src, arcname=path, recursive=False)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            tmpfile = Path(tmp) / "backup.age"
            with (work / "snapshot.tar").open("rb") as f, tmpfile.open("xb") as out:
                if key is None:
                    subprocess.run(
                        [age_tool(), "-r", recipient],
                        stdin=f,
                        stdout=out,
                        stderr=subprocess.DEVNULL,
                        check=True,
                    )
                else:
                    pyrage.encrypt_io(f, out, [key])
                out.flush()
                os.fsync(out.fileno())
            proof = Path(tmp) / "proof"
            proof.write_text(f"{checksum(tmpfile)}  {target.name}\n")
            sync_dir(proof)
            try:
                os.link(tmpfile, target)
            except FileExistsError:
                raise
            except OSError:
                # Network shares and exFAT know no hard links.
                if target.exists():
                    raise
                tmpfile.rename(target)
            proof.rename(str(target) + ".sha256")
            sync_dir(target.parent)


def restore(source, target, keyfile):
    with Path(source).open("rb") as stream:
        hybrid = stream.readline(64) == b"age-encryption.org/v1\n" and stream.readline(
            4096
        ).startswith(b"-> mlkem768x25519 ")
    target = Path(target).absolute()
    if target.exists():
        raise ValueError("Nur in ein neues Verzeichnis wiederherstellen.")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        tmp = Path(tmp)
        home = tmp / "archive"
        home.mkdir(mode=0o700)
        with Path(source).open("rb") as f, (tmp / "snapshot.tar").open("xb") as out:
            if hybrid:
                subprocess.run(
                    [age_tool(), "-d", "-i", str(Path(keyfile).absolute())],
                    stdin=f,
                    stdout=out,
                    check=True,
                    stderr=subprocess.DEVNULL,
                )
            else:
                key = x25519_identity(Path(keyfile).read_text())
                pyrage.decrypt_io(f, out, [key])
        with tarfile.open(tmp / "snapshot.tar", "r") as tar:
            for entry in tar:
                if not entry.isfile() or not (
                    entry.name == "archiv.sqlite"
                    or entry.name.startswith(("originale/", "ableitungen/", "tresor/"))
                ):
                    raise ValueError("Ungültiger Sicherungsinhalt.")
                tar.extract(entry, home, filter="data")
        n = verify(home)
        db = sqlite3.connect(home / "archiv.sqlite")
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] > 5:
                raise ValueError("Die Sicherung benötigt eine neuere Programmversion.")
            with db:
                db.execute("UPDATE jobs SET state='queued' WHERE state='working'")
        finally:
            db.close()
        home.rename(target)
    return n


def validate_export(p, expected):
    if expected:
        algorithm = {32: "md5", 40: "sha1", 64: "sha256"}.get(len(expected))
        if not algorithm:
            raise ValueError("Unbekannte Prüfsumme im Export.")
        with p.open("rb") as f:
            if hashlib.file_digest(f, algorithm).hexdigest() != expected.lower():
                raise ValueError("Prüfsumme im Export stimmt nicht.")


def local_day(created):
    """Older Paperless versions export a UTC timestamp, newer ones a plain date."""
    if not created:
        return ""
    stamp = datetime.fromisoformat(created)
    return (stamp.astimezone(ZONE) if stamp.tzinfo else stamp).date().isoformat()


def paperless(store, directory, apply=False):
    base = Path(directory).resolve()
    records = json.loads(file_inside(base, "manifest.json").read_text())
    if not isinstance(records, list):
        raise TypeError("Standardexport mit vollständigem manifest.json verwenden.")
    labels = {}
    categories = {
        "documents.tag": "tag",
        "documents.correspondent": "party",
        "documents.documenttype": "kind",
    }
    docs = []
    for r in records:
        if r["model"] in categories:
            labels[categories[r["model"]], r["pk"]] = r["fields"]["name"]
        elif r["model"] == "documents.document":
            docs.append(r)
    if not docs:
        raise ValueError("Keine Dokumente im Standardmanifest gefunden.")
    if apply:
        with store.connect(True) as db:
            for (category, old_id), name in labels.items():
                label(db, category, name)
                db.execute(
                    "INSERT OR IGNORE INTO legacy_labels VALUES (?,?,?)", (category, old_id, name)
                )
    left_out = {
        "documents.note": "Notizen",
        "documents.customfieldinstance": "Eigene Felder",
        "documents.storagepath": "Speicherpfade",
    }
    result = {
        "documents": len(docs),
        "archives": 0,
        "imported": 0,
        "existing": 0,
        "skipped": [],
        "ignored": dict(Counter(left_out[r["model"]] for r in records if r["model"] in left_out)),
    }
    seen = set()
    limit = store.limit()
    for r in docs:
        f = r["fields"]
        orig = file_inside(base, r["__exported_file_name__"])
        validate_export(orig, f.get("checksum"))
        archive = None
        if r.get("__exported_archive_name__"):
            archive = file_inside(base, r["__exported_archive_name__"])
            validate_export(archive, f.get("archive_checksum"))
            result["archives"] += 1
        meta = {
            "title": f.get("title") or orig.stem,
            "day": local_day(f.get("created")),
            "kind": labels["kind", f["document_type"]] if f.get("document_type") else "",
            "party": labels["party", f["correspondent"]] if f.get("correspondent") else "",
            "tags": [labels["tag", t] for t in f.get("tags", [])],
        }
        sha = checksum(orig)
        with store.connect() as db:
            known = db.execute(
                "SELECT legacy_id,confirmed FROM documents WHERE sha=?", (sha,)
            ).fetchone()
            moved = not known and erased(db, sha)
        reason = ""
        if moved:
            reason = "In den Tresor verschoben."
        elif orig.stat().st_size > limit.bytes:
            reason = f"Datei größer als {limit.megabytes} MB."
        elif sha in seen or (known and known[0] != r["pk"] and (known[0] is not None or known[1])):
            reason = "Original bereits mit anderer Zuordnung vorhanden. Manuell vergleichen."
        if reason:
            result["skipped"].append({"id": r["pk"], "title": meta["title"], "reason": reason})
            continue
        seen.add(sha)
        if not apply:
            continue
        with orig.open("rb") as stream:
            doc, _ = store.ingest(
                stream,
                f.get("original_filename") or orig.name,
                "Paperless",
                trusted=False,
                revive=False,
            )
        with store.connect(True) as db:
            row = db.execute(
                "SELECT legacy_id,confirmed FROM documents WHERE id=?", (doc,)
            ).fetchone()
            if row[0] == r["pk"]:
                result["existing"] += 1
                continue
            if row[0] is not None or row[1]:
                raise ValueError(
                    "Doppelte Originale mit abweichender Zuordnung. Manuell vergleichen."
                )
            if archive:
                dst = store.home / "ableitungen" / str(doc) / "paperless.pdf"
                dst.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(archive, dst)
                if checksum(dst) != checksum(archive):
                    raise ValueError("Archivfassung unvollständig.")
                sync_dir(dst)
                sync_dir(dst.parent)
                db.execute(
                    "INSERT INTO files VALUES (?,?,?,?,?,?)",
                    (
                        doc,
                        "archive",
                        0,
                        str(dst.relative_to(store.home)),
                        checksum(dst),
                        dst.stat().st_size,
                    ),
                )
            update_meta(db, doc, meta, "Paperless")
            old = {
                k: f.get(k)
                for k in (
                    "correspondent",
                    "document_type",
                    "tags",
                    "added",
                    "storage_path",
                    "archive_serial_number",
                    "page_count",
                )
            }
            db.execute(
                "UPDATE documents SET legacy_id=?,legacy_json=?,state='filed' WHERE id=?",
                (r["pk"], json.dumps(old), doc),
            )
            content = f.get("content") or ""
            # A Paperless content field can span many pages without any delimiters.
            # Keep it indexed, but never cite an invented page number for that field.
            if content.strip():
                db.execute("INSERT INTO legacy_text VALUES (?,?)", (doc, content))
                activate(db, doc, 0)
            if archive or orig.suffix.lower() == ".pdf":
                state = "queued" if content.strip() else "quarantine"
            else:
                state = "done"
                db.execute(
                    "UPDATE documents SET warning='Original ohne bestätigte Seitenzuordnung' WHERE id=?",
                    (doc,),
                )
            db.execute("UPDATE jobs SET state=? WHERE doc=?", (state, doc))
            event(db, doc, "Paperless-Übernahme", str(r["pk"]))
            result["imported"] += 1
    return result


def reimport(source, target):
    """Rebuild an empty, offline archive. Never copy credentials or grant access."""
    from .core import Archive, change_description, change_summary, index_metadata

    source = Path(source).resolve(strict=True)
    target = Path(target).absolute()
    if target.exists() or target.is_relative_to(source):
        raise ValueError("Neues Ziel außerhalb des Exports erforderlich.")
    listing = file_inside(source, "dokumente.json")
    manifest = source / "manifest.json"
    if manifest.exists():
        info = json.loads(file_inside(source, "manifest.json").read_text())
        if info["format"] != 1 or checksum(listing) != info["sha256"]:
            raise ValueError("Exportprüfung fehlgeschlagen.")
    records = json.loads(listing.read_text())
    if not isinstance(records, list) or not records:
        raise ValueError("Leerer Export.")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        store = Archive(Path(tmp) / "archiv")
        with store.connect(True) as db:

            def insert(table, row):
                keys = [r[1] for r in db.execute("pragma table_info(" + table + ")")]
                db.execute(
                    "insert into " + table + " values(" + ",".join("?" for _ in keys) + ")",
                    [row[k] for k in keys],
                )

            for item in records:
                doc = item["id"]
                if type(doc) != int or doc < 1:
                    raise ValueError("Ungültige Dokumentnummer.")
                insert("documents", item)
                for table in ("files", "pages", "suggestions"):
                    for row in item[table]:
                        if row["doc"] != doc:
                            raise ValueError("Zuordnung fehlerhaft.")
                        if table == "files":
                            rel = Path(row["path"])
                            if (
                                rel.is_absolute()
                                or ".." in rel.parts
                                or not rel.parts
                                or rel.parts[0] not in ("originale", "ableitungen")
                            ):
                                raise ValueError("Ungültiger Zielpfad.")
                            src = file_inside(source, str(rel))
                            dest = store.home / rel
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            if not dest.exists():
                                with src.open("rb") as stream, dest.open("xb") as out:
                                    shutil.copyfileobj(stream, out)
                                sync_dir(dest)
                                dest.chmod(0o400)
                            if checksum(dest) != row["sha"] or dest.stat().st_size != row["size"]:
                                raise ValueError("Prüfsumme oder Größe abweichend.")
                        insert(table, row)
                for key in ("party", "kind"):
                    label(db, key, item[key])
                for name in item["tags"]:
                    tag = label(db, "tag", name)
                    db.execute(
                        "insert into document_tags values(?,?,?,?)",
                        (doc, tag, "Rückimport", item["confirmed"]),
                    )
                if item.get("paperless_text"):
                    db.execute("insert into legacy_text values(?,?)", (doc, item["paperless_text"]))
                if item.get("file_dates"):
                    # The dates inside the file are read again later, only this one would be lost.
                    db.execute(
                        "insert into file_dates(doc,modified) values(?,?)",
                        (doc, item["file_dates"]["modified"]),
                    )
                change_summary(db, doc, item.get("summary", ""), item.get("summary_source", ""))
                change_description(
                    db, doc, item.get("description", ""), item.get("description_source", "")
                )
                index_metadata(db, doc, item)
                activate(db, doc, item["version"])
                db.execute("update documents set revision=? where id=?", (item["revision"], doc))
                state = item.get("job", "done" if item["version"] else "quarantine")
                db.execute(
                    "insert into jobs(doc,state) values(?,?)",
                    (doc, "done" if state == "done" else "quarantine"),
                )
                if item.get("removed"):
                    db.execute("insert into trash values(?,?)", (doc, item["removed"]))
                event(db, doc, "Rückimport")
        count = verify(store.home)
        if count != len(records) or target.exists():
            raise ValueError("Rückimport nicht vollständig.")
        store.home.rename(target)
        sync_dir(target.parent)
        return count
