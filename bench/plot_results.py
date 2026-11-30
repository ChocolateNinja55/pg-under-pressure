"""Draw the charts of every series in a results folder of load_test.py.

Changes: writes <lang>/<series>_map.png and <lang>/<series>_times.png next to each <series>.csv,
for example en/ and pl/. Safe to re-run: the CSV files stay unchanged.
"""

import argparse
import csv
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import questionary  # noqa: E402
from matplotlib.transforms import offset_copy  # noqa: E402
from rich.console import Console  # noqa: E402

from load_test import RESULTS_DIR, load_queries  # noqa: E402

console = Console()

CELL_COLORS = {"ok": "#4caf50", "slow": "#ffd54f", "timeout": "#ff9800", "oom": "#d32f2f",
               "start_failed": "#7b1fa2", "error": "#616161", "skipped": "#d0d0d0"}
CELL_TEXT_WHITE = {"timeout", "oom", "start_failed", "error"}
LANGS = ["en", "pl"]

# Chart text in each language. The keys with {} take format arguments.
TEXT = {
    "en": {
        "axis_memory": "memory limit [MB]", "axis_cpu": "CPU limit [cores]", "axis_both": "memory and CPU limit",
        "title_memory": "Memory limit lowered from {first} to {last} MB, CPU fixed at {fixed} cores",
        "title_cpu": "CPU limit lowered from {first} to {last} cores, memory fixed at {fixed} MB",
        "title_both": "Memory and CPU lowered together, from {first_mem} MB / {first_cpu} CPU "
                      "to {last_mem} MB / {last_cpu} CPU",
        "title_pairs": "Pairs of memory and CPU limits, from {first_mem} MB / {first_cpu} CPU "
                       "to {last_mem} MB / {last_cpu} CPU",
        "cell_start_failed": "no start", "cell_error": "error", "cell_skipped": "skipped",
        "legend_ok": "ok (time)", "legend_slow": "ok, above {s} s", "legend_timeout": "timeout",
        "legend_oom": "OOM", "legend_start_failed": "no start", "legend_error": "error",
        "legend_skipped": "skipped (stop rule)",
        "timeout_line": "timeout {s} s", "skipped_span": "skipped:\nOOM or too slow",
        "marker_oom": "OOM (color = query)", "marker_timeout": "timeout (color = query)",
        "marker_start_failed": "no start (color = query)",
        "y_axis": "query time [s]",
    },
    "pl": {
        "axis_memory": "limit pamięci [MB]", "axis_cpu": "limit CPU [rdzenie]", "axis_both": "limit pamięci i CPU",
        "title_memory": "Limit pamięci obniżany z {first} do {last} MB, stały limit CPU: {fixed} CPU",
        "title_cpu": "Limit CPU obniżany z {first} do {last} CPU, stały limit pamięci: {fixed} MB",
        "title_both": "Pamięć i CPU obniżane razem, z {first_mem} MB / {first_cpu} CPU "
                      "do {last_mem} MB / {last_cpu} CPU",
        "title_pairs": "Pary limitów pamięci i CPU, od {first_mem} MB / {first_cpu} CPU "
                       "do {last_mem} MB / {last_cpu} CPU",
        "cell_start_failed": "brak startu", "cell_error": "błąd", "cell_skipped": "pominięte",
        "legend_ok": "ok (czas)", "legend_slow": "ok, powyżej {s} s", "legend_timeout": "przekroczony limit czasu",
        "legend_oom": "OOM", "legend_start_failed": "brak startu", "legend_error": "błąd",
        "legend_skipped": "pominięte (reguła stopu)",
        "timeout_line": "limit czasu {s} s", "skipped_span": "pominięte:\nOOM lub zbyt wolno",
        "marker_oom": "OOM (kolor = zapytanie)", "marker_timeout": "przekroczony limit czasu (kolor = zapytanie)",
        "marker_start_failed": "brak startu (kolor = zapytanie)",
        "y_axis": "czas zapytania [s]",
    },
}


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


def query_labels(lang: str) -> dict[str, str]:
    """Label of each query from the leading comments of its SQL file."""
    labels = {}
    for q in load_queries():
        label = q.label if lang == "en" else q.label_in(lang)
        number = q.name.split("_", 1)[0]
        labels[q.name] = f"{number} {label}" if label != q.name and number.isdigit() else label
    return labels


def number(value: str, lang: str) -> str:
    """A number from the CSV file, with a decimal comma in Polish."""
    return value.replace(".", ",") if lang == "pl" else value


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


def step_label(lowered: str, row: dict, lang: str) -> str:
    cpus = number(row["cpus"], lang)
    if lowered == "memory":
        return row["memory_mb"]
    if lowered == "cpu":
        return cpus
    return f"{row['memory_mb']} MB\n{cpus} CPU"


def axis_label(lowered: str, lang: str) -> str:
    return TEXT[lang][f"axis_{lowered}"]


