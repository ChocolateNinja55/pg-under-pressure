"""Lower the CPU or memory limit of the postgres container step by step and time the heavy queries.

One run measures one series. Changes: recreates the postgres container of docker-compose.limited.yml
at each step, and at the end recreates it with the values from .env. It never edits .env or the data.
Writes <out>/<name>.csv and <out>/status.txt. It refuses to start if the CSV file exists.
Needs: Docker Compose, the data volume with the listings table, and .env in the repository root.
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from pathlib import Path

import psycopg
import questionary
from psycopg import errors
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
QUERY_DIR = Path(__file__).resolve().parent / "queries"
RESULTS_DIR = ROOT / "results"
COMPOSE = ["docker", "compose", "-f", str(ROOT / "docker-compose.limited.yml")]
SERVICE = "postgres"

LOWERED = ["memory", "cpu", "both"]
FAILED = {"oom", "timeout", "start_failed"}
# Default steps as fractions of PG_MEMORY and PG_CPUS from .env. Arbitrary, never tuned.
DEFAULT_FRACTIONS = [1, 0.5, 0.25, 0.125, 0.0625]
# Docker refuses lower values.
MIN_CPUS = 0.01
MIN_MEMORY_MB = 6
# The defaults of docker-compose.limited.yml if .env has no PG_CPUS or PG_MEMORY.
COMPOSE_DEFAULT_CPUS = "0.2"
COMPOSE_DEFAULT_MEMORY = "128m"
# docker inspect and docker exec can hang on a container under memory pressure.
DOCKER_TIMEOUT_S = 30
# docker compose up also stops the old container. PostgreSQL gets 10 s for a clean shutdown.
COMPOSE_UP_TIMEOUT_S = 120

console = Console()


def log(message: str) -> None:
    console.print(f"[dim]{datetime.now():%H:%M:%S}[/] {message}")


def clock(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class Status:
    """Prints the progress and keeps the current state in <out>/status.txt for a second terminal."""

    def __init__(self, path: Path, heartbeat_s: int):
        self.path = path
        self.heartbeat_s = heartbeat_s
        self.started = time.monotonic()
        self.where = ""

    def set(self, where: str) -> None:
        self.where = where
        self.write("working")

    def write(self, state: str, detail: str = "") -> None:
        text = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {state}  {self.where}"
        text += f"  {detail}" if detail else ""
        text += f"  (elapsed {clock(time.monotonic() - self.started)})\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")

    @contextmanager
    def heartbeat(self, what: str):
        """While the block runs, print a sign of life every heartbeat_s seconds."""
        stop = threading.Event()
        start = time.monotonic()

        def beat() -> None:
            while not stop.wait(self.heartbeat_s):
                detail = f"{what}: {time.monotonic() - start:.0f} s"
                log(f"  [dim]still working, {detail}[/]")
                self.write("working", detail)

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


@dataclass(frozen=True)
class Step:
    index: int
    cpus: float
    memory_mb: int


@dataclass(frozen=True)
class Series:
    name: str
    lowered: str
    steps: list[Step]


@dataclass(frozen=True)
class Query:
    name: str
    sql: str

    @property
    def label(self) -> str:
        """The first line of the SQL file if it is a comment, else the file name."""
        first = self.sql.lstrip().splitlines()[0] if self.sql.strip() else ""
        return first.removeprefix("--").strip() if first.startswith("--") else self.name

    def label_in(self, lang: str) -> str:
        """The label in another language, from a leading comment like `-- pl: ...`, else the first label."""
        for line in self.sql.lstrip().splitlines():
            if not line.startswith("--"):
                break
            key, _, text = line.removeprefix("--").strip().partition(":")
            if key == lang and text.strip():
                return text.strip()
        return self.label


@dataclass
class Row:
    timeout_s: int
    series: str
    lowered: str
    step: int
    cpus: str
    memory_mb: int
    query: str
    status: str
    seconds: str
    restarts: str
    note: str
    started_at: str


CSV_COLUMNS = [f.name for f in fields(Row)]


def parse_memory(text: str) -> int:
    """'512m', '2g' or '96' (megabytes) -> megabytes."""
    value = text.strip().lower().removesuffix("b")
    if value.endswith("g"):
        return round(float(value[:-1]) * 1024)
    if value.endswith("m"):
        return round(float(value[:-1]))
    return round(float(value))


def format_memory(megabytes: int) -> str:
    """Docker Compose notation for PG_MEMORY."""
    return f"{megabytes}m"


def format_cpus(cpus: float) -> str:
    return f"{cpus:g}"


def parse_list(text: str, convert) -> list:
    return [convert(part) for part in text.replace(" ", ",").split(",") if part]


def parse_cpus(text: str) -> float:
    value = float(text)
    if value < MIN_CPUS:
        raise ValueError(f"CPU limit below {MIN_CPUS}")
    return value


def parse_memory_step(text: str) -> int:
    value = parse_memory(text)
    if value < MIN_MEMORY_MB:
        raise ValueError(f"memory limit below {MIN_MEMORY_MB} MB")
    return value


def parse_positive(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise ValueError(f"{value} is not above 0")
    return value


def default_memory_step(megabytes: float) -> str:
    return str(max(MIN_MEMORY_MB, round(megabytes)))


def default_cpu_step(cpus: float) -> str:
    return format_cpus(max(MIN_CPUS, round(cpus, 2)))


def build_series(name: str, lowered: str, mem_steps: list[int], cpu_steps: list[float],
                 fixed_cpus: float, fixed_memory_mb: int) -> Series:
    if lowered == "memory":
        steps = [Step(i, fixed_cpus, m) for i, m in enumerate(mem_steps, start=1)]
    elif lowered == "cpu":
        steps = [Step(i, c, fixed_memory_mb) for i, c in enumerate(cpu_steps, start=1)]
    else:
        if len(mem_steps) != len(cpu_steps):
            raise ValueError("lowering both needs the same number of memory and CPU steps")
        steps = [Step(i, c, m) for i, (m, c) in enumerate(zip(mem_steps, cpu_steps, strict=True), start=1)]
    return Series(name, lowered, steps)


def default_steps(top: float, convert) -> str:
    return ",".join(convert(top * f) for f in DEFAULT_FRACTIONS)


def default_name(lowered: str, fixed_cpus: float, fixed_memory_mb: int) -> str:
    if lowered == "memory":
        return f"memory_lowered_cpu_{format_cpus(fixed_cpus)}"
    if lowered == "cpu":
        return f"cpu_lowered_memory_{fixed_memory_mb}mb"
    return "memory_and_cpu_lowered"


def step_label(series: Series, step: Step) -> str:
    if series.lowered == "memory":
        return f"{step.memory_mb} MB"
    if series.lowered == "cpu":
        return f"{format_cpus(step.cpus)} CPU"
    return f"{step.memory_mb} MB / {format_cpus(step.cpus)} CPU"


def covered_by(step: Step, failed: Step) -> bool:
    """True if neither limit of the step is higher than in the failed step, so the step will also fail."""
    return step.cpus <= failed.cpus and step.memory_mb <= failed.memory_mb


def stop_note(step_rows: list[Row], step: int) -> str | None:
    """The skip note for the lower steps, or None if at least one query of this step did not fail."""
    if not step_rows or any(row.status not in FAILED for row in step_rows):
        return None
    if all(row.status in {"oom", "start_failed"} for row in step_rows):
        return f"step {step} failed in every query with OOM; lower limits will also fail"
    return f"step {step} failed in every query; lower limits will also fail (OOM or response time too long)"


def read_env_file(path: Path) -> dict[str, str]:
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def load_settings() -> dict[str, str]:
    # Docker Compose gives shell variables priority over .env, so this does the same.
    return read_env_file(ROOT / ".env") | dict(os.environ)


def dsn(settings: dict[str, str]) -> str:
    return psycopg.conninfo.make_conninfo(
        host="127.0.0.1",
        port=settings.get("POSTGRES_HOST_PORT", "5433"),
        dbname=settings.get("POSTGRES_DB", "apartments"),
        user=settings.get("POSTGRES_USER", "app"),
        password=settings.get("POSTGRES_PASSWORD", ""),
    )


def load_queries() -> list[Query]:
    return [Query(p.stem, p.read_text(encoding="utf-8")) for p in sorted(QUERY_DIR.glob("*.sql"))]


def select_queries(all_queries: list[Query], text: str) -> list[Query]:
    wanted = {part.zfill(2) if part.isdigit() else part for part in parse_list(text, str)}
    return [q for q in all_queries if q.name in wanted or q.name[:2] in wanted]


def first_line(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def run_command(args: list[str], timeout_s: int, **kwargs) -> subprocess.CompletedProcess:
    """Run a command. If it hangs, it is stopped and returns code 124 (as the timeout command does)."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout_s, check=False, **kwargs)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"{args[0]} {args[1]}: no answer after {timeout_s} s")


