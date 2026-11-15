from datetime import datetime, timedelta

from app.health import HealthMonitor


class FakeConnection:
    def __init__(self) -> None:
        self.executed: list[tuple] = []
        self.closed = False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))


def test_timeout_is_not_an_outage():
    monitor = HealthMonitor()
    monitor.conn = FakeConnection()
    monitor.on_timeout(datetime.now().astimezone())
    assert monitor.down_since is None
    assert monitor.conn.executed == []


def test_timeout_after_outage_records_downtime():
    monitor = HealthMonitor()
    monitor.conn = FakeConnection()
    start = datetime.now().astimezone()
    monitor.down_since, monitor.first_error = start, "server closed the connection"
    monitor.on_timeout(start + timedelta(seconds=7))
    assert monitor.down_since is None
    sql, params = monitor.conn.executed[0]
    assert "downtime_events" in sql
    assert params[2] == 7.0
