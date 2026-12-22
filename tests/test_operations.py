import hashlib
import time
from io import BytesIO

import pytest
from test_archive import TEXT, add, document

from archiv.core import Archive
from archiv.processing import process_one
from archiv.scanner import scan
from archiv.search import search
from archiv.transfer import verify


def test_recovery(store):
    data = document()
    path = store.home / "originale" / (hashlib.sha256(data).hexdigest() + ".pdf")
    path.write_bytes(data)
    other = Archive(store.home)
    other.reconcile()
    assert verify(other.home) == 1
    assert other.detail(1)["job"] == "quarantine"
    assert other.ingest(BytesIO(data), "zugang.pdf") == (1, "Duplikat")
    with other.connect(True) as db:
        db.execute("UPDATE jobs SET state='working',claimed=?", (time.time() - 800,))
    assert process_one(other)
    assert other.detail(1)["job"] == "done"
    with pytest.raises(RuntimeError):
        scan(other, other.home / "nicht-vorhanden")
    with other.connect() as db:
        assert search(db, "Stromlieferung")["total"] == 1


def test_missing_text_and_unknown_date(store):
    import pymupdf as pdf

    doc = pdf.open()
    doc.new_page()
    d = add(store, doc.tobytes())
    assert d["pages"][0]["warning"] == "Kein lesbarer Text"
    with store.connect() as db:
        assert search(db, year="unknown")["total"] == 1


def test_rules(store):
    with store.connect(True) as db:
        db.execute(
            "INSERT INTO rules(phrase,field,value,auto,active) VALUES ('Stromlieferung','tags','Energie',1,1)"
        )
    d = add(store)
    assert d["state"] == "filed" and d["confirmed"] and "Energie" in d["tags"]
    conflict = add(store, document(TEXT + "\nRechnungsdatum: 27.01.2026"))
    assert conflict["state"] == "inbox" and conflict["warning"]
    assert conflict["similar"] == [d["id"]]


def test_old_version_remains_on_failed_ocr(store, monkeypatch):
    d = add(store)
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='queued'")

    def fail(*args, **kwargs):
        raise ValueError("Keine OCR möglich")

    monkeypatch.setattr("archiv.processing.sandbox", fail)
    process_one(store)
    assert store.detail(d["id"])["version"] == 1
    with store.connect() as db:
        assert search(db, "Stromlieferung")["total"] == 1


def test_repeated_original_after_restart(store):
    orig = document()
    d = add(store, orig)
    restored = Archive(store.home)
    restored.reconcile()
    assert restored.ingest(BytesIO(orig), "Neuer Dateiname.pdf") == (d["id"], "Duplikat")
    assert not process_one(restored)
    assert verify(restored.home) == 1


def test_source_changed_during_copy(store, monkeypatch):
    folder = store.home / "testeingang"
    folder.mkdir()
    p = folder / "Dokument.pdf"
    p.write_bytes(document())
    old = time.time() - 400
    import os

    os.utime(p, (old, old))
    next_file = document("Anderer Beleg")
    orig = store.ingest

    def changed(*args, **kwargs):
        result = orig(*args, **kwargs)
        p.write_bytes(next_file)
        return result

    monkeypatch.setattr(store, "ingest", changed)
    result = scan(store, folder, test_directory=True, consume=True)
    assert result[0][0] is None
    assert p.read_bytes() == next_file
    assert verify(store.home) == 1


def test_manual_confirmation_requires_intact_original(store):
    d = add(store, b"saved but not a pdf")
    assert d["job"] == "error"
    store.save(d["id"], d, d["revision"])
    assert store.detail(d["id"])["job"] == "done"
    d = add(store, b"invalid")
    with store.connect() as db:
        source = store.original(db, d["id"])
    source.chmod(0o600)
    source.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="Sicherung"):
        store.save(d["id"], d, d["revision"])
    assert store.detail(d["id"])["job"] == "error"


