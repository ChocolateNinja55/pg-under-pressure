import pytest

from load_test import (
    CsvWriter,
    Query,
    Row,
    Series,
    Status,
    Step,
    build_series,
    covered_by,
    default_cpu_step,
    default_memory_step,
    default_name,
    default_steps,
    parse_cpus,
    parse_memory,
    parse_memory_step,
    parse_positive,
    run_series,
    stop_note,
)


def row(status: str) -> Row:
    return Row(60, "s", "memory", 3, "2", 64, "q", status, "", "0", "", "")


# What:  memory strings with g, m, mb suffixes and a bare number.
# Green: parse_memory returns megabytes for every form the .env and the flags use.
# Red:   suffix handling in parse_memory; the steps and the fixed memory get wrong sizes.
@pytest.mark.parametrize(("text", "mb"), [("2g", 2048), ("512m", 512), ("64MB", 64), ("96", 96), ("1.5g", 1536)])
def test_parse_memory(text, mb):
    assert parse_memory(text) == mb


# What:  limits just under the Docker minimum of 6 MB and 0.01 cores.
# Green: the step parsers refuse values that Docker would refuse at container start.
# Red:   parse_memory_step or parse_cpus; the run would fail later at docker compose up.
def test_step_parsers_refuse_values_below_docker_minimum():
    with pytest.raises(ValueError):
        parse_memory_step("5")
    with pytest.raises(ValueError):
        parse_cpus("0.005")
    assert parse_memory_step("6") == 6
    assert parse_cpus("0.01") == 0.01


# What:  one series of each kind built from the same step lists.
# Green: memory series keep CPU fixed, CPU series keep memory fixed, both pairs the lists by position.
# Red:   build_series mixes the fixed and the lowered resource.
def test_build_series():
    mems, cpus = [512, 256, 96], [2.0, 1.0, 0.5]
    memory = build_series("m", "memory", mems, cpus, 2.0, 512)
    cpu = build_series("c", "cpu", mems, cpus, 2.0, 512)
    both = build_series("b", "both", mems, cpus, 2.0, 512)
    assert [(s.cpus, s.memory_mb) for s in memory.steps] == [(2.0, 512), (2.0, 256), (2.0, 96)]
    assert [(s.cpus, s.memory_mb) for s in cpu.steps] == [(2.0, 512), (1.0, 512), (0.5, 512)]
    assert [(s.cpus, s.memory_mb) for s in both.steps] == [(2.0, 512), (1.0, 256), (0.5, 96)]
    assert [s.index for s in both.steps] == [1, 2, 3]


# What:  lowering both with three memory steps and two CPU steps.
# Green: build_series refuses step lists of different length instead of dropping steps.
# Red:   build_series; zip would silently cut the longer list.
def test_build_series_both_needs_equal_lengths():
    with pytest.raises(ValueError):
        build_series("b", "both", [512, 256, 96], [2.0, 1.0], 2.0, 512)


# What:  default series names for each kind.
# Green: the names are readable and carry the fixed value, so the files of one folder do not collide.
# Red:   default_name; two series would write into the same CSV file.
def test_default_name():
    assert default_name("memory", 2.0, 512) == "memory_lowered_cpu_2"
    assert default_name("cpu", 2.0, 256) == "cpu_lowered_memory_256mb"
    assert default_name("both", 2.0, 512) == "memory_and_cpu_lowered"


# What:  steps with every query failed, with a mix of OOM and timeout, and with one query that succeeded.
# Green: the stop rule fires only when every query failed, and the note names OOM only when no timeout is present.
# Red:   stop_note; lower steps would run for nothing, or good steps would be skipped.
def test_stop_note():
    assert stop_note([row("oom"), row("start_failed")], 3).startswith("step 3 failed in every query with OOM")
    assert "response time too long" in stop_note([row("oom"), row("timeout")], 3)
    assert stop_note([row("oom"), row("ok")], 3) is None
    assert stop_note([row("oom"), row("error")], 3) is None
    assert stop_note([], 3) is None


# What:  a SQL file with a comment on the first line, and one without.
# Green: the label comes from the comment, and the file name is the fallback for charts.
# Red:   Query.label; the charts show raw file names or SQL text.
def test_query_label():
    assert Query("01_a", "-- Median price\nSELECT 1").label == "Median price"
    assert Query("02_b", "SELECT 1").label == "02_b"


# What:  a SQL file with an English and a Polish comment, one with a colon in the English label, one without comments.
# Green: the Polish chart label comes from `-- pl:`, and the English label is the fallback.
# Red:   Query.label_in; Polish charts show English labels, or the English label is read as a language key.
def test_query_label_in():
    sql = "-- Median price\n-- pl: Mediana ceny\nSELECT 1"
    assert Query("01_a", sql).label_in("pl") == "Mediana ceny"
    assert Query("01_a", sql).label == "Median price"
    assert Query("02_b", "-- Note: price\nSELECT 1").label_in("pl") == "Note: price"
    assert Query("03_c", "SELECT 1 -- pl: no").label_in("pl") == "03_c"


