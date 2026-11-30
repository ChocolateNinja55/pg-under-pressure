# Load test of the limited database

These scripts lower the CPU or memory limit of the `postgres` container step by step.
At each step, they run the SQL files from `queries/` and record the result of each query: the time, a timeout or an OOM kill.
The results go to CSV files. A second script draws charts from them.

The scripts never edit `.env` and never change the data.
At each step, they recreate the `postgres` container of `docker-compose.limited.yml` with new limits.
At the end, they recreate it with the values from `.env`.
After a run, the `postgres` container comes from `docker-compose.limited.yml`, also if the full stack of `docker-compose.yml` ran before.

## Requirements

- Docker with Docker Compose v2.
- Python 3.12 and Poetry.
- The data volume with the `listings` table. Start `docker-compose.yml` once to load the data (see the main README).
- The `.env` file in the repository root.
- A stopped worker: `docker compose stop worker`. Its health checks add load to the database. Start it again after the test.

Install the dependencies:

```bash
cd bench
poetry install
```

## Words used here

- A step is one value of the limit, for example 256 MB.
- A series is a list of steps for one resource. The other resource stays fixed.
- A timeout is the longest time that a query can run (`statement_timeout`). Give several timeouts, for example `60,120,180`, to compare acceptable response times.

## Measure one series

```bash
poetry run python load_test.py
```

The script asks for each value, shows a summary and starts after you agree.
Each question has a flag. A flag sets the default answer. With `--yes`, the script asks nothing:

```bash
poetry run python load_test.py --yes --lower memory --fixed-cpus 2 \
  --mem-steps 512,384,256,128 --timeouts 60,120 --name my_memory_test
```

Without flags, the defaults come from `.env`: the fixed value is `PG_CPUS` or `PG_MEMORY`, and the steps are 1, 1/2, 1/4, 1/8 and 1/16 of it.
If `.env` has no `PG_CPUS` or `PG_MEMORY`, the script uses the defaults of `docker-compose.limited.yml`: 0.2 CPU and 128 MB.
The timeouts, `--start-timeout` and `--heartbeat` must be above 0.
Run `poetry run python load_test.py --help` for all flags.

What the script does with the results:

- It writes one row per query, step and timeout to `<out>/<name>.csv`.
- If every query of a step ends with an OOM kill, a timeout or a failed start, the script skips each later step where neither limit is higher. These steps get the status `skipped`. A later step with one higher limit still runs, for example 128 MB / 0.5 CPU after 192 MB / 0.25 CPU.
- With several timeouts, each longer timeout runs again only the queries that timed out and the skipped steps. The other results are copied.
- At the end, the script starts `postgres` with the limits from `.env` again. If the database does not come back, the script says so, writes `restore_failed` to `status.txt` and ends with the exit code 1.

## Measure several series

`run_report.sh` reads a series file and runs `load_test.py` once for each line. Then it draws the charts.

```bash
./bench/run_report.sh                       # bench/series/lab_report.conf
./bench/run_report.sh my_series.conf        # your own series
TIMEOUTS=10 ./bench/run_report.sh           # one short timeout for every series, for a quick check
```

Each run writes into a new folder `results/<date>_<time>/`. The folder gets:

| File | Content |
|------|---------|
| `<name>.csv` | the results of one series |
| `en/`, `pl/` | the charts, one folder per language: `<name>_map.png` and `<name>_times.png` |
| `run.log` | the full output of the run |
| `status.txt` | one line with the current state (working, finished, interrupted or restore_failed) and where |
| `series.conf` | a copy of the series file |
| `failed.txt` | the series that failed, only if one failed |

To make your own series file, copy `series/lab_report.conf`. The format is in the comments at the top of the file.

### Long runs in tmux

A full run can take hours. Start it in `tmux`, so that it continues when you close the terminal:

```bash
tmux new-session -s loadtest "./bench/run_report.sh; exec bash"
```

Press `Ctrl+b`, then `d`, to leave the session. Run `tmux attach -t loadtest` to come back.
Press `Ctrl+c` in the session to stop the run. The script restores the `.env` limits, writes `interrupted` to `status.txt` and starts no further series.

### Progress

Each line of the output starts with the time.
Before each step, the script shows the series, the timeout round, the step and the limit.
During a long query, it writes a "still working" line every 30 seconds (`--heartbeat`).
To see the current state from another terminal, read `status.txt`:

```bash
watch -n 10 cat results/<folder>/status.txt
```

To run only some series of a file, give their names in `ONLY`.
A merge line runs only if its name is in `ONLY`. Its series must also be in `ONLY`, because the merge reads their CSV files from the same run.

```bash
ONLY=cpu_lowered_memory_192mb,cpu_lowered_memory_128mb ./bench/run_report.sh
CHART_LANG=both ./bench/run_report.sh       # charts in English and Polish
```

## Draw the charts

```bash
poetry run python plot_results.py                          # asks for the folder and the series
poetry run python plot_results.py --yes --in results/2026-11-28_1530
poetry run python plot_results.py --yes --in results/2026-11-28_1530 --lang both
```

The script reads only the CSV files, so you can draw the charts again at any time without a new measurement.
`--lang` sets the language of the chart text: `en` (default), `pl` or `both`.
Each language has its own folder next to the CSV files: `en/` and `pl/`. The file names are the same in both folders.

For each series and language, the script writes two charts into the folder of the language:

| File | Content |
|------|---------|
| `<name>_map.png` | One cell per query and step, colored by the result: ok (with the time), slower than the shortest timeout, timeout, OOM, skipped. The lightest query is at the top. |
| `<name>_times.png` | The time of each query per step. Each timeout is a dashed line and a triangle. An OOM kill is a cross on the line of its query. A failed start is a square at 0 s, off the line. |

## Merge series for an overview

`merge_series.py` merges the CSV files of several series into one new series. Then you draw it like any other series.
Use it to add a few new points to an older series without a new measurement of the old points.

```bash
poetry run python merge_series.py --out results/new/memory_and_cpu_overview.csv \
  results/old/memory_and_cpu_lowered.csv results/new/memory_and_cpu_crossed.csv
poetry run python plot_results.py --yes --lang both --in results/new
```

The file name of `--out` is the name of the new series. The script does not overwrite an existing file.
The steps are sorted from the highest memory limit to the lowest, then from the highest CPU limit.
If two files have the same memory and CPU pair, the rows of the later file win.
The kind of the new series comes from the pairs: one CPU value gives a memory series, one memory value gives a CPU series, other pairs give a series of pairs.

In a series file, a line `merge <name> <series>,<series>` does the same after all series ran.
The series names refer to the CSV files of the same run.
`series/lab_report.conf` uses it: `memory_and_cpu_crossed` measures 192 MB / 0.25 CPU and 128 MB / 0.5 CPU.
With the points 192 MB / 0.5 CPU and 128 MB / 0.25 CPU of `memory_and_cpu_lowered`, they make a 2 x 2 grid.
The grid shows which of the two limits causes the failures. `memory_and_cpu_overview` holds all eight points.

## Add or change a query

Put a `.sql` file into `queries/`. The file name gives the order and the short name, for example `07_my_query.sql`.
If the first line is a comment, the charts use it as the label: `-- Average price by city`.
A second comment line `-- pl: ...` gives the label of the Polish charts: `-- pl: Średnia cena wg miasta`.

## Tests

```bash
poetry run pytest
```

If you get import errors from another project, a global `PYTHONPATH` shadows the Poetry environment.
In that case, run `env -u PYTHONPATH poetry run pytest`.