def test_private_photo_caption(store, tmp_path):
    import json

    from archiv.core import change_description
    from archiv.transfer import export

    d = add(store)
    i = d["id"]
    store.save(i, d, d["revision"])
    with store.connect(True) as db:
        change_description(db, i, "Holzbalken und Dachfenster", "KI-Mac")
        db.execute("INSERT INTO clients VALUES ('reader','test')")
        db.execute("INSERT INTO grants VALUES ('reader',?,1)", (i,))
    with store.connect() as db:
        assert search(db, view="photos")["total"] == 1
        assert search(db, "Stadtwerke Dachfenster")["total"] == 1
        assert search(db, "Dachfenster", client="reader")["total"] == 0
    d = store.detail(i)
    assert d["description_source"] == "KI-Mac"
    store.save(i, {**d, "description": "Heizungsrohre"}, d["revision"])
    assert store.detail(i)["description_source"] == "Manuell"
    with store.connect() as db:
        assert search(db, "Dachfenster")["total"] == 0
        assert search(db, "Heizungsrohre")["total"] == 1
    export(store, tmp_path / "out")
    assert (
        json.loads((tmp_path / "out/dokumente.json").read_text())[0]["description"]
        == "Heizungsrohre"
    )


def test_private_document_summary(store, tmp_path):
    import json

    from archiv.core import change_summary
    from archiv.transfer import export

    d = add(store)
    i = d["id"]
    store.save(i, d, d["revision"])
    with store.connect(True) as db:
        change_summary(db, i, "Holzbalken und Dachfenster", "KI-Mac")
        db.execute("INSERT INTO clients VALUES ('reader','test')")
        db.execute("INSERT INTO grants VALUES ('reader',?,1)", (i,))
    with store.connect() as db:
        assert search(db, view="summaries")["total"] == 1
        assert search(db, "Stadtwerke Dachfenster")["total"] == 1
        assert search(db, "Dachfenster", client="reader")["total"] == 0
    d = store.detail(i)
    assert d["summary_source"] == "KI-Mac"
    store.save(i, {**d, "summary": "Heizungsrohre"}, d["revision"])
    assert store.detail(i)["summary_source"] == "Manuell"
    with store.connect() as db:
        assert search(db, "Dachfenster")["total"] == 0
        assert search(db, "Heizungsrohre")["total"] == 1
    export(store, tmp_path / "out")
    assert (
        json.loads((tmp_path / "out/dokumente.json").read_text())[0]["summary"] == "Heizungsrohre"
    )


def test_ocr_deadlines(tmp_path, monkeypatch):
    import subprocess

    from archiv import extract, isolation

    assert extract.ocr_timeout(1) == 240
    assert extract.ocr_timeout(200) == 4220
    for invalid in [0, 201]:
        with pytest.raises(ValueError):
            extract.ocr_timeout(invalid)

    def expire(cmd, **kwargs):
        assert kwargs["timeout"] == 620
        raise subprocess.TimeoutExpired(cmd, 620)

    monkeypatch.setattr(extract.subprocess, "run", expire)
    with pytest.raises(ValueError, match="Zeitlimit der Texterkennung.*620 Sekunden"):
        extract.run_ocr(["ocrmypdf"], 20)
    skipped = subprocess.CompletedProcess(
        [], 0, stderr=b"[tesseract] took too long to OCR - skipping"
    )
    monkeypatch.setattr(extract.subprocess, "run", lambda *a, **kw: skipped)
    with pytest.raises(ValueError, match="Zeitlimit.*einzelne Seite"):
        extract.run_ocr(["ocrmypdf"], 1)

    count = tmp_path / "page-count"
    assert isolation.document_timeout(tmp_path) == 300
    for value in ("0", "201", "99999", "abc"):
        count.write_text(value)
        assert isolation.document_timeout(tmp_path) == 300
    count.unlink()
    count.symlink_to(tmp_path / "other")
    (tmp_path / "other").write_text("90")
    assert isolation.document_timeout(tmp_path) == 300
    count.unlink()
    count.write_text("20")
    assert isolation.document_timeout(tmp_path) > 2 * extract.ocr_timeout(10) + 10 * 20

    clock = [0]
    beats = []
    monkeypatch.setattr(isolation.time, "monotonic", lambda: clock[0])

    class Slow:
        def wait(self, timeout):
            clock[0] += timeout
            if clock[0] < 600:
                raise subprocess.TimeoutExpired("test", timeout)

    isolation.wait_for_job(Slow(), tmp_path, None, lambda: beats.append(clock[0]))
    assert beats == list(range(60, 600, 60))
    clock[0] = 0
    with pytest.raises(subprocess.TimeoutExpired):
        isolation.wait_for_job(Slow(), tmp_path, 25, None)
    assert clock[0] == 25
