"""Draw the charts of every series in a results folder of load_test.py.

Changes: writes <series>_map.png and <series>_times.png next to each <series>.csv. Safe to re-run.
"""

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import questionary  # noqa: E402
from rich.console import Console  # noqa: E402

from load_test import RESULTS_DIR, load_queries  # noqa: E402

console = Console()

CELL_COLORS = {"ok": "#4caf50", "slow": "#ffd54f", "timeout": "#ff9800", "oom": "#d32f2f",
               "start_failed": "#7b1fa2", "error": "#616161", "skipped": "#d0d0d0"}
CELL_TEXT_WHITE = {"timeout", "oom", "start_failed", "error"}


def read_rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def best_rows(rows: list[dict]) -> dict[tuple[int, str], dict]:
    """For each step and query, the row of the longest timeout. It has the most complete time."""
    best: dict[tuple[int, str], dict] = {}
    for row in rows:
        key = (int(row["step"]), row["query"])
        if key not in best or int(row["timeout_s"]) > int(best[key]["timeout_s"]):
            best[key] = row
    return best


def query_labels() -> dict[str, str]:
    """Label of each query from the comment on the first line of its SQL file."""
    labels = {}
    for q in load_queries():
        number = q.name.split("_", 1)[0]
        labels[q.name] = f"{number} {q.label}" if q.label != q.name and number.isdigit() else q.label
    return labels


LABELS = query_labels()


def ordered_queries(best: dict[tuple[int, str], dict]) -> list[str]:
    """Lightest query first, judged at the first step (the highest limit).

    With this order the failures collect in the bottom right corner of the map.
    """
    first = min(step for step, _ in best)

    def weight(query: str) -> tuple:
        row = best.get((first, query))
        if row is None:
            return (3, 0, query)
        if row["status"] == "ok":
            return (0, float(row["seconds"]), query)
        if row["status"] == "timeout":
            return (1, int(row["timeout_s"]), query)
        return (2, 0, query)

    return sorted({q for _, q in best}, key=weight)


def steps_of(rows: list[dict]) -> list[dict]:
    return [r for _, r in sorted({int(r["step"]): r for r in rows}.items())]


def step_label(lowered: str, row: dict) -> str:
    if lowered == "memory":
        return row["memory_mb"]
    if lowered == "cpu":
        return row["cpus"]
    return f"{row['memory_mb']} MB\n{row['cpus']} CPU"


def axis_label(lowered: str) -> str:
    return {"memory": "memory limit [MB]", "cpu": "CPU limit [cores]"}.get(lowered, "memory and CPU limit")


def title(lowered: str, rows: list[dict]) -> str:
    steps = steps_of(rows)
    first, last = steps[0], steps[-1]
    if lowered == "memory":
        return (f"Memory limit lowered from {first['memory_mb']} to {last['memory_mb']} MB, "
                f"CPU fixed at {first['cpus']} cores")
    if lowered == "cpu":
        return (f"CPU limit lowered from {first['cpus']} to {last['cpus']} cores, "
                f"memory fixed at {first['memory_mb']} MB")
    return (f"Memory and CPU lowered together, from {first['memory_mb']} MB / {first['cpus']} CPU "
            f"to {last['memory_mb']} MB / {last['cpus']} CPU")


def cell(row: dict, shortest_timeout: int) -> tuple[str, str]:
    """Cell state and text. A query that finished above the shortest timeout is 'slow'."""
    status = row["status"]
    if status == "ok":
        seconds = float(row["seconds"])
        if seconds > shortest_timeout:
            return "slow", f"{seconds:.0f} s\n(> {shortest_timeout} s)"
        return "ok", f"{seconds:.1f} s"
    texts = {"timeout": f"> {row['timeout_s']} s", "oom": "OOM", "start_failed": "no start",
             "error": "error", "skipped": "skipped"}
    return status, texts.get(status, status)


def save(fig, path: Path) -> Path:
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def plot_map(path: Path, rows: list[dict]) -> Path:
    """One cell per query and step, colored by the result."""
    lowered = rows[0]["lowered"]
    best = best_rows(rows)
    steps = steps_of(rows)
    queries = ordered_queries(best)
    shortest = min(int(r["timeout_s"]) for r in rows)

    fig, ax = plt.subplots(figsize=(max(8, 1.25 * len(steps) + 4), 1 + 0.75 * len(queries)))
    used = set()
    for y, query in enumerate(queries):
        for x, step in enumerate(steps):
            row = best.get((int(step["step"]), query))
            if row is None:
                continue
            state, text = cell(row, shortest)
            used.add(state)
            ax.add_patch(plt.Rectangle((x, y), 0.96, 0.92, color=CELL_COLORS[state]))
            ax.text(x + 0.48, y + 0.46, text, ha="center", va="center", fontsize=8,
                    color="white" if state in CELL_TEXT_WHITE else "black")
    ax.set_xlim(0, len(steps))
    ax.set_ylim(len(queries), 0)
    ax.set_xticks([x + 0.48 for x in range(len(steps))], [step_label(lowered, s) for s in steps])
    ax.set_yticks([y + 0.46 for y in range(len(queries))], [LABELS.get(q, q) for q in queries])
    ax.set_xlabel(axis_label(lowered))
    ax.set_title(title(lowered, rows), fontsize=10)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    names = {"ok": "ok (time)", "slow": f"ok, above {shortest} s", "timeout": "timeout", "oom": "OOM",
             "start_failed": "no start", "error": "error", "skipped": "skipped (stop rule)"}
    handles = [plt.Rectangle((0, 0), 1, 1, color=CELL_COLORS[s]) for s in CELL_COLORS if s in used]
    ax.legend(handles, [names[s] for s in CELL_COLORS if s in used], loc="upper left",
              bbox_to_anchor=(1.01, 1), fontsize=8)
    return save(fig, path.with_name(f"{path.stem}_map.png"))


