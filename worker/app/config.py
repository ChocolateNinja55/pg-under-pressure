import os
from pathlib import Path

from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import URL

DB_HOST = os.getenv("POSTGRES_HOST", "localhost")
DB_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
DB_NAME = os.getenv("POSTGRES_DB", "apartments")
DB_USER = os.getenv("POSTGRES_USER", "app")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "app")

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
LOG_DIR = Path(os.getenv("LOG_DIR", "/logs"))

HEALTH_INTERVAL_SECONDS = float(os.getenv("HEALTH_INTERVAL_SECONDS", "5"))
HEALTH_SLOW_MS = float(os.getenv("HEALTH_SLOW_MS", "500"))


def psycopg_dsn() -> str:
    # make_conninfo quotes values, so a password with spaces or quotes stays intact.
    return make_conninfo(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD)


def sqlalchemy_url() -> str:
    # URL.create escapes characters such as @, / and # in the password.
    url = URL.create(
        "postgresql+psycopg",
        username=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
    )
    return url.render_as_string(hide_password=False)
