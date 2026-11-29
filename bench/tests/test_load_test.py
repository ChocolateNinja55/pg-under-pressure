import pytest

from load_test import (Query, Row, build_series, default_name, default_steps, parse_cpus, parse_memory,
                       parse_memory_step, stop_note)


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


# What:  default steps from PG_MEMORY=2048 and PG_CPUS=4 of the lab .env.
# Green: the defaults start at the .env value and halve, so nobody needs the lab values to run the script.
# Red:   default_steps or DEFAULT_FRACTIONS.
def test_default_steps():
    assert default_steps(2048, lambda v: str(round(v))) == "2048,1024,512,256,128"
    assert default_steps(4, lambda v: f"{v:g}") == "4,2,1,0.5,0.25"
