from merge_series import merge_rows


def row(memory_mb: int, cpus: float, query: str = "01_a", status: str = "ok", lowered: str = "both") -> dict:
    return {"timeout_s": "60", "series": "old", "lowered": lowered, "step": "1", "cpus": str(cpus),
            "memory_mb": str(memory_mb), "query": query, "status": status, "seconds": "1.0",
            "restarts": "0", "note": "", "started_at": ""}


# What:  an overview series (192/0.5, 128/0.25) and the crossed points (192/0.25, 128/0.5), two queries each.
# Green: the 2 x 2 grid comes out sorted by memory, then CPU, with new step numbers and the new series name.
# Red:   merge_rows sort key or step numbering; the overview chart puts the steps in the wrong order.
def test_merge_rows_sorts_pairs():
    overview = [row(192, 0.5), row(192, 0.5, "02_b"), row(128, 0.25), row(128, 0.25, "02_b")]
    crossed = [row(192, 0.25), row(192, 0.25, "02_b"), row(128, 0.5), row(128, 0.5, "02_b")]
    merged = merge_rows([overview, crossed], "overview")
    steps = [(r["step"], r["memory_mb"], r["cpus"]) for r in merged if r["query"] == "01_a"]
    assert steps == [("1", "192", "0.5"), ("2", "192", "0.25"), ("3", "128", "0.5"), ("4", "128", "0.25")]
    assert len(merged) == 8
    assert {r["series"] for r in merged} == {"overview"}


# What:  the same memory and CPU pair in two files, with a different status.
# Green: the later file wins for a duplicate pair.
# Red:   merge_rows; an old result hides a new measurement.
def test_merge_rows_later_file_wins():
    merged = merge_rows([[row(192, 0.5, status="oom")], [row(192, 0.5, status="ok")]], "x")
    assert [r["status"] for r in merged] == ["ok"]


# What:  merges where only memory, only CPU, or both limits change, including two memory series at different CPU.
# Green: the kind comes from the limit pairs, not from the lowered column, so the chart title and axis fit the steps.
# Red:   merge_rows or kind_of; the chart says "CPU fixed" while the CPU changes, or shows repeated axis labels.
def test_merge_rows_kind_from_pairs():
    def kind(*files):
        return {r["lowered"] for r in merge_rows(list(files), "x")}
    assert kind([row(512, 2, lowered="memory")], [row(256, 2, lowered="memory")]) == {"memory"}
    assert kind([row(512, 2, lowered="cpu")], [row(512, 1, lowered="cpu")]) == {"cpu"}
    assert kind([row(512, 2, lowered="memory")], [row(512, 1, lowered="cpu")]) == {"cpu"}
    assert kind([row(512, 2, lowered="memory")], [row(256, 1, lowered="memory")]) == {"both"}
