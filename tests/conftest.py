import pytest

from archiv import i18n
from archiv.core import Archive


@pytest.fixture(autouse=True)
def german(monkeypatch):
    """The tests read the German texts. test_i18n.py checks the language of a new archive."""
    monkeypatch.setattr(i18n, "FIRST", "de")


@pytest.fixture
def store(tmp_path):
    return Archive(tmp_path / "data")
