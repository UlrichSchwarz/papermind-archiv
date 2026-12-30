"""Backups, moves and the Paperless import must never fail quietly."""

import errno
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pyrage
import pytest
from test_archive import add

import papermind
from archiv import transfer
from archiv.contracts import FileSize
from archiv.core import Archive, checksum
from archiv.transfer import backup, export, paperless, reimport, restore


@pytest.fixture
def keys(tmp_path):
    key = pyrage.x25519.Identity.generate()
    keyfile = tmp_path / "key"
    # age-keygen puts two comment lines in front of the key.
    keyfile.write_text(f"# created: 2026-01-01\n# public key: {key.to_public()}\n{key}\n")
    return str(key.to_public()), keyfile


@pytest.fixture
def synced(monkeypatch):
    inodes = set()
    fsync = os.fsync

    def record(fd):
        inodes.add(os.fstat(fd).st_ino)
        fsync(fd)

    monkeypatch.setattr(os, "fsync", record)
    return inodes


def run(home, *args):
    return subprocess.run(
        [sys.executable, "-m", "archiv", *args],
        env={**os.environ, "ARCHIV_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def derived(home):
    return [p for p in (home / "ableitungen").rglob("*") if p.is_file()]


def record(pk, file, **fields):
    return {
        "model": "documents.document",
        "pk": pk,
        "__exported_file_name__": file,
        "fields": {"title": file, "created": "2026-01-02", "content": "Text", **fields},
    }


def paperless_export(folder, *records, **files):
    folder.mkdir()
    for name, text in files.items():
        (folder / f"{name}.txt").write_text(text)
    (folder / "manifest.json").write_text(json.dumps(records))
    return folder


def test_results_reach_the_disk_before_the_database_names_them(store, tmp_path, synced):
    add(store)
    files = derived(store.home)
    assert files and all(p.stat().st_ino in synced for p in files)
    export(store, tmp_path / "export")
    synced.clear()
    reimport(tmp_path / "export", tmp_path / "copy")
    files = [*derived(tmp_path / "copy"), *(tmp_path / "copy" / "originale").iterdir()]
    assert all(p.stat().st_ino in synced for p in files)


def test_paperless_copy_reaches_the_disk(store, tmp_path, synced):
    item = record(1, "a.txt") | {"__exported_archive_name__": "b.txt"}
    paperless(store, paperless_export(tmp_path / "in", item, a="eins", b="zwei"), True)
    assert all(p.stat().st_ino in synced for p in derived(store.home))


def test_damaged_file_is_named(store, tmp_path, keys):
    add(store)
    damaged = next(p for p in derived(store.home) if p.suffix == ".jpg")
    damaged.write_bytes(b"")
    with pytest.raises(ValueError, match=damaged.name):
        backup(store, tmp_path / "backup.age", keys[0])


def test_backup_writes_a_proof_and_restores(store, tmp_path, keys):
    add(store)
    target = tmp_path / "backup.age"
    backup(store, target, keys[0])
    proof = tmp_path / "backup.age.sha256"
    assert proof.read_text() == f"{checksum(target)}  backup.age\n"
    files = {"legacy.agekey": keys[1].read_bytes()}
    assert papermind.restore(files, target, tmp_path / "a") == 1
    proof.write_text("0" * 64)
    with pytest.raises(ValueError):
        papermind.restore(files, target, tmp_path / "b")
    proof.unlink()
    assert papermind.restore(files, target, tmp_path / "b") == 1
    assert restore(target, tmp_path / "c", keys[1]) == 1


def test_backup_without_hard_links(store, tmp_path, keys, monkeypatch):
    add(store)

    def refuse(source, target):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(os, "link", refuse)
    backup(store, tmp_path / "backup.age", keys[0])
    assert restore(tmp_path / "backup.age", tmp_path / "copy", keys[1]) == 1


def test_backup_checks_the_free_space_first(store, tmp_path, keys, monkeypatch):
    add(store)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=1024))
    monkeypatch.setattr(transfer.tarfile, "open", lambda *a: pytest.fail("Sicherung begonnen"))
    with pytest.raises(ValueError, match="Speicherplatz"):
        backup(store, tmp_path / "backup.age", keys[0])


def test_restored_archive_uses_the_journal_again(store, tmp_path, keys):
    add(store)
    backup(store, tmp_path / "backup.age", keys[0])
    restore(tmp_path / "backup.age", tmp_path / "copy", keys[1])
    with Archive(tmp_path / "copy").connect() as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_backup_of_a_newer_version_is_refused(store, tmp_path, keys):
    db = sqlite3.connect(store.db)
    db.execute("PRAGMA user_version=6")
    db.close()
    backup(store, tmp_path / "backup.age", keys[0])
    with pytest.raises(ValueError, match="neuere"):
        restore(tmp_path / "backup.age", tmp_path / "copy", keys[1])
    assert not (tmp_path / "copy").exists()


@pytest.mark.parametrize("command", [("verify",), ("export", "out"), ("backup", "out", "age1pq1x")])
def test_wrong_folder_is_not_an_empty_archive(tmp_path, command):
    home = tmp_path / "vertippt"
    r = run(home, *[str(tmp_path / a) if a == "out" else a for a in command])
    assert r.returncode and "Datenbank fehlt." in r.stderr
    assert not home.exists() and not (tmp_path / "out").exists()


def test_revoking_an_unknown_agent_fails(store):
    r = run(store.home, "revoke", "Tippfehler")
    assert r.returncode and "Kein Agent mit diesem Namen." in r.stderr


def test_paperless_continues_after_a_conflict(store, tmp_path):
    taken = add(store, b"vorhanden", "a.txt")
    store.save(taken["id"], {"title": "Eigener Titel"}, taken["revision"], "filed", "")
    source = paperless_export(
        tmp_path / "in",
        record(1, "a.txt"),
        record(2, "b.txt"),
        record(3, "c.txt"),
        record(4, "d.txt"),
        a="vorhanden",
        b="",
        c="neu",
        d="neu",
    )
    with (source / "b.txt").open("wb") as f:
        f.truncate(FileSize().bytes + 1)
    expected = [1, 2, 4]
    dry = paperless(store, source)
    assert [s["id"] for s in dry["skipped"]] == expected and dry["imported"] == 0
    for imported, existing in ((1, 0), (0, 1)):
        result = paperless(store, source, True)
        assert [s["id"] for s in result["skipped"]] == expected
        assert (result["imported"], result["existing"]) == (imported, existing)
    assert store.detail(taken["id"])["title"] == "Eigener Titel"
    assert run(store.home, "paperless", str(source)).returncode == 0
    r = run(store.home, "paperless", str(source), "--apply")
    assert r.returncode == 1 and "100 MB" in r.stdout


def test_paperless_names_what_it_leaves_out(store, tmp_path):
    source = paperless_export(
        tmp_path / "in",
        record(1, "a.txt"),
        {"model": "documents.note", "pk": 1, "fields": {}},
        {"model": "documents.note", "pk": 2, "fields": {}},
        {"model": "documents.customfieldinstance", "pk": 1, "fields": {}},
        {"model": "auth.user", "pk": 1, "fields": {}},
        a="Text",
    )
    for apply in (False, True):
        assert paperless(store, source, apply)["ignored"] == {"Notizen": 2, "Eigene Felder": 1}
