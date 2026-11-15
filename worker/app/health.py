"""Checks the database every few seconds and logs when it goes down and comes back.

The check keeps one open connection. When PostgreSQL crashes (for example a backend is killed
by the OOM killer), it terminates all connections, so even a crash that recovers between two
checks breaks this connection and is logged.
"""

import logging
import time
from datetime import datetime

import psycopg

from app import config

log = logging.getLogger("health")

# A check that runs longer than this is cancelled by PostgreSQL. The server still answered,
# so a cancelled check means "slow", not "down".
STATEMENT_TIMEOUT_MS = 5000


class HealthMonitor:
    def __init__(self) -> None:
        self.conn: psycopg.Connection | None = None
        self.down_since: datetime | None = None
        self.first_error = ""

    def check(self) -> tuple[float, int]:
        """Runs a simple query. Returns (latency_ms, active_queries)."""
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(
                config.psycopg_dsn(),
                connect_timeout=3,
                autocommit=True,
                options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
            )
        start = time.perf_counter()
        active = self.conn.execute("SELECT count(*) FROM pg_stat_activity WHERE state = 'active'").fetchone()[0]
        latency_ms = (time.perf_counter() - start) * 1000
        self.conn.execute(
            "INSERT INTO health_checks (latency_ms, active_connections) VALUES (%s, %s)", (latency_ms, active)
        )
        return latency_ms, active

    def on_failure(self, now: datetime, exc: Exception) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        error = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        if self.down_since is None:
            self.down_since, self.first_error = now, error
            log.error("DATABASE DOWN at %s: %s", now.isoformat(timespec="seconds"), error)
        else:
            log.warning("Database still down for %.0f s: %s", (now - self.down_since).total_seconds(), error)

    def on_recovered(self, now: datetime) -> None:
        if self.down_since is None:
            return
        downtime = (now - self.down_since).total_seconds()
        log.error("DATABASE UP again at %s after %.1f s of downtime", now.isoformat(timespec="seconds"), downtime)
        self.conn.execute(
            "INSERT INTO downtime_events (started_at, ended_at, duration_seconds, error) VALUES (%s, %s, %s, %s)",
            (self.down_since, now, downtime, self.first_error),
        )
        self.down_since = None

    def on_success(self, now: datetime, latency_ms: float, active: int) -> None:
        self.on_recovered(now)
        if latency_ms > config.HEALTH_SLOW_MS:
            log.warning("Database is slow: health check took %.0f ms (%d active queries)", latency_ms, active)

    def on_timeout(self, now: datetime) -> None:
        self.on_recovered(now)
        log.warning("Database is slow: health check cancelled after %d ms (statement_timeout)", STATEMENT_TIMEOUT_MS)

    def run_forever(self) -> None:
        log.info("Health monitor started (every %.0f s)", config.HEALTH_INTERVAL_SECONDS)
        while True:
            now = datetime.now().astimezone()  # local time zone (TZ variable)
            try:
                latency_ms, active = self.check()
                self.on_success(now, latency_ms, active)
            except psycopg.errors.QueryCanceled:
                try:
                    self.on_timeout(now)
                except Exception as exc:  # the connection broke while the outage was being recorded
                    self.on_failure(now, exc)
            except Exception as exc:  # any other error means the database is not usable
                self.on_failure(now, exc)
            time.sleep(config.HEALTH_INTERVAL_SECONDS)


def run_forever() -> None:
    HealthMonitor().run_forever()
