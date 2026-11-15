import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

from app import config, health, loader

log = logging.getLogger("worker")


def setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers.append(RotatingFileHandler(config.LOG_DIR / "worker.log", maxBytes=5_000_000, backupCount=3))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
        handlers=handlers,
    )


def wait_for_database(timeout_seconds: int = 120) -> None:
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            with psycopg.connect(config.psycopg_dsn(), connect_timeout=3):
                return
        except psycopg.OperationalError as exc:
            if time.monotonic() > deadline:
                raise
            log.info("Waiting for database: %s", exc)
            time.sleep(2)


def run_migrations() -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    alembic_cfg.attributes["configure_logger"] = False
    command.upgrade(alembic_cfg, "head")
    log.info("Migrations applied")


def main() -> None:
    setup_logging()
    wait_for_database()
    run_migrations()
    with psycopg.connect(config.psycopg_dsn(), autocommit=True) as conn:
        loader.load_all(conn, config.DATA_DIR)
    health.run_forever()


if __name__ == "__main__":
    main()
