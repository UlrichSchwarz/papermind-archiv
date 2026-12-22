import pytest

from archiv.core import Archive


@pytest.fixture
def store(tmp_path):
    return Archive(tmp_path / "data")