class Database:
    """The postgres container and connections to it."""

    def __init__(self, settings: dict[str, str], start_timeout_s: int):
        self.dsn = dsn(settings)
        self.start_timeout_s = start_timeout_s

    def compose(self, *args: str, overrides: dict[str, str] | None = None,
                timeout_s: int = DOCKER_TIMEOUT_S) -> subprocess.CompletedProcess:
        env = dict(os.environ) | (overrides or {})
        return run_command([*COMPOSE, *args], timeout_s, cwd=ROOT, env=env)

    def container_id(self) -> str:
        return self.compose("ps", "-a", "-q", SERVICE).stdout.strip()

    def state(self) -> dict:
        cid = self.container_id()
        if not cid:
            return {"restarts": 0, "oom_killed": False, "oom_kills": None}
        out = run_command(["docker", "inspect", cid], DOCKER_TIMEOUT_S).stdout
        # The container can disappear between the two calls. Then inspect prints [] or nothing.
        found = json.loads(out) if out.strip() else []
        info = found[0] if found else {}
        return {
            "restarts": info.get("RestartCount", 0),
            "oom_killed": info.get("State", {}).get("OOMKilled", False),
            "oom_kills": self.oom_kills(cid),
        }

    def oom_kills(self, cid: str) -> int | None:
        """Kernel OOM kills in the container cgroup. It counts kills of single backends too."""
        out = run_command(["docker", "exec", cid, "cat", "/sys/fs/cgroup/memory.events"], DOCKER_TIMEOUT_S)
        for line in out.stdout.splitlines():
            key, _, value = line.partition(" ")
            if key == "oom_kill":
                return int(value)
        return None

    def recreate(self, cpus: float | None = None, memory_mb: int | None = None) -> tuple[bool, str]:
        """Start a fresh container. Without values, the limits come from .env."""
        overrides = {}
        if cpus is not None and memory_mb is not None:
            overrides = {"PG_CPUS": format_cpus(cpus), "PG_MEMORY": format_memory(memory_mb)}
        result = self.compose("up", "-d", "--force-recreate", SERVICE, overrides=overrides,
                              timeout_s=COMPOSE_UP_TIMEOUT_S)
        if result.returncode != 0:
            return False, first_line(RuntimeError(result.stderr))
        if not self.wait_ready():
            return False, f"not ready after {self.start_timeout_s} s"
        return True, ""

    def wait_ready(self) -> bool:
        deadline = time.monotonic() + self.start_timeout_s
        while time.monotonic() < deadline:
            try:
                with psycopg.connect(self.dsn, connect_timeout=3) as conn:
                    conn.execute("SELECT 1")
                return True
            except psycopg.Error:
                time.sleep(1)
        return False

    def count_rows(self) -> int:
        with psycopg.connect(self.dsn, connect_timeout=5) as conn:
            return conn.execute("SELECT count(*) FROM listings").fetchone()[0]

    def run(self, query: Query, timeout_s: int) -> tuple[str, float, str]:
        """Status, seconds of execution (connection time excluded) and a note."""
        start = time.monotonic()
        try:
            with psycopg.connect(self.dsn, autocommit=True, connect_timeout=10) as conn:
                conn.execute(f"SET statement_timeout = {timeout_s * 1000}")
                start = time.monotonic()
                conn.execute(query.sql).fetchall()
        except errors.QueryCanceled:
            return "timeout", time.monotonic() - start, "statement_timeout"
        except errors.OutOfMemory as exc:
            return "oom", time.monotonic() - start, f"PostgreSQL: {first_line(exc)}"
        except psycopg.OperationalError as exc:
            return "lost", time.monotonic() - start, first_line(exc)
        except psycopg.Error as exc:
            return "error", time.monotonic() - start, first_line(exc)
        return "ok", time.monotonic() - start, ""

    def measure(self, query: Query, timeout_s: int) -> tuple[str, float, str, int]:
        before = self.state()
        status, seconds, note = self.run(query, timeout_s)
        if status != "lost":
            return status, seconds, note, before["restarts"]
        self.wait_ready()
        after = self.state()
        restarted = after["restarts"] > before["restarts"]
        killed = (after["oom_kills"] or 0) > (before["oom_kills"] or 0)
        if restarted or killed or after["oom_killed"]:
            how = "container restarted" if restarted else "backend killed"
            return "oom", seconds, f"kernel OOM kill, {how}", after["restarts"]
        return "error", seconds, f"connection lost: {note}", after["restarts"]


