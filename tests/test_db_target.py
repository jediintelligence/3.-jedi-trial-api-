import db


def test_password_variable_beats_a_broken_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "not a url")
    monkeypatch.setenv("DB_HOST", "pooler.example")
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    assert db.backend() == "sqlite"
    monkeypatch.setenv("DB_PASSWORD", " p@ss#/1 \n")
    target = db.postgres_target()
    assert target["password"] == "p@ss#/1" and target["host"] == "pooler.example"
    assert db.backend() == "postgres"


def test_url_still_works_without_a_host(monkeypatch):
    monkeypatch.delenv("DB_HOST", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    assert db.postgres_target() == "postgresql://example"
