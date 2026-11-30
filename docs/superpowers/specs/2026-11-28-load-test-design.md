# Load test of the limited database: design

Date: 2026-11-28. Status: built and tested. The user guide is in `bench/README.md`.

## Intent

The lab needs numbers and charts for a report, not screenshots.
The report shows a dependency: a heavier query and fewer resources in the container give more OOM kills and timeouts.
The scripts lower the CPU or the memory limit of the `postgres` container step by step. At each step, they run the heavy queries and write the results to CSV files.
A second script draws charts from the CSV files.
The repository is public, so the code holds no values of one lab. Anybody can run their own series.

## Goals

- Measure the queries in `bench/queries/` on the full table (1,000,000 rows).
- Lower the container limits only. The data and the PostgreSQL parameters stay the same.
- Show OOM kills and timeouts.
- Ask for every parameter in the terminal, or take it from a flag. Show a summary before the start.
- Run several series in one command, in a loop, from a configuration file.
- Show the progress with a time on every line, a "still working" line during long queries, and a status file.

## Non-goals

- No statistics in the scripts. The analysis of the CSV files happens outside them.
- No change to the data and no data generator.
- No Grafana, no Netdata, no worker during a run.
- No tuning of PostgreSQL to the limit. `shared_buffers`, `work_mem`, `shm_size` and the parallel workers come from `.env`.

## Constraints

- The scripts never edit `.env`. They set `PG_CPUS` and `PG_MEMORY` in the environment of `docker compose up -d --force-recreate postgres`. A shell variable wins over `.env` in Compose.
- Docker accepts a CPU limit of 0.01 or more and a memory limit of 6 MB or more.
- Python tooling uses Poetry. The dependencies are `psycopg[binary]`, `questionary`, `rich` and `matplotlib`.

## Approaches

| Question | Options | Choice and reason |
|----------|---------|-------------------|
| What is a point | a data size, or a limit value | A limit value. All queries run on the full data. |
| How to change a limit | edit `.env`, `docker update`, or an environment variable for `docker compose` | The environment variable. If the script stops halfway, `.env` stays unchanged. |
| Database client | `psql` through `subprocess`, or `psycopg` 3 | `psycopg` 3. Errors come as exceptions (`QueryCanceled`, `OperationalError`). |
| Terminal input | `input()`, or `questionary` with `rich` | `questionary` and `rich`. Lists, check boxes and tables are easier to read than plain prompts. |
| PostgreSQL parameters | fixed from `.env`, or scaled with the limit | Fixed. The task limits the container only. |
| What one run measures | a fixed set of seven series, or one series | One series. A configuration file lists the series, and a bash wrapper runs them in a loop. |
| Steps | geometric from a minimum and a maximum, or a list | A list. The axes of the charts show round, readable values. |
| Results | one table, or one file for each series | One file for each series. Each series has its own charts, which go into a report one by one. |
| Main chart | time lines, or a map of results | Both. The map shows the dependency of the report best: failures collect where the query is heavy and the limit is low. |

## Series

A series lowers one resource step by step. The other resource stays fixed.

| `--lower` | Lowered | Fixed |
|-----------|---------|-------|
| `memory` | memory, `--mem-steps` | `--fixed-cpus` |
| `cpu` | CPU, `--cpu-steps` | `--fixed-memory` |
| `both` | memory and CPU together, in pairs | nothing |

Without flags, the defaults come from `.env`: the fixed value is `PG_CPUS` or `PG_MEMORY`, and the steps are 1, 1/2, 1/4, 1/8 and 1/16 of it.
If `.env` has no such value, the defaults of `docker-compose.limited.yml` apply: 0.2 CPU and 128 MB.

## One step

1. Recreate `postgres` with the limits of the step.
2. Wait until the database accepts connections (`--start-timeout`, 60 s by default). If it does not, the step gets `start_failed`.
3. For each query: open a connection, set `statement_timeout`, run the query, measure the time without the connection time.

## Query status

| Status | When |
|--------|------|
| `ok` | The query finished. |
| `timeout` | PostgreSQL canceled the query at `statement_timeout`. |
| `oom` | PostgreSQL reported `out of memory`. Or the connection broke, and the container shows a kernel OOM kill: `oom_kill` in `memory.events`, `OOMKilled`, or a higher `RestartCount`. |
| `start_failed` | The database did not start with this limit. |
| `error` | Any other error. `note` holds the message. |
| `skipped` | The stop rule skipped the step. |

## Stop rule

If every query of a step ends with `oom`, `timeout` or `start_failed`, the step failed.
Each later step where neither limit is higher than in a failed step goes into the CSV file with the status `skipped` and a note that the lower limits will also fail.
A later step with one higher limit still runs. This matters in a series of pairs, for example 192 MB / 0.25 CPU, then 128 MB / 0.5 CPU.

