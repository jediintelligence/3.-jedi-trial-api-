import pytest
import os
import tempfile

# Set before app is imported, so tests never touch a real database file.
os.environ["JEDI_PHASE4_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite")


@pytest.fixture(autouse=True)
def no_live_weather(monkeypatch):
    """Tests never call the weather service."""
    import weather

    def refuse(url):
        raise OSError("no network in tests")

    weather._cache.clear()
    monkeypatch.setattr(weather, "_get", refuse)
