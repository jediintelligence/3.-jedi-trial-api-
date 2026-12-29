import pytest
import os
import tempfile

# Set before app is imported, so tests never touch a real database file.
# Render's build has the live DATABASE_URL in its environment: never test against it.
for name in ("DATABASE_URL", "DB_HOST", "DB_PASSWORD", "PUNTERSEDGE_API_KEY", "SQUIGGLE_CONTACT_EMAIL"):
    os.environ.pop(name, None)
os.environ["JEDI_PHASE4_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite")


@pytest.fixture(autouse=True)
def ai_data_permitted(monkeypatch):
    """The AI paths are tested as if permission were held; the default is off."""
    monkeypatch.setenv("AI_DATA_PERMITTED", "1")


@pytest.fixture(autouse=True)
def betting_on(monkeypatch):
    """Locking is tested as switched on; the app itself starts paused."""
    monkeypatch.setenv("BETTING_PAUSED", "0")


@pytest.fixture(autouse=True)
def no_live_weather(monkeypatch):
    """Tests never call the weather service."""
    import weather

    def refuse(url):
        raise OSError("no network in tests")

    weather.reset()
    monkeypatch.setattr(weather, "_get", refuse)