class CsvWriter:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, row: Row) -> None:
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            if new:
                writer.writeheader()
            writer.writerow(asdict(row))


def make_row(series: Series, step: Step, timeout_s: int, query: Query, status: str,
             seconds: float | None, restarts: int | str, note: str) -> Row:
    return Row(timeout_s, series.name, series.lowered, step.index, format_cpus(step.cpus), step.memory_mb,
               query.name, status, "" if seconds is None else f"{seconds:.3f}", str(restarts), note,
               datetime.now().isoformat(timespec="seconds"))


def run_series(db: Database, writer: CsvWriter, status: Status, series: Series, queries: list[Query],
               timeout_s: int, round_label: str,
               previous: dict[tuple[int, str], Row] | None) -> dict[tuple[int, str], Row]:
    """Run the series at one timeout. With previous results, only timed-out and skipped queries run again."""
    results: dict[tuple[int, str], Row] = {}
    failed: list[tuple[Step, str]] = []
    total = len(series.steps)
    for step in series.steps:

        def row(query: Query, status: str, seconds: float | None, restarts: int | str, note: str,
                step: Step = step) -> Row:
            return make_row(series, step, timeout_s, query, status, seconds, restarts, note)

        step_rows: dict[str, Row] = {}
        # A step with one limit higher than in every failed step still runs, for example in a series of pairs.
        skip = next((note for failed_step, note in failed if covered_by(step, failed_step)), None)
        if skip:
            for q in queries:
                step_rows[q.name] = row(q, "skipped", None, "", skip)
        else:
            to_run = []
            for q in queries:
                old = previous.get((step.index, q.name)) if previous else None
                if old and old.status not in {"timeout", "skipped"}:
                    step_rows[q.name] = replace(old, timeout_s=timeout_s, note=f"copied from {old.timeout_s} s run")
                else:
                    to_run.append(q)
            if to_run:
                where = f"{series.name} | {round_label} | step {step.index}/{total} ({step_label(series, step)})"
                log(f"[bold]{where}[/]")
                status.set(f"{where} | restarting postgres")
                with status.heartbeat("waiting for postgres"):
                    started, why = db.recreate(step.cpus, step.memory_mb)
                for number, q in enumerate(to_run, start=1):
                    if not started:
                        step_rows[q.name] = row(q, "start_failed", None, "", why)
                    else:
                        status.set(f"{where} | query {number}/{len(to_run)} {q.name}")
                        with status.heartbeat(f"{q.name}, timeout {timeout_s} s"):
                            result, seconds, note, restarts = db.measure(q, timeout_s)
                        step_rows[q.name] = row(q, result, seconds, restarts, note)
                    r = step_rows[q.name]
                    log(f"  {q.name:<30} {r.status:<12} {r.seconds or '-':>9} s  {r.note}")
            note = stop_note(list(step_rows.values()), step.index)
            if note:
                failed.append((step, note))
                log(f"  [yellow]stop: {note}[/]")
        for q in queries:
            results[(step.index, q.name)] = step_rows[q.name]
            writer.write(step_rows[q.name])
    return results