def plot_times(path: Path, rows: list[dict]) -> Path:
    """Query time per step, one line per query, one dashed line per timeout."""
    lowered = rows[0]["lowered"]
    best = best_rows(rows)
    steps = steps_of(rows)
    position = {int(s["step"]): x for x, s in enumerate(steps)}
    timeouts = sorted({int(r["timeout_s"]) for r in rows})
    queries = ordered_queries(best)
    by_query: dict[str, list[dict]] = defaultdict(list)
    for (_, query), row in sorted(best.items()):
        by_query[query].append(row)

    fig, ax = plt.subplots(figsize=(11, 6))
    # Markers of different queries on the same step and value overlap. A small shift keeps them visible.
    shift = {q: 0.05 * (i - (len(queries) - 1) / 2) for i, q in enumerate(queries)}
    for query in queries:
        query_rows = by_query[query]
        x_of = lambda r, q=query: position[int(r["step"])] + (0 if r["status"] == "ok" else shift[q])  # noqa: E731
        measured = [r for r in query_rows if r["status"] in {"ok", "oom", "start_failed"}]
        (line,) = ax.plot([x_of(r) for r in measured], [float(r["seconds"] or 0) for r in measured],
                          label=LABELS.get(query, query))
        color = line.get_color()
        ok = [r for r in query_rows if r["status"] == "ok"]
        ax.scatter([x_of(r) for r in ok], [float(r["seconds"]) for r in ok], marker="o", s=36, color=color, zorder=3)
        stopped = [r for r in query_rows if r["status"] == "timeout"]
        ax.scatter([x_of(r) for r in stopped], [int(r["timeout_s"]) for r in stopped], marker="^", s=80,
                   color=color, edgecolors="black", linewidths=0.6, zorder=3)
        killed = [r for r in query_rows if r["status"] in {"oom", "start_failed"}]
        ax.scatter([x_of(r) for r in killed], [float(r["seconds"] or 0) for r in killed], marker="X", s=110,
                   color=color, edgecolors="black", linewidths=0.6, zorder=4)

    for timeout in timeouts:
        ax.axhline(timeout, linestyle="--", linewidth=1, color="grey")
        ax.annotate(f"timeout {timeout} s", xy=(0, timeout), xycoords=("axes fraction", "data"),
                    xytext=(4, 3), textcoords="offset points", fontsize=8, color="grey")

    skipped = [position[int(s["step"])] for s in steps
               if all(b["status"] == "skipped" for (st, _), b in best.items() if st == int(s["step"]))]
    if skipped:
        ax.axvspan(min(skipped) - 0.5, max(skipped) + 0.5, color="lightgrey", alpha=0.5, zorder=0)
        ax.annotate("skipped:\nOOM or too slow", xy=((min(skipped) + max(skipped)) / 2, 0.5),
                    xycoords=("data", "axes fraction"), ha="center", fontsize=9, color="dimgrey")

    ax.scatter([], [], marker="X", color="white", edgecolors="black", s=110, label="OOM (color = query)")
    ax.scatter([], [], marker="^", color="white", edgecolors="black", s=80, label="timeout (color = query)")
    ax.set_xlim(-0.5, len(steps) - 0.5)
    ax.set_xticks(range(len(steps)), [step_label(lowered, s) for s in steps])
    ax.set_ylim(0, max(timeouts) * 1.1)
    ax.set_ylabel("query time [s]")
    ax.set_xlabel(axis_label(lowered))
    ax.set_title(title(lowered, rows), fontsize=10)
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8)
    return save(fig, path.with_name(f"{path.stem}_times.png"))


def plot_series(path: Path) -> list[Path]:
    rows = read_rows(path)
    if not rows or "lowered" not in rows[0]:
        return []
    return [plot_map(path, rows), plot_times(path, rows)]


def latest_results() -> str:
    folders = sorted(p for p in RESULTS_DIR.glob("*") if p.is_dir())
    return str(folders[-1]) if folders else str(RESULTS_DIR)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--in", dest="folder", default=latest_results(), help="results folder")
    parser.add_argument("--series", default="", help="series names, for example memory_lowered_cpu_2 (default: all)")
    parser.add_argument("--yes", action="store_true", help="ask nothing")
    args = parser.parse_args()

    if not args.yes:
        if not sys.stdin.isatty():
            console.print("[red]No terminal for questions. Use --yes to run with the flag values.[/]")
            return 2
        args.folder = questionary.path("Results folder:", default=args.folder, only_directories=True).unsafe_ask()

    folder = Path(args.folder)
    files = sorted(folder.glob("*.csv"))
    if not files:
        console.print(f"[red]No CSV files in {folder}[/]")
        return 1
    wanted = [s for s in args.series.split(",") if s] or [f.stem for f in files]
    if not args.yes:
        wanted = questionary.checkbox(
            "Series to draw:",
            choices=[questionary.Choice(f.stem, checked=f.stem in wanted) for f in files],
        ).unsafe_ask()

    for path in files:
        if path.stem in wanted:
            charts = plot_series(path)
            console.print(f"{path.stem}: {', '.join(str(c) for c in charts) or 'not a load_test.py series'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
