from plot_results import best_rows, cell, title


def row(step: int, status: str, timeout_s: int = 60, seconds: str = "1.0", memory_mb: str = "512",
        cpus: str = "2") -> dict:
    return {"step": str(step), "query": "01_a", "status": status, "timeout_s": str(timeout_s),
            "seconds": seconds, "memory_mb": memory_mb, "cpus": cpus}


# What:  the same step and query at the timeouts 60 and 120 s, given in both orders.
# Green: the chart uses the row of the longest timeout, which has the most complete result.
# Red:   best_rows; a query that finished at 120 s shows as a timeout on the map.
def test_best_rows_keeps_longest_timeout():
    rows = [row(1, "ok", 120, "90.0"), row(1, "timeout", 60, "60.0")]
    assert best_rows(rows)[(1, "01_a")]["status"] == "ok"
    assert best_rows(rows[::-1])[(1, "01_a")]["status"] == "ok"


# What:  map cells for a fast query, a query above the shortest timeout, a timeout and a failed start.
# Green: the cell state and text match the legend, in English and in Polish with a decimal comma.
# Red:   cell or TEXT; the map shows a wrong color or untranslated text.
def test_cell():
    assert cell(row(1, "ok", seconds="1.25"), 60, "en") == ("ok", "1.2 s")
    assert cell(row(1, "ok", seconds="1.25"), 60, "pl") == ("ok", "1,2 s")
    assert cell(row(1, "ok", 120, "90.4"), 60, "en") == ("slow", "90 s\n(> 60 s)")
    assert cell(row(1, "timeout", 180), 60, "en") == ("timeout", "> 180 s")
    assert cell(row(1, "start_failed"), 60, "pl") == ("start_failed", "brak startu")


# What:  a "both" series where both limits go down, and one where the CPU limit goes up again.
# Green: only steps that go down get "lowered together". Other steps are called pairs.
# Red:   title; the chart of memory_and_cpu_crossed claims that both limits go down.
def test_title_pairs():
    down = [row(1, "ok", memory_mb="512", cpus="2"), row(2, "ok", memory_mb="256", cpus="1")]
    crossed = [row(1, "ok", memory_mb="192", cpus="0.25"), row(2, "ok", memory_mb="128", cpus="0.5")]
    assert title("both", down, "en").startswith("Memory and CPU lowered together")
    assert title("both", crossed, "en").startswith("Pairs of memory and CPU limits")
    assert title("both", crossed, "pl").startswith("Pary limitów pamięci i CPU")
