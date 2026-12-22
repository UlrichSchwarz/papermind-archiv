from io import BytesIO

import pymupdf
import pytest

from archiv.search import search


def test_gallery(store):
    with pymupdf.open() as pdf:
        pdf.new_page()
        doc, _ = store.ingest(BytesIO(pdf.tobytes()), "test.pdf")
    with store.connect(True) as db:
        db.execute("UPDATE jobs SET state='done' WHERE doc=?", (doc,))
    before = store.detail(doc)
    store.edit_gallery(doc, before["revision"], "Galerietest", ["Sonne", "sonne"])
    after = store.detail(doc)
    assert after["tags"] == ["Sonne"]
    for key in before.keys() - {"title", "tags", "revision"}:
        assert before[key] == after[key]
    with pytest.raises(ValueError):
        store.edit_gallery(doc, before["revision"], "Veraltet", [])
    with store.connect() as db:
        assert not search(db, "Galerietest", view="gallery", tag="Sonne")["items"][0]["thumbnail"]
    store.edit_gallery(doc, after["revision"], "Neu", [])
    with store.connect() as db:
        assert not search(db, "Sonne")["total"]


def test_group_tags(store):
    ids = []
    for i in range(3):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50, 50), str(i))
            doc, _ = store.ingest(BytesIO(pdf.tobytes()), "test.pdf")
        ids.append(doc)
        with store.connect(True) as db:
            db.execute("UPDATE jobs SET state='done' WHERE doc=?", (doc,))
        store.edit_gallery(
            doc, store.detail(doc)["revision"], str(i), ["Alt"] if i == 0 else ["Privat"]
        )
    before = [store.detail(i) for i in ids]
    items = store.gallery_tags(ids[:2])["items"]
    revisions = {d["id"]: d["revision"] for d in items}
    with pytest.raises(ValueError):
        store.gallery_tags(
            revisions={**revisions, ids[1]: -1}, add=["Zurückrollen"], remove=["Alt"]
        )
    assert [store.detail(i) for i in ids] == before
    with pytest.raises(ValueError):
        store.gallery_tags(revisions=revisions, add=["alt"], remove=["Alt"])
    assert store.gallery_tags(revisions=revisions, add=["Neu", "neu"], remove=["Alt"]) == {
        "changed": 2
    }
    after = [store.detail(i) for i in ids]
    assert after[2] == before[2]
    assert after[0]["tags"] == ["Neu"]
    assert after[1]["tags"] == ["Neu", "Privat"]
    for i in (0, 1):
        for key in before[i].keys() - {"tags", "revision"}:
            assert before[i][key] == after[i][key]
    with store.connect() as db:
        assert search(db, "Neu")["total"] == 2
        assert search(db, "Alt")["total"] == 0
        assert not db.execute("SELECT 1 FROM labels WHERE name='Zurückrollen'").fetchone()