def ask(args: argparse.Namespace, all_queries: list[Query]) -> None:
    """Ask every question. Each flag value is the default answer."""
    def text(question: str, default: str, convert=None) -> str:
        def check(value: str):
            try:
                if convert:
                    parse_list(value, convert)
                return bool(value.strip()) or "Enter a value"
            except ValueError as exc:
                return f"Wrong value: {exc}"
        return questionary.text(question, default=default, validate=check).unsafe_ask().strip()

    args.lower = questionary.select("What to lower:", choices=LOWERED, default=args.lower).unsafe_ask()
    if args.lower in {"memory", "both"}:
        args.mem_steps = text("Memory steps in MB, from high to low:", args.mem_steps, parse_memory_step)
    if args.lower in {"cpu", "both"}:
        args.cpu_steps = text("CPU steps in cores, from high to low:", args.cpu_steps, parse_cpus)
    if args.lower == "memory":
        args.fixed_cpus = text("Fixed CPU (cores):", args.fixed_cpus, parse_cpus)
    if args.lower == "cpu":
        args.fixed_memory = text("Fixed memory (MB, or for example 2g):", args.fixed_memory, parse_memory_step)
    chosen = {q.name for q in select_queries(all_queries, args.queries)}
    args.queries = ",".join(questionary.checkbox(
        "Queries to run:",
        choices=[questionary.Choice(q.name, checked=q.name in chosen) for q in all_queries],
        validate=lambda picked: bool(picked) or "Choose at least one query",
    ).unsafe_ask())
    args.timeouts = text("Timeouts in seconds (for example 60,120,180):", args.timeouts, parse_positive)
    name = args.name or default_name(args.lower, float(args.fixed_cpus), parse_memory(args.fixed_memory))
    args.name = text("Series name (file name of the CSV and the charts):", name)
    args.out = text("Output folder:", args.out)


