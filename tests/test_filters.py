from datetime import date
from io import BytesIO

import pytest

from archiv.filters import Preset, bounds, change, saved
from archiv.search import search


def test_dates(store):
    assert bounds("lastweek", "day", date(2027, 1, 4)) == {
        "start": date(2026, 12, 28),
        "end": date(2027, 1, 3),
    }
    window = bounds("lastweek", "imported", date(2026, 3, 30))
    assert window["imported_range"] == ("2026-03-22T23:00:00+00:00", "2026-03-29T22:00:00+00:00")
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page()
        doc, _ = store.ingest(BytesIO(pdf.tobytes()), "test.pdf")
    with store.connect(True) as db:
        for instant, count in zip(window["imported_range"], [1, 0]):
            db.execute(
                "UPDATE documents SET imported=?,day='2026-03-25' WHERE id=?", (instant, doc)
            )
            assert search(db, **window)["total"] == count
            assert search(db, **bounds("lastweek", "day", date(2026, 3, 30)))["total"] == 1


def test_bounds_ignores_surrounding_spaces():
    today = date(2027, 1, 4)
    assert bounds(" lastweek ", "day", today) == bounds("lastweek", "day", today)
    with pytest.raises(ValueError, match="Ungültiger Datumsfilter"):
        bounds(" last week ", "day", today)


def test_presets(store):
    with store.connect(True) as db:
        with pytest.raises(ValueError):
            change(db, "new", Preset(name=" letzte Woche "))
        change(db, "lastweek")
    with store.connect() as db:
        assert saved(db) == []


def test_sorting(store):
    with store.connect(True) as db:
        for i, day, imported in [
            (1, "2026-01-02", "2026-01-03T15:00:00+01:00"),
            (2, "", "2026-01-03T14:30:00+00:00"),
            (3, "2026-01-01", "2026-01-03T00:00:00+00:00"),
            (4, "2026-01-02", "2026-01-01T00:00:00+00:00"),
        ]:
            db.execute(
                """INSERT INTO documents(id,sha,name,ext,title,day,imported,kind)
                VALUES(?,?,'Test','.pdf','Test',?,?,'Brief')""",
                (i, str(i), day, imported),
            )
            db.execute("INSERT INTO jobs(doc,state) VALUES(?,'done')", (i,))
            db.execute("INSERT INTO meta_fts VALUES (?,?,?,?)", (i, "Test", "", ""))
        for sort, expected in [
            ("day_asc", [3, 1, 4, 2]),
            ("day_desc", [4, 1, 3, 2]),
            ("imported_desc", [2, 1, 3, 4]),
            ("imported_asc", [4, 3, 1, 2]),
        ]:
            ids = []
            for offset in (0, 2):
                result = search(
                    db, "Test", view="gallery", kind="Brief", sort=sort, offset=offset, limit=2
                )
                ids.extend(d["id"] for d in result["items"])
            assert ids == expected