## Several timeouts

The timeouts are the response times that the user accepts, for example `60,120,180`.
The first timeout runs every query. Each longer timeout runs again only the queries with `timeout` and the skipped steps.
The other results (`ok`, `oom`, `start_failed` and `error`) are copied, because a longer timeout does not change them.

## End of a run

At the end, and after Ctrl+C, the script starts `postgres` with the limits from `.env` again.
If the database is not ready after one start timeout, the script waits one more start timeout, because crash recovery after an OOM kill takes time.
If it still does not come back, the script writes `restore_failed` to `status.txt` and ends with the exit code 1.
After Ctrl+C, the exit code is 130, and `run_report.sh` starts no further series.

## Output

Each run of the wrapper writes into a new folder `results/<date>_<time>/`:

| File | Content |
|------|---------|
| `<name>.csv` | one row per query, step and timeout |
| `en/<name>_map.png` | one cell per query and step, colored by the result |
| `en/<name>_times.png` | the time of each query per step, one dashed line per timeout |
| `pl/` | the same charts with Polish text, if `--lang pl` or `--lang both` was given |
| `run.log` | the full output |
| `status.txt` | the current state: working, finished, interrupted or restore_failed |
| `series.conf` | a copy of the series file |

CSV columns:

```
timeout_s,series,lowered,step,cpus,memory_mb,query,status,seconds,restarts,note,started_at
```

## Charts

- The map orders the queries from the lightest to the heaviest, measured at the first step. The failures form a step in the bottom right corner.
- A map cell shows the time of the longest timeout that ran the query. A query that finished above the shortest timeout is yellow.
- On the time chart, the line of a query connects its `ok` and `oom` points. A timeout is a triangle on the timeout line. Skipped steps have a grey background. A failed start is a square at 0 s, off the line.
- The labels of the queries come from the comment on the first line of each SQL file.
- The titles are full sentences, for example "Memory limit lowered from 512 to 96 MB, CPU fixed at 2 cores".
- The chart text is in English or in Polish (`--lang`). A Polish query label comes from a `-- pl:` comment line.

## Series of the lab report

`bench/series/lab_report.conf` holds the series of the lab report. They start at 512 MB and 2 CPU:

| Series | Steps | Timeouts | What it shows |
|--------|-------|----------|---------------|
| `memory_lowered_cpu_2` | 512 to 96 MB | 60, 120, 180 | timeouts of the heavy queries, then OOM kills |
| `cpu_lowered_high_range_memory_512mb` | 2 to 0.5 CPU | 60, 120, 180 | the heavy queries cross the timeouts |
| `cpu_lowered_low_range_memory_512mb` | 0.5 to 0.05 CPU, without query 04 | 60 | the light queries slow down |
| `cpu_lowered_memory_256mb` | 2 to 0.25 CPU | 60, 120, 180 | OOM depends on memory, timeouts depend on CPU |
| `cpu_lowered_memory_192mb` | 2 to 0.1 CPU | 60, 120, 180 | the CPU effect close to the OOM limit of the memory |
| `cpu_lowered_memory_128mb` | 2 to 0.1 CPU | 60, 120, 180 | the CPU effect where some queries already have OOM kills |
| `memory_and_cpu_lowered` | 512 MB / 2 CPU to 96 MB / 0.1 CPU | 60 | an overview |
| `memory_and_cpu_crossed` | 192 MB / 0.25 CPU and 128 MB / 0.5 CPU | 60 | the CPU limits of two overview points, swapped |
| `memory_and_cpu_overview` | merge of the two series above, 8 points | 60 | a 2 x 2 grid of memory and CPU inside the overview |

`memory_and_cpu_crossed` adds 192 MB / 0.25 CPU and 128 MB / 0.5 CPU.
The line `merge memory_and_cpu_overview ...` runs `bench/merge_series.py`, which joins them with `memory_and_cpu_lowered` into one overview series.
`merge_series.py` also runs alone, so new points can join an older run without a new measurement of the old points.
The four points 192 or 128 MB and 0.5 or 0.25 CPU show which limit causes the failures.

## Measurements that shaped the ranges

- On 1,000,000 rows with the lab `.env` (4 CPU, 2 GB), query 03 takes about 17 s and query 04 about 92 s.
- At 2 CPU, query 03 has the first OOM kill at about 192 MB. At 96 MB, every query has an OOM kill.
- Near the limit, the result changes from run to run.
- The OOM kills start at a high limit because `shared_buffers=512MB` does not fit into the memory limit.