def summary(settings: dict[str, str], rows: int, series: Series, queries: list[Query],
            timeouts: list[int], csv_path: Path) -> None:
    table = Table(title="Test summary", show_header=False)
    table.add_column(style="bold")
    table.add_column()
    table.add_row("Database", f"127.0.0.1:{settings.get('POSTGRES_HOST_PORT', '5433')} / "
                              f"{settings.get('POSTGRES_DB', 'apartments')}, {rows:,} rows")
    fixed = ["PG_SHARED_BUFFERS", "PG_WORK_MEM", "PG_MAX_PARALLEL_WORKERS", "PG_SHM_SIZE", "PG_MAX_CONNECTIONS"]
    table.add_row("Fixed from .env", "  ".join(f"{k}={settings.get(k, '-')}" for k in fixed))
    table.add_row("Series", f"{series.name} ({series.lowered} lowered)")
    table.add_row("Steps", "  ".join(step_label(series, s) for s in series.steps))
    if series.lowered == "memory":
        table.add_row("Fixed CPU", f"{format_cpus(series.steps[0].cpus)} cores")
    if series.lowered == "cpu":
        table.add_row("Fixed memory", f"{series.steps[0].memory_mb} MB")
    table.add_row("Queries", ", ".join(q.name for q in queries))
    runs = len(series.steps) * len(queries)
    table.add_row("Timeouts", ", ".join(f"{t} s" for t in timeouts))
    table.add_row("Worst-case time", f"{runs * sum(timeouts) / 3600:.1f} h "
                                     f"(the stop rule and fast queries make it shorter)")
    table.add_row("Output", str(csv_path))
    console.print(table)


def report(results: dict[tuple[int, str], Row], series: Series, interrupted: bool) -> None:
    statuses = ["ok", "oom", "timeout", "start_failed", "error", "skipped"]
    what = "last complete timeout round before the interrupt" if interrupted else "result at the longest timeout"
    table = Table(title=f"{series.name}: {what}")
    for column in ["Step", *statuses]:
        table.add_column(column)
    for step in series.steps:
        rows = [r for (s, _), r in results.items() if s == step.index]
        table.add_row(step_label(series, step), *(str(sum(r.status == st for r in rows)) for st in statuses))
    console.print(table)


def parse_args(settings: dict[str, str]) -> argparse.Namespace:
    env_cpus = float(settings.get("PG_CPUS", COMPOSE_DEFAULT_CPUS))
    env_memory = parse_memory(settings.get("PG_MEMORY", COMPOSE_DEFAULT_MEMORY))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lower", choices=LOWERED, default="memory")
    mem_default = default_steps(env_memory, default_memory_step)
    cpu_default = default_steps(env_cpus, default_cpu_step)
    parser.add_argument("--mem-steps", default=mem_default,
                        help="MB, from high to low (default: PG_MEMORY x 1, 1/2, 1/4, 1/8, 1/16)")
    parser.add_argument("--cpu-steps", default=cpu_default,
                        help="cores, from high to low (default: PG_CPUS x 1, 1/2, 1/4, 1/8, 1/16)")
    parser.add_argument("--fixed-cpus", default=format_cpus(env_cpus),
                        help="CPU while memory is lowered (default: PG_CPUS)")
    parser.add_argument("--fixed-memory", default=str(env_memory),
                        help="memory in MB while CPU is lowered (default: PG_MEMORY)")
    parser.add_argument("--queries", default="1,2,3,4,5,6", help="numbers or names, for example 3,4")
    parser.add_argument("--timeouts", default="60", help="seconds, for example 60,120,180")
    parser.add_argument("--name", default="", help="series name (default: built from --lower and the fixed value)")
    parser.add_argument("--out", default=str(RESULTS_DIR / datetime.now().strftime("%Y-%m-%d_%H%M")))
    parser.add_argument("--start-timeout", type=parse_positive, default=60,
                        help="seconds to wait for the database after a restart")
    parser.add_argument("--heartbeat", type=parse_positive, default=30,
                        help="seconds between the 'still working' lines during a long query")
    parser.add_argument("--expected-rows", type=int, default=None,
                        help="stop if the listings table has another row count (default: no check)")
    parser.add_argument("--yes", action="store_true", help="ask nothing and start at once")
    return parser.parse_args()


