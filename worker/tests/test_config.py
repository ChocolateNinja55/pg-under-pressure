from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import make_url

from app import config

PASSWORD = "p@ss w/o #%'"


def test_psycopg_dsn_keeps_special_characters(monkeypatch):
    monkeypatch.setattr(config, "DB_PASSWORD", PASSWORD)
    params = conninfo_to_dict(config.psycopg_dsn())
    assert params["password"] == PASSWORD
    assert params["host"] == config.DB_HOST
    assert params["dbname"] == config.DB_NAME


def test_sqlalchemy_url_keeps_special_characters(monkeypatch):
    monkeypatch.setattr(config, "DB_PASSWORD", PASSWORD)
    url = make_url(config.sqlalchemy_url())
    assert url.password == PASSWORD
    assert url.host == config.DB_HOST
    assert url.port == config.DB_PORT
    assert url.database == config.DB_NAME