def title(lowered: str, rows: list[dict], lang: str) -> str:
    steps = steps_of(rows)
    first, last = steps[0], steps[-1]
    cpus = {"first_cpu": number(first["cpus"], lang), "last_cpu": number(last["cpus"], lang)}
    if lowered == "memory":
        return TEXT[lang]["title_memory"].format(first=first["memory_mb"], last=last["memory_mb"],
                                                 fixed=cpus["first_cpu"])
    if lowered == "cpu":
        return TEXT[lang]["title_cpu"].format(first=cpus["first_cpu"], last=cpus["last_cpu"],
                                              fixed=first["memory_mb"])
    # "Lowered together" is true only if neither limit goes up again, else the steps are just pairs.
    together = all(float(a[k]) >= float(b[k]) for a, b in pairwise(steps) for k in ("memory_mb", "cpus"))
    key = "title_both" if together else "title_pairs"
    return TEXT[lang][key].format(first_mem=first["memory_mb"], last_mem=last["memory_mb"], **cpus)


def cell(row: dict, shortest_timeout: int, lang: str) -> tuple[str, str]:
    """Cell state and text. A query that finished above the shortest timeout is 'slow'."""
    status = row["status"]
    if status == "ok":
        seconds = float(row["seconds"])
        if seconds > shortest_timeout:
            return "slow", f"{seconds:.0f} s\n(> {shortest_timeout} s)"
        return "ok", f"{number(f'{seconds:.1f}', lang)} s"
    if status == "timeout":
        return status, f"> {row['timeout_s']} s"
    if status == "oom":
        return status, "OOM"
    return status, TEXT[lang].get(f"cell_{status}", status)