def main() -> int:
    settings = load_settings()
    args = parse_args(settings)
    all_queries = load_queries()

    if not args.yes:
        if not sys.stdin.isatty():
            log("[red]No terminal for questions. Use --yes to run with the flag values.[/]")
            return 2
        try:
            ask(args, all_queries)
        except KeyboardInterrupt:
            return 130

    try:
        fixed_cpus = parse_cpus(args.fixed_cpus)
        fixed_memory = parse_memory_step(args.fixed_memory)
        series = build_series(args.name or default_name(args.lower, fixed_cpus, fixed_memory), args.lower,
                              parse_list(args.mem_steps, parse_memory_step), parse_list(args.cpu_steps, parse_cpus),
                              fixed_cpus, fixed_memory)
        timeouts = sorted(set(parse_list(args.timeouts, parse_positive)))
    except ValueError as exc:
        log(f"[red]{exc}[/]")
        return 2
    queries = select_queries(all_queries, args.queries)
    if not queries or not series.steps or not timeouts:
        log("[red]Nothing to run: check --queries, the steps and --timeouts.[/]")
        return 2
    csv_path = Path(args.out) / f"{series.name}.csv"
    if csv_path.exists():
        log(f"[red]{csv_path} exists. Choose another --name or --out.[/]")
        return 2

    db = Database(settings, args.start_timeout)
    log("Starting postgres with the limits from .env to check the data...")
    started, why = db.recreate()
    if not started:
        log(f"[red]The database did not start: {why}[/]")
        return 1
    rows = db.count_rows()
    if args.expected_rows is not None and rows != args.expected_rows:
        log(f"[red]listings has {rows:,} rows, expected {args.expected_rows:,}. "
            f"Load the data first or use --expected-rows.[/]")
        return 1

    summary(settings, rows, series, queries, timeouts, csv_path)
    try:
        start = args.yes or questionary.confirm("Start?", default=False).unsafe_ask()
    except KeyboardInterrupt:
        start = False
    if not start:
        log("Nothing changed.")
        return 0

    writer = CsvWriter(csv_path)
    status = Status(csv_path.parent / "status.txt", args.heartbeat)
    results: dict[tuple[int, str], Row] = {}
    interrupted = False
    restored, why = False, ""
    log(f"Start of {series.name}")
    try:
        for number, timeout_s in enumerate(timeouts, start=1):
            round_label = f"timeout {timeout_s} s ({number}/{len(timeouts)})"
            results = run_series(db, writer, status, series, queries, timeout_s, round_label, results or None)
    except KeyboardInterrupt:
        interrupted = True
        log("[yellow]Interrupted. The CSV file keeps the rows written so far.[/]")
    finally:
        log("Restoring postgres with the limits from .env...")
        status.set(f"{series.name} | restoring postgres")
        with status.heartbeat("waiting for postgres"):
            restored, why = db.recreate()
            # After an OOM kill, crash recovery can take longer than one start timeout.
            if not restored and why.startswith("not ready"):
                restored = db.wait_ready()
    status.where = series.name
    if not restored:
        log(f"[red]Postgres did not come back with the limits from .env: {why}[/]")
        log("[red]Start it by hand: docker compose -f docker-compose.limited.yml up -d postgres[/]")
    status.write("interrupted" if interrupted else "finished" if restored else "restore_failed")
    report(results, series, interrupted)
    log(f"End of {series.name} after {clock(time.monotonic() - status.started)}. CSV file: {csv_path}")
    if interrupted:
        return 130
    return 0 if restored else 1


if __name__ == "__main__":
    sys.exit(main())
