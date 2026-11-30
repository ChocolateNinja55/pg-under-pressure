# pg-under-pressure

A lab project that measures how PostgreSQL behaves under CPU and memory limits.
The test data is a public data set of Polish apartment listings.

## What the project does

The project runs a PostgreSQL database in Docker Compose and loads 1,000,000 apartment listings into it.
A Grafana dashboard runs heavy analytical queries on this data.
You limit the CPU and memory of the database container and make the PostgreSQL parameters weaker.
Then you watch how query times and database stability change.

The heavy queries use percentiles, a window function and self joins (a table joined to itself).
With a low memory limit, the kernel stops the database process (an OOM kill, "out of memory").
PostgreSQL then recovers from its write-ahead log (WAL).
A Python worker detects the outage and records it in the database.

## Components

| Component | Image | Role |
|-----------|-------|------|
| PostgreSQL 17 | `postgres:17-alpine` | Stores the listings and the health data. |
| Worker | built from `worker/` | Runs Alembic migrations, loads the CSV files with `COPY`, checks the database every 5 s and records downtime. |
| Grafana 13 | `grafana/grafana:13.2.3` | Shows the database status and six heavy analytical queries. |
| Netdata 2 | `netdata/netdata:v2.12.0` | Shows CPU, memory and PostgreSQL metrics in real time. |

The repository has two Compose files with the full set of services.
`docker-compose.yml` starts the database with no limits. You start it first, because it creates the schema and loads the data.
`docker-compose.limited.yml` starts the same services, but the database has resource limits, weaker PostgreSQL parameters and automatic restart.
The limit values come from the `PG_*` variables in `.env`.

## Data

The data comes from [Apartment Prices in Poland](https://www.kaggle.com/datasets/krzysztofjamroz/apartment-prices-in-poland) by Krzysztof Jamroż (license: Apache 2.0).

| Files | Content | Months | Rows |
|-------|---------|--------|------|
| `apartments_pl_YYYY_MM.csv` | sale offers | 2023-08 to 2024-06 | 734,074 (195,568 original) |
| `apartments_rent_pl_YYYY_MM.csv` | rent offers | 2023-11 to 2024-06 | 265,926 (70,847 original) |

The original data set has 266,415 rows. The files add 733,585 synthetic rows, so the table has 1,000,000 rows.
A synthetic row is a changed copy of an original row from the same file. Its `id` starts with `syn`.
The synthetic rows are not real offers. Do not use them as facts about the market.

The listings cover the 15 largest Polish cities.
Each row is one offer in one monthly snapshot, with the asking price, the size, the location and the distances to points of interest.
The CSV files are not in this repository. You download them into `data/` before the first start.

## Quick start

You need Docker with Docker Compose v2 and the free ports `5433`, `3001` and `19999`.

1. Download the 19 CSV files from Kaggle into `data/`.
2. Create the `.env` file. The template is in [LAB_INSTRUCTIONS.md](LAB_INSTRUCTIONS.md#create-the-env-file).
3. Start the stack with no limits:

   ```bash
   docker compose up -d --build
   docker compose logs -f worker
   ```

4. Wait for the log line `Data ready: 1000000 listings from 19 files`.
5. Open Grafana at http://localhost:3001 and Netdata at http://localhost:19999.
6. Start the stack with limits:

   ```bash
   docker compose -f docker-compose.limited.yml up -d --build
   ```

## Load test

`bench/` holds a load test. It lowers the CPU or the memory limit of the database step by step and runs the heavy queries at each step.
It writes the time, the timeout or the OOM kill of each query to CSV files and draws charts from them.
The series to run are in a configuration file, so you can change them without a change to the code.

```bash
./bench/run_report.sh
```

[bench/README.md](bench/README.md) describes the scripts, the configuration file and the charts.

## Lab instructions

[LAB_INSTRUCTIONS.md](LAB_INSTRUCTIONS.md) gives the full procedure. The Polish version is [LAB_INSTRUCTIONS.pl.md](LAB_INSTRUCTIONS.pl.md).
The instructions include:

- the parameters to change and their effect,
- test scenarios and measured query times,
- a real OOM incident, step by step,
- the dashboard queries, ready for `EXPLAIN (ANALYZE, BUFFERS)`,
- migrations, dependencies and tests,
- helper scripts for row counts and query times,
- the load test.

## Security

The stack is for a local lab machine, so it uses simple passwords.
Grafana gives read access without a login and uses the default `admin` / `admin` account.
Netdata runs with extra container privileges and reads the Docker socket.
For this reason, the PostgreSQL, Grafana and Netdata ports listen only on `127.0.0.1` (this computer).
To open them to other computers, set `BIND_ADDRESS=0.0.0.0` in `.env`. Do this only in a trusted network.

## Repository layout

```
docker-compose.yml            full stack, no limits
docker-compose.limited.yml    full stack, database with limits and automatic restart
data/                         CSV files (not in the repository)
worker/                       Python worker: migrations, CSV import, health checks, tests
grafana/provisioning/         Grafana data source and dashboard
netdata/go.d/                 Netdata PostgreSQL collector
bench/                        load test: lowers the limits, times the queries, draws charts (see bench/README.md)
scripts/smoke_test.sh         end-to-end test
scripts/count_records.sh      row counts of the CSV files
scripts/query_times.sh        dashboard query times from the PostgreSQL log
LAB_INSTRUCTIONS.md           full lab procedure
LAB_INSTRUCTIONS.pl.md        full lab procedure in Polish
```