# What:  default steps from 2 GB and 4 cores, and from the Compose defaults 128 MB and 0.2 cores.
# Green: the real converters halve from the .env value and never go under the Docker minimum.
# Red:   default_steps, default_memory_step, default_cpu_step or DEFAULT_FRACTIONS.
def test_default_steps():
    assert default_steps(2048, default_memory_step) == "2048,1024,512,256,128"
    assert default_steps(4, default_cpu_step) == "4,2,1,0.5,0.25"
    assert default_steps(128, default_memory_step) == "128,64,32,16,8"
    assert default_steps(0.2, default_cpu_step) == "0.2,0.1,0.05,0.03,0.01"


# What:  a positive number, zero and a negative number for the timeouts and the heartbeat.
# Green: zero is refused, because statement_timeout = 0 means no timeout at all.
# Red:   parse_positive; a run with --timeouts 0 never stops a slow query.
def test_parse_positive():
    assert parse_positive("60") == 60
    for text in ("0", "-5"):
        with pytest.raises(ValueError):
            parse_positive(text)


# What:  steps with a lower, an equal and a higher limit than a failed step, for each limit.
# Green: a step is covered only when neither limit is higher, so a pair with more CPU still runs.
# Red:   covered_by; the stop rule skips steps that have more resources than the failed one.
def test_covered_by():
    failed = Step(1, 0.25, 192)
    assert covered_by(Step(2, 0.25, 128), failed)
    assert covered_by(Step(2, 0.1, 192), failed)
    assert not covered_by(Step(2, 0.5, 128), failed)
    assert not covered_by(Step(2, 0.1, 256), failed)


class FakeDatabase:
    """Answers from a table (memory_mb, cpus) -> status, or -> {query: status}. Starts always succeed."""

    def __init__(self, outcome: dict[tuple[int, float], str | dict[str, str]]):
        self.outcome = outcome
        self.limits = (0, 0.0)
        self.runs: list[tuple[int, float, str]] = []

    def recreate(self, cpus=None, memory_mb=None):
        self.limits = (memory_mb, cpus)
        return True, ""

    def measure(self, query, timeout_s):
        self.runs.append((*self.limits, query.name))
        status = self.outcome[self.limits]
        if isinstance(status, dict):
            status = status[query.name]
        return status, 1.0 if status == "ok" else timeout_s, "", 0


def series_run(tmp_path, series, outcome, timeouts=(60,)):
    db = FakeDatabase(outcome)
    writer = CsvWriter(tmp_path / f"{series.name}.csv")
    status = Status(tmp_path / "status.txt", heartbeat_s=3600)
    queries = [Query("01_a", "SELECT 1"), Query("02_b", "SELECT 2")]
    results = None
    for timeout_s in timeouts:
        results = run_series(db, writer, status, series, queries, timeout_s, "test", results)
    return db, results


# What:  a series of pairs where the first step fails in every query and the second step has more CPU.
# Green: the step with a higher CPU limit runs, and a later step covered by the failed one is skipped.
# Scope: run_series, stop_note, covered_by, CsvWriter, Status; the database is a fake, no Docker.
# Red:   the stop rule in run_series; the 2 x 2 grid of memory_and_cpu_crossed loses a point.
def test_run_series_stop_rule_with_pairs(tmp_path):
    series = Series("pairs", "both", [Step(1, 0.25, 192), Step(2, 0.5, 128), Step(3, 0.1, 96)])
    outcome = {(192, 0.25): "oom", (128, 0.5): "ok", (96, 0.1): "ok"}
    db, results = series_run(tmp_path, series, outcome)
    assert {(m, c) for m, c, _ in db.runs} == {(192, 0.25), (128, 0.5)}
    assert results[(2, "01_a")].status == "ok"
    assert results[(3, "01_a")].status == "skipped"


# What:  two timeout rounds. At 512 MB one query times out and one is ok. At 256 MB both have an OOM kill.
# Green: the second round runs only the timed-out query again and copies the ok and OOM rows with a note.
# Scope: run_series across timeout rounds; the database is a fake, no Docker.
# Red:   the copy rule in run_series; longer timeouts repeat every query, or lose the copied rows.
def test_run_series_reruns_only_timeouts(tmp_path):
    series = Series("mem", "memory", [Step(1, 2, 512), Step(2, 2, 256)])
    outcome = {(512, 2): {"01_a": "timeout", "02_b": "ok"}, (256, 2): "oom"}
    db, results = series_run(tmp_path, series, outcome, timeouts=(60, 120))
    assert db.runs.count((512, 2, "01_a")) == 2
    assert db.runs.count((512, 2, "02_b")) == 1
    assert db.runs.count((256, 2, "01_a")) == 1
    assert results[(2, "01_a")].note == "copied from 60 s run"
    assert results[(2, "01_a")].timeout_s == 120