def save(fig, path: Path) -> Path:
    fig.tight_layout()
    # "tight" grows the image around long labels and the legend, so no text is cut off.
    fig.savefig(path, dpi=150, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    return path


def chart_path(path: Path, kind: str, lang: str) -> Path:
    folder = path.parent / lang
    folder.mkdir(exist_ok=True)
    return folder / f"{path.stem}_{kind}.png"


def plot_map(path: Path, rows: list[dict], lang: str) -> Path:
    """One cell per query and step, colored by the result."""
    lowered = rows[0]["lowered"]
    best = best_rows(rows)
    steps = steps_of(rows)
    queries = ordered_queries(best)
    shortest = min(int(r["timeout_s"]) for r in rows)

    labels = query_labels(lang)
    # About 0.09 inch per character of the longest label, at the default tick font.
    label_width = 0.09 * max(len(labels.get(q, q)) for q in queries)
    fig, ax = plt.subplots(figsize=(label_width + 1.4 * len(steps), 2 + 0.8 * len(queries)))
    used = set()
    for y, query in enumerate(queries):
        for x, step in enumerate(steps):
            row = best.get((int(step["step"]), query))
            if row is None:
                continue
            state, text = cell(row, shortest, lang)
            used.add(state)
            ax.add_patch(plt.Rectangle((x, y), 0.96, 0.92, color=CELL_COLORS[state]))
            ax.text(x + 0.48, y + 0.46, text, ha="center", va="center", fontsize=10,
                    color="white" if state in CELL_TEXT_WHITE else "black")
    ax.set_xlim(0, len(steps))
    ax.set_ylim(len(queries), 0)
    ax.set_xticks([x + 0.48 for x in range(len(steps))], [step_label(lowered, s, lang) for s in steps])
    ax.set_yticks([y + 0.46 for y in range(len(queries))], [labels.get(q, q) for q in queries])
    ax.set_xlabel(axis_label(lowered, lang))
    ax.set_title(title(lowered, rows, lang), fontsize=10)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    names = {s: TEXT[lang][f"legend_{s}"].format(s=shortest) for s in CELL_COLORS}
    handles = [plt.Rectangle((0, 0), 1, 1, color=CELL_COLORS[s]) for s in CELL_COLORS if s in used]
    ax.legend(handles, [names[s] for s in CELL_COLORS if s in used], loc="upper center",
              bbox_to_anchor=(0.5, 0), ncol=len(used),
              # 45 points below the axes: under the step values and the axis label.
              bbox_transform=offset_copy(ax.transAxes, fig=fig, y=-45, units="points"), fontsize=9, frameon=False)
    return save(fig, chart_path(path, "map", lang))


def plot_times(path: Path, rows: list[dict], lang: str) -> Path:
    """Query time per step, one line per query, one dashed line per timeout."""
    lowered = rows[0]["lowered"]
    best = best_rows(rows)
    steps = steps_of(rows)
    position = {int(s["step"]): x for x, s in enumerate(steps)}
    timeouts = sorted({int(r["timeout_s"]) for r in rows})
    queries = ordered_queries(best)
    labels = query_labels(lang)
    by_query: dict[str, list[dict]] = defaultdict(list)
    for (_, query), row in sorted(best.items()):
        by_query[query].append(row)

    fig, ax = plt.subplots(figsize=(14, 8))
    # Markers of different queries on the same step and value overlap. A small shift keeps them visible.
    shift = {q: 0.05 * (i - (len(queries) - 1) / 2) for i, q in enumerate(queries)}

    def x_of(row: dict, query: str) -> float:
        return position[int(row["step"])] + (0 if row["status"] == "ok" else shift[query])

    for query in queries:
        query_rows = by_query[query]
        # A failed start has no query time, so it stays off the line.
        measured = [r for r in query_rows if r["status"] in {"ok", "oom"}]
        (line,) = ax.plot([x_of(r, query) for r in measured], [float(r["seconds"] or 0) for r in measured],
                          label=labels.get(query, query))
        color = line.get_color()
        ok = [r for r in query_rows if r["status"] == "ok"]
        ax.scatter([x_of(r, query) for r in ok], [float(r["seconds"]) for r in ok], marker="o", s=36, color=color,
                   zorder=3)
        stopped = [r for r in query_rows if r["status"] == "timeout"]
        ax.scatter([x_of(r, query) for r in stopped], [int(r["timeout_s"]) for r in stopped], marker="^", s=80,
                   color=color, edgecolors="black", linewidths=0.6, zorder=3)
        killed = [r for r in query_rows if r["status"] == "oom"]
        ax.scatter([x_of(r, query) for r in killed], [float(r["seconds"] or 0) for r in killed], marker="X", s=110,
                   color=color, edgecolors="black", linewidths=0.6, zorder=4)
        no_start = [r for r in query_rows if r["status"] == "start_failed"]
        ax.scatter([x_of(r, query) for r in no_start], [0] * len(no_start), marker="s", s=70, color=color,
                   edgecolors="black", linewidths=0.6, zorder=4, clip_on=False)

    for timeout in timeouts:
        ax.axhline(timeout, linestyle="--", linewidth=1, color="grey")
        ax.annotate(TEXT[lang]["timeout_line"].format(s=timeout), xy=(0, timeout), xycoords=("axes fraction", "data"),
                    xytext=(4, 3), textcoords="offset points", fontsize=8, color="grey")

    skipped = [position[int(s["step"])] for s in steps
               if all(b["status"] == "skipped" for (st, _), b in best.items() if st == int(s["step"]))]
    if skipped:
        ax.axvspan(min(skipped) - 0.5, max(skipped) + 0.5, color="lightgrey", alpha=0.5, zorder=0)
        ax.annotate(TEXT[lang]["skipped_span"], xy=((min(skipped) + max(skipped)) / 2, 0.5),
                    xycoords=("data", "axes fraction"), ha="center", fontsize=9, color="dimgrey")

    ax.scatter([], [], marker="X", color="white", edgecolors="black", s=110, label=TEXT[lang]["marker_oom"])
    ax.scatter([], [], marker="^", color="white", edgecolors="black", s=80, label=TEXT[lang]["marker_timeout"])
    if any(r["status"] == "start_failed" for r in best.values()):
        ax.scatter([], [], marker="s", color="white", edgecolors="black", s=70,
                   label=TEXT[lang]["marker_start_failed"])
    ax.set_xlim(-0.5, len(steps) - 0.5)
    ax.set_xticks(range(len(steps)), [step_label(lowered, s, lang) for s in steps])
    ax.set_ylim(0, max(timeouts) * 1.1)
    ax.set_ylabel(TEXT[lang]["y_axis"])
    ax.set_xlabel(axis_label(lowered, lang))
    ax.set_title(title(lowered, rows, lang), fontsize=10)
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=9, frameon=False)
    return save(fig, chart_path(path, "times", lang))


def plot_series(path: Path, langs: list[str]) -> list[Path]:
    rows = read_rows(path)
    if not rows or "lowered" not in rows[0]:
        return []
    return [chart for lang in langs for chart in (plot_map(path, rows, lang), plot_times(path, rows, lang))]


def latest_results() -> str:
    folders = sorted(p for p in RESULTS_DIR.glob("*") if p.is_dir())
    return str(folders[-1]) if folders else str(RESULTS_DIR)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--in", dest="folder", default=latest_results(), help="results folder")
    parser.add_argument("--series", default="", help="series names, for example memory_lowered_cpu_2 (default: all)")
    parser.add_argument("--lang", choices=[*LANGS, "both"], default="en",
                        help="language of the chart text; one folder per language (default: en)")
    parser.add_argument("--yes", action="store_true", help="ask nothing")
    args = parser.parse_args()

    if not args.yes:
        if not sys.stdin.isatty():
            console.print("[red]No terminal for questions. Use --yes to run with the flag values.[/]")
            return 2
        args.folder = questionary.path("Results folder:", default=args.folder, only_directories=True).unsafe_ask()
        args.lang = questionary.select("Chart language:", choices=[*LANGS, "both"], default=args.lang).unsafe_ask()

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

    langs = LANGS if args.lang == "both" else [args.lang]
    for path in files:
        if path.stem in wanted:
            charts = plot_series(path, langs)
            console.print(f"{path.stem}: {', '.join(str(c) for c in charts) or 'not a load_test.py series'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
