# Lab instructions

This document gives the full procedure for the lab.
For a short description of the project, read [README.md](README.md).
Polish version: [LAB_INSTRUCTIONS.pl.md](LAB_INSTRUCTIONS.pl.md).

## Contents

- [Before you start](#before-you-start)
- [Run the lab](#run-the-lab)
- [Parameters to change](#parameters-to-change)
- [Where the database files are](#where-the-database-files-are)
- [Architecture](#architecture)
- [Configuration with limits](#configuration-with-limits)
- [Example failure: out of memory](#example-failure-out-of-memory)
- [Heavy queries for manual analysis](#heavy-queries-for-manual-analysis)
- [Migrations](#migrations)
- [Worker dependencies](#worker-dependencies)
- [Tests](#tests)
- [Helper scripts](#helper-scripts)
- [Load test](#load-test)

## Before you start

### Requirements

- Docker with Docker Compose v2 (Docker Desktop on Windows or macOS, Docker Engine on Linux).
- Free ports `5433`, `3001` and `19999`. You can change them in `.env`.
- For the end-to-end test only: `bash`, `curl` and `jq`.

You do not need to install Python or PostgreSQL. All services run in containers.

### Download the data

1. Open https://www.kaggle.com/datasets/krzysztofjamroz/apartment-prices-in-poland.
2. Download the archive and extract it.
3. Copy the 19 files `apartments_pl_*.csv` and `apartments_rent_pl_*.csv` into `data/`.

If you use the Kaggle CLI with an API token, you can do steps 2 and 3 with one command:

```bash
kaggle datasets download -d krzysztofjamroz/apartment-prices-in-poland --unzip -p data/
```

The worker loads every file with a name such as `apartments_pl_2023_08.csv` or `apartments_rent_pl_2024_06.csv`.
For other names, for example `apartments_pl_2023_08 (1).csv`, the worker logs a warning and skips the file.
If the archive has more months than 2024-06, the row counts in this document will be different.

### Add the synthetic rows

The Kaggle files have 266,415 rows. The times and the failures in this document are for 1,000,000 rows.
Before the first start, add the synthetic rows:

```bash
python3 scripts/augment_to_million.py
```

The script needs Python 3.12 or newer and about 1 GB of RAM. It runs for about 20 seconds.
It writes the new rows into the same 19 files in `data/`. Each new row is a changed copy of an original row from the same file.
Its `id` starts with `syn`. The original rows do not change.
The section [Data](README.md#data) of the README describes the changes.

| Command | Result |
|---------|--------|
| `python3 scripts/augment_to_million.py` | 1,000,000 rows in total, seed 42 |
| `python3 scripts/augment_to_million.py --target 500000` | 500,000 rows in total |
| `python3 scripts/augment_to_million.py --target 0` | only the original rows |
| `python3 scripts/augment_to_million.py --seed 7` | other synthetic rows |

The script first removes the synthetic rows that a file already has. You can run it again on the same files.
The same seed gives the same files.

The worker loads each file name only once. If you change the files after the first start, load the data again:

```bash
docker compose down -v
docker compose up -d --build
```

Use `./scripts/count_records.sh` to see the original and the synthetic rows in each file.

### Create the .env file

The `.env` file is not in the repository, because it holds the database password.
Create `.env` in the root of the repository with this content.
Replace `change-me` with your own password. Use only letters and digits, because Netdata puts the password into a connection URL.

```bash
# Time zone of the logs in all containers - set it to the server time zone
TZ=Europe/Warsaw

# Database credentials (shared by postgres, worker, grafana and netdata)
POSTGRES_DB=apartments
POSTGRES_USER=app
POSTGRES_PASSWORD=change-me

# Host ports - change if something already uses them on your machine
POSTGRES_HOST_PORT=5433
GRAFANA_HOST_PORT=3001
NETDATA_HOST_PORT=19999
# Host address for the ports above. 127.0.0.1 = this computer only, 0.0.0.0 = all networks
BIND_ADDRESS=127.0.0.1

# Worker
HEALTH_INTERVAL_SECONDS=5
HEALTH_SLOW_MS=500

# Database limits - used only by docker-compose.limited.yml.
# Container resources (Docker)
PG_CPUS=0.2
PG_MEMORY=128m
PG_SHM_SIZE=64m
# PostgreSQL settings
PG_SHARED_BUFFERS=32MB
PG_WORK_MEM=4MB
PG_MAX_PARALLEL_WORKERS=0
PG_MAX_CONNECTIONS=100
```

## Run the lab

### Step 1. Start the full stack with no limits

```bash
docker compose up -d --build
```

The first start takes about 1 minute.
Docker builds the worker image, pulls the other images and the worker loads the data.
To follow the progress, read the worker logs:

```bash
docker compose logs -f worker
```

When the log shows `Data ready: 1000000 listings from 19 files`, the data is in the database.
Open Grafana and write down the query times. These times are your baseline.

### Step 2. Start the stack with limits

```bash
docker compose -f docker-compose.limited.yml up -d --build
```

Docker recreates only the `postgres` container, now with limits.
The other services continue to run, and the worker does not load the data again.
For the reason, read [Where the database files are](#where-the-database-files-are).

### Step 3. Change the parameters

1. Change the `PG_*` values in `.env`. The values are described in [Parameters to change](#parameters-to-change).
2. Run the same command again:

   ```bash
   docker compose -f docker-compose.limited.yml up -d
   ```

You can also set a parameter for one run only, without a change to the file.
A shell variable has priority over `.env`.

```bash
PG_CPUS=0.5 PG_MEMORY=256m docker compose -f docker-compose.limited.yml up -d
```

To go back to the database with no limits, run `docker compose up -d`.

### Stop the stack

```bash
docker compose down        # stops the containers, the database files stay
docker compose down -v     # stops the containers and deletes all data (the next start loads the data again)
```

`docker compose down` works the same for both Compose files, because they share the project name `apartments`.

## Parameters to change

Change the parameter values in `.env` (the `PG_*` variables), not in `docker-compose.limited.yml`.
After a change, run `docker compose -f docker-compose.limited.yml up -d`.
Docker then recreates the `postgres` container with the new values.
This example gives a weaker server with a larger `work_mem`:

```bash
# .env
PG_CPUS=0.5
PG_MEMORY=256m
PG_WORK_MEM=16MB
```

Only the `postgres` service in `docker-compose.limited.yml` uses the `PG_*` variables. `docker-compose.yml` ignores them.
In `docker-compose.limited.yml`, each parameter has the form `${VARIABLE:-default_value}`.
If the variable is not in `.env` and not in the shell, the value after `:-` applies.

### Container resources (Docker)

| Variable | Compose key | Default | Meaning |
|----------|-------------|---------|---------|
| `PG_CPUS` | `cpus` | `0.2` | The number of CPU cores that the database can use, for example `0.2`, `1` or `2`. Fewer cores make queries and health checks slower. |
| `PG_MEMORY` | `mem_limit` | `128m` | The RAM limit, for example `128m`, `512m` or `1g`. Above the limit, the OOM killer stops the database process. |
| `PG_MEMORY` | `memswap_limit` | `128m` | Memory plus swap. The same value as `mem_limit` means no swap. |
| `PG_SHM_SIZE` | `shm_size` | `64m` | Shared memory in `/dev/shm`. Parallel queries use it. |
| none | `restart` | `unless-stopped` | Supervision: after a failure, Docker starts the database again. |

### PostgreSQL parameters (`command`)

| Variable | PostgreSQL parameter | Default | Meaning |
|----------|----------------------|---------|---------|
| `PG_SHARED_BUFFERS` | `shared_buffers` | `32MB` | The data cache of the database. A smaller cache means more reads from disk. |
| `PG_WORK_MEM` | `work_mem` | `4MB` | Memory for one sort or hash join operation. Less memory moves sorts to disk, which is slower. |
| `PG_MAX_PARALLEL_WORKERS` | `max_parallel_workers_per_gather` | `0` | The number of extra processes for one query. `0` means no parallel execution. |
| `PG_MAX_CONNECTIONS` | `max_connections` | `100` | The maximum number of connections. Above it, PostgreSQL refuses new connections (`too many clients`). |
| none | `log_min_duration_statement` | `1000` | Queries that take more than 1 s go to the log (`docker compose logs postgres`). |

### Example scenarios

Put the values from the "Values" column into `.env`. Keep the other `PG_*` variables as they are.

| Scenario | Values | Expected result |
|----------|----------|-----------------|
| not enough memory | `PG_CPUS=0.2 PG_MEMORY=128m` (defaults) | The OOM killer stops the database process, the database restarts and the worker logs the outage. |
| weak but stable server | `PG_CPUS=0.5 PG_MEMORY=256m` | Queries are 2 to 5 times slower. All services work. |
| sorts on disk | `PG_WORK_MEM=64kB` | The panels with the window function and the self join are about 1.5 to 2 times slower. |
| more resources | `PG_CPUS=4 PG_MEMORY=2g PG_MAX_PARALLEL_WORKERS=4 PG_WORK_MEM=64MB` | Query times are close to the full stack. |

You can add more Docker Compose options to the `postgres` service:

- `cpuset` sets specific cores, for example `"0,1"`.
- `pids_limit` sets a limit on the number of processes.
- `blkio_config` sets a limit on disk reads and writes. It needs the device name.

## Where the database files are

The database files are in the Docker volume `apartments_pgdata`.
To see it, run `docker volume inspect apartments_pgdata`.
Both Compose files use the same volume. The result is:

- The data import runs only once, at the first start of `docker-compose.yml`.
- A switch between the two configurations, `docker compose down` and a computer restart keep the data.
- The worker also records each loaded file in the `data_loads` table and skips it at the next start.

Only `docker compose down -v` deletes the data.

The project uses a Docker volume, not a directory in the project, for a reason.
PostgreSQL needs `0700` permissions on its data directory.
You cannot set these permissions on Windows drives, for example a project on `E:\` in WSL or Docker Desktop.
On such a drive, the database does not start.

### Addresses

| Service | Address | Login |
|---------|---------|-------|
| Grafana | http://localhost:3001 | `admin` / `admin`. You can view the dashboard without a login. |
| Netdata | http://localhost:19999 | No login. You can skip the cloud sign-in window. |
| PostgreSQL | `localhost:5433` | Database `apartments`, user `app`, password from `.env`. |
| Worker logs | `logs/worker.log` | none |

### Access from another computer

The ports listen only on `127.0.0.1`, so only your computer can open the services.
On Windows with WSL 2, the Windows browser can also open `localhost`.
To open the services from another computer, for example a lab virtual machine, set `BIND_ADDRESS=0.0.0.0` in `.env`.
Then run `docker compose up -d`.
Do this only in a trusted network, because Grafana, Netdata and PostgreSQL use the simple lab passwords.

### Port already in use

Change `POSTGRES_HOST_PORT`, `GRAFANA_HOST_PORT` or `NETDATA_HOST_PORT` in `.env`.
Then run `docker compose up -d`.
Only the port on your computer changes. The services in the Docker network connect as before.

### Time zone of the logs

The `TZ` variable in `.env` sets the time zone in all containers. The default is `Europe/Warsaw`.
With it, the times in the worker and PostgreSQL logs agree with the server time.
On a server in a different time zone, set `TZ` to the output of `cat /etc/timezone` (Linux).
You can also use a name from the IANA list, for example `Europe/London`.

## Architecture

```
                         computer (host)
  ┌──────────────────────────────────────────────────────────────────────┐
  │  browser ──► :3001 Grafana                  browser ──► :19999 Netdata │
  └──────────────────────────────────────────────────────────────────────┘
                 │                                        │
  ───────────────┼──────── Docker network (apartments_default) ───────┼──────
                 │ SQL (dashboard)                         │ PostgreSQL metrics
                 ▼                                        ▼
          ┌─────────────┐   migrations, COPY CSV,  ┌──────────────────┐
          │   worker    │ ───────────────────────► │     postgres     │
          │  (Python)   │   health check every 5 s │  PostgreSQL 17   │
          └─────────────┘ ◄─────────────────────── └──────────────────┘
             │       │                                     │
     data/*.csv    logs/worker.log                 pgdata volume
     (read-only)                                       ▲
                                                       │ container CPU / RAM
                                         Netdata (cgroups + docker.sock)
```

### Containers

| Container | Image | Role |
|-----------|-------|------|
| `postgres` | `postgres:17-alpine` | The database. Its files are in the `apartments_pgdata` volume. Health check: `pg_isready`. |
| `worker` | built from `worker/` | Migrations, data import and database availability checks. |
| `grafana` | `grafana/grafana:13.2.3` | Data visualization. Grafana loads the data source and the dashboard at start (provisioning). |
| `netdata` | `netdata/netdata:v2.12.0` | Real-time monitoring of PostgreSQL metrics and container CPU and memory. |

Start order: `postgres` must be healthy (`service_healthy`) before `worker`, `grafana` and `netdata` start.

### What the worker does

1. The worker waits until the database accepts connections.
2. It runs the Alembic migrations (`alembic upgrade head`) from `worker/migrations/versions`.
3. It loads the `data/apartments_*.csv` files with `COPY`, one transaction for each file.
   It records the file name in the `data_loads` table and does not load the file again at the next start.
   The file name gives the offer type (`sale` or `rent`) and the month.
4. Every 5 seconds, it checks the database on a permanent connection and writes the result to `health_checks`.
   - If the connection breaks or the database does not answer, it logs `DATABASE DOWN`.
   - When the database comes back, it logs `DATABASE UP again ... after X s of downtime` and adds a row to `downtime_events`.
   - If a check takes more than `HEALTH_SLOW_MS`, it logs `Database is slow`.
   - If a check takes more than 5 s, PostgreSQL cancels it (`statement_timeout`). The worker logs `Database is slow` and does not record an outage, because the server answered.

The permanent connection has a purpose.
When the OOM killer stops the database process, PostgreSQL closes all connections.
If the database recovers before the next check, the worker still detects the outage.

Example log:

```
ERROR   [health] DATABASE DOWN at 2026-10-12T14:52:12+02:00: consuming input failed: server closed the connection unexpectedly
ERROR   [health] DATABASE UP again at 2026-10-12T14:52:17+02:00 after 5.1 s of downtime
WARNING [health] Database is slow: health check took 812 ms (6 active queries)
```

If the worker stops, for example because the database fails during the import, Docker starts it again (`restart: unless-stopped`).

### Database schema

| Table | Content |
|-------|---------|
| `listings` | Listings: city, size, rooms, floor, build year, coordinates, distances to points of interest, price, offer type and month. |
| `data_loads` | The CSV files that the worker loaded. |
| `health_checks` | The results of the worker checks: response time and the number of active queries. |
| `downtime_events` | The periods of database downtime. |
| `alembic_version` | The current migration version. |

### Grafana dashboard

The dashboard `Apartments - database load` is the home page. It refreshes every 5 min.

- The top row shows the database status from the worker data: the number of listings, the time of the last check, a response time chart, the number of active queries and the list of outages.
- The bottom row shows the heavy queries:
  - the median sale price per m² by month (`percentile_cont`),
  - the gross rental yield by city (sale and rent medians compared),
  - pairs of similar apartments (a self join),
  - the number of offers within about 200 m (a geographic self join, the heaviest query),
  - the biggest price drops of the same listing (the `lag` window function),
  - the price per m² by distance to the city centre.

The City filter at the top limits the queries to the selected cities.
To see how long a query took, open the Query inspector of the panel.

## Configuration with limits

`docker-compose.limited.yml` has the full configuration of all services, the same as `docker-compose.yml`.
Only the `postgres` service is different.
It has resource limits, supervision (`restart: unless-stopped`) and changed PostgreSQL parameters.
For the parameters, read [Parameters to change](#parameters-to-change).
You change the limit values in `.env`, not in this file.
If you change other services, make the same change in both Compose files.

You can see the effect of the limits in three places:

- Grafana shows the query times and the health check response time.
- Netdata shows CPU use against the limit and memory use, in the section for the `apartments-postgres-1` container.
- The worker logs show outages and slow checks.

Measured times of the heaviest panel (laptop with 8 cores and 16 GB, on the original 266,415 rows):

| Mode | Time | Result |
|------|------|--------|
| full stack | about 4 s | OK |
| 0.5 CPU / 256 MB | about 8 s | OK, slower |
| 0.2 CPU / 128 MB (defaults of `docker-compose.limited.yml`) | none | The OOM killer stops the database process, PostgreSQL restarts and the worker logs the outage. |

You can also cause an outage manually:

```bash
docker compose stop postgres
# wait a few seconds
docker compose start postgres
```

## Example failure: out of memory

This is a real run of `docker-compose.limited.yml` (0.2 CPU / 128 MB) during a dashboard refresh.

### 1. PostgreSQL log

Run `docker compose logs postgres`.
The kernel stops the process that runs the heaviest query (the self join).
The database closes all connections and recovers from the WAL.

```
14:52:12.180 CEST [1] LOG:  server process (PID 91) was terminated by signal 9: Killed
14:52:12.180 CEST [1] DETAIL:  Failed process was running: SELECT a.city, count(*) AS "similar pairs", ... FROM listings a JOIN listings b ...
14:52:12.180 CEST [1] LOG:  terminating any other active server processes
14:52:12.280 CEST [420] FATAL:  the database system is in recovery mode
14:52:12.382 CEST [1] LOG:  all server processes terminated; reinitializing
14:52:12.884 CEST [424] LOG:  database system was not properly shut down; automatic recovery in progress
14:52:12.888 CEST [424] LOG:  redo done at 0/99C9740 system usage: CPU: user: 0.00 s, system: 0.00 s, elapsed: 0.00 s
```

`signal 9: Killed` means that the OOM killer stopped the process, because it went above `mem_limit`.
To make sure that the OOM killer stopped the process, run:

```bash
docker inspect apartments-postgres-1 --format '{{.State.OOMKilled}}'   # true
```

### 2. Worker log

The worker writes to `logs/worker.log`:

```
2026-10-12 14:52:12,182 ERROR   [health] DATABASE DOWN at 2026-10-12T14:52:12+02:00: consuming input failed: server closed the connection unexpectedly
2026-10-12 14:52:17,195 ERROR   [health] DATABASE UP again at 2026-10-12T14:52:17+02:00 after 5.1 s of downtime
```

### 3. The downtime_events table

Grafana shows this table in the "Downtime events" panel:

| started_at | ended_at | duration [s] | error |
|------------|----------|--------------|-------|
| 2026-10-12 14:52:12 | 14:52:17 | 5.1 | consuming input failed: server closed the connection unexpectedly |

### 4. Grafana

The panels with queries that ran at the time of the outage show an error.
The error is a red triangle in the corner of the panel, for example:

```
db query error: unexpected EOF
failed to connect to `user=app database=apartments`: ... FATAL: the database system is in recovery mode (SQLSTATE 57P03)
```

At the next refresh (5 min), the panels load again.
The database continues to work, because PostgreSQL recovered by itself.

## Heavy queries for manual analysis

This section gives the queries from the bottom row of the dashboard ("Heavy analytical queries").
You can paste them into `psql`. Each query starts with `EXPLAIN (ANALYZE, BUFFERS)`.
The top row panels (database status) read the small tables `health_checks` and `downtime_events`, so they are not here.

Connect to the database:

```bash
docker compose exec postgres psql -U app -d apartments     # from the container
psql -h localhost -p 5433 -U app -d apartments             # from your computer (password from .env)
```

In `psql`, run `\timing on`. Then `psql` also shows the client-side time after each query.

Notes:

- In Grafana, the queries have the filter `AND city IN ($city)`. The queries below do not have it, which is the same as the City filter set to `All`.
  To limit a query to some cities, add for example `AND city IN ('warszawa', 'krakow')`. In self joins, use `AND a.city IN (...)`.
- `EXPLAIN ANALYZE` runs the query.
  On `docker-compose.limited.yml` with the default limits, queries 3 and 4 can cause an OOM kill and a database restart, the same as from Grafana.
- Without `EXPLAIN (ANALYZE, BUFFERS)`, you get the query as Grafana runs it.
- You can change PostgreSQL parameters for the current session only, without a container restart.
  For example, run `SET work_mem = '64MB';` or `SET max_parallel_workers_per_gather = 0;` and compare the plans.

What to look for in the `EXPLAIN ANALYZE` output:

| Plan element | Meaning |
|--------------|---------|
| `Execution Time` | The total execution time in the database. |
| `Sort Method: external merge  Disk: ...` | The sort did not fit in `work_mem` and went to disk. |
| `Sort Method: quicksort  Memory: ...` | The sort ran in memory. |
| `Seq Scan` / `Index Scan` / `Bitmap Index Scan` | A read of the full table, or a read through an index. |
| `loops=N` | The number of times the node ran. The `actual time` value is for one run. |
| `rows=` in `cost` and in `actual` | The planner estimate and the real value. A large difference means a bad plan. |
| `Workers Launched: N` | The number of parallel processes (`max_parallel_workers_per_gather`). |
| `Buffers: shared hit / read` | Pages from the cache (`shared_buffers`) and pages from disk. |

Measured times (full stack, laptop with 8 cores and 16 GB, default PostgreSQL parameters, on the original 266,415 rows).
On 1,000,000 rows with the `.env` of the lab (4 CPU, 2 GB), query 3 takes about 17 s and query 4 about 92 s:

| # | Panel | `Execution Time` | Main load on the database |
|---|-------|------------------|---------------------------|
| 1 | Median sale price per m² by month | about 0.4 s | `Seq Scan` and a sort on disk (about 8 MB) |
| 2 | Gross rental yield by city | about 0.2 s | two `percentile_cont` aggregations, sort on disk |
| 3 | Similar listing pairs | about 2.3 s | self join (`Merge Join`), about 770,000 candidate pairs |
| 4 | Sale listings within ~200 m | about 3.8 s | self join (`Nested Loop`), 21,501 index passes, the heaviest query |
| 5 | Biggest price drops (window function) | about 0.4 s | `lag` window function, sort on disk (about 16 MB) |
| 6 | Median price per m² by distance to centre | about 0.1 s | `Seq Scan` and a sort on disk (about 12 MB) |

The `listings` table has these indexes: `listings_pkey (id)`, `ix_listings_listing_id (listing_id)` and `ix_listings_offer_month_city (offer_type, snapshot_month, city)`.

### 1. Median price per m² by month (`percentile_cont`)

This query aggregates all sale offers. `percentile_cont` must sort the values in each group.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT to_char(snapshot_month, 'YYYY-MM') AS month,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'warszawa') AS warszawa,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'krakow') AS krakow,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'gdansk') AS gdansk,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'wroclaw') AS wroclaw,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'poznan') AS poznan,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'lodz') AS lodz
FROM listings
WHERE offer_type = 'sale'
GROUP BY 1
ORDER BY 1;
```

### 2. Rental yield by city (sale and rent medians)

This query runs two separate aggregations (sale and rent) by city and number of rooms. Then it joins the results.

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH sale AS (
  SELECT city, rooms, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS price
  FROM listings WHERE offer_type = 'sale' GROUP BY 1, 2
), rent AS (
  SELECT city, rooms, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS price
  FROM listings WHERE offer_type = 'rent' GROUP BY 1, 2
)
SELECT sale.city, round(avg(12 * rent.price / sale.price * 100)::numeric, 2) AS "yield %"
FROM sale JOIN rent USING (city, rooms)
GROUP BY 1
ORDER BY 2 DESC;
```

### 3. Pairs of similar apartments (self join)

This query joins the table to itself: the same city, month and number of rooms, and a size within ±1 m².
The number of pairs grows with the square of the number of offers in a city.
Thus the query uses a lot of CPU and memory.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT a.city,
  count(*) AS "similar pairs",
  round(avg(abs(a.price - b.price))) AS "avg price gap"
FROM listings a
JOIN listings b
  ON a.city = b.city AND a.snapshot_month = b.snapshot_month AND a.offer_type = b.offer_type
 AND a.rooms = b.rooms AND a.id < b.id
 AND abs(a.square_meters - b.square_meters) < 1
WHERE a.offer_type = 'sale'
  AND a.snapshot_month = (SELECT max(snapshot_month) FROM listings)
GROUP BY 1
ORDER BY 2 DESC;
```

### 4. Offers within about 200 m (geographic self join)

This is the heaviest query.
For each offer (about 80,700 on 1,000,000 rows), the database reads all offers from the same city through the index and calculates the distance.
The condition on the coordinates does not use the index.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT a.city, round(count(*)::numeric / count(DISTINCT a.id), 1) AS "avg neighbours"
FROM listings a
JOIN listings b
  ON a.city = b.city AND a.snapshot_month = b.snapshot_month AND a.offer_type = b.offer_type AND a.id <> b.id
 AND abs(a.latitude - b.latitude) < 0.002 AND abs(a.longitude - b.longitude) < 0.003
WHERE a.offer_type = 'sale' AND a.snapshot_month = (SELECT max(snapshot_month) FROM listings)
GROUP BY 1
ORDER BY 2 DESC;
```

### 5. Biggest price drops of the same listing (`lag` window function)

The window function must sort all sale offers by `listing_id` and month.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT city, to_char(snapshot_month, 'YYYY-MM') AS month, rooms, square_meters AS "m²",
  previous_price AS "previous price", price, round(100.0 * (price - previous_price) / previous_price, 1) AS "change %"
FROM (
  SELECT *, lag(price) OVER (PARTITION BY listing_id, offer_type ORDER BY snapshot_month) AS previous_price
  FROM listings
  WHERE offer_type = 'sale'
) t
WHERE previous_price IS NOT NULL
ORDER BY (price - previous_price)::float / previous_price
LIMIT 20;
```

### 6. Price per m² by distance to the centre

This query aggregates almost the full table (sale and rent) and groups by a calculated value.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT floor(centre_distance)::int || '-' || floor(centre_distance)::int + 1 || ' km' AS distance,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE offer_type = 'sale') AS "sale PLN/m²",
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE offer_type = 'rent') * 100 AS "rent PLN/m² x100"
FROM listings
WHERE centre_distance < 12
GROUP BY floor(centre_distance)
ORDER BY floor(centre_distance);
```

## Migrations

The Alembic migrations are in `worker/migrations/versions`. The schema is in `worker/app/models.py`.
The worker runs `alembic upgrade head` at each start.

To generate a new migration after a change to `models.py`, run:

```bash
docker compose run --rm --build worker alembic revision --autogenerate -m "change description"
```

The new file appears in `worker/migrations/versions`.
The worker runs it at its next start (`docker compose up -d --build worker`).

## Worker dependencies

The dependencies are in `worker/pyproject.toml`. The exact versions are in `worker/poetry.lock`.
The Docker image installs them with `poetry install`, so each computer gets the same versions.
To install them outside Docker, run `cd worker && poetry install`.

To add a library without Poetry on your computer, run:

```bash
docker compose run --rm --no-deps -v "$PWD/worker:/app" worker poetry add library-name
docker compose build worker
```

## Tests

```bash
# unit tests (CSV parsing)
docker compose run --rm --no-deps --build worker pytest -q

# end-to-end test of the running stack (needs curl and jq)
./scripts/smoke_test.sh

# tests of the synthetic row generator (in the Poetry environment of bench/)
cd bench && poetry run pytest ../scripts/tests
```

The end-to-end test checks all services: the database, migrations, data, worker, Grafana and Netdata.
It runs each dashboard query through the Grafana API and shows the time.
Run it once on the full stack and once on the stack with limits, then compare the results.

## Helper scripts

### Row counts

```bash
./scripts/count_records.sh
```

The script shows the number of data rows in each `data/apartments_*.csv` file.
It also shows the totals for sale and rent offers.
Rows with an `id` that starts with `syn` are synthetic rows. The script counts them separately from the original rows.

### Query times

```bash
./scripts/query_times.sh
```

The script reads the PostgreSQL log and shows the time of each dashboard query.
For each panel, it shows the last time, the number of runs and the longest time.
It also shows the queries that run at the moment.

The script needs a running stack and the `.env` file.
PostgreSQL writes only queries of 1 s or more to the log.
Only `docker-compose.limited.yml` sets this limit (`log_min_duration_statement=1000`).
On the full stack, the script shows no times.

## Load test

The scripts in `bench/` lower the CPU or the memory limit of the database step by step.
At each step, they run the six heavy queries and record the time, the timeout or the OOM kill of each query.
The results go to CSV files, one file for each series. A second script draws two charts for each series: a map of the results and a time chart.
The full description is in [bench/README.md](bench/README.md).

```bash
cd bench && poetry install && cd ..
./bench/run_report.sh                          # the series of bench/series/lab_report.conf
CHART_LANG=both ./bench/run_report.sh          # charts in English and Polish
ONLY=cpu_lowered_memory_192mb ./bench/run_report.sh   # only one series of the file
TIMEOUTS=10 ./bench/run_report.sh              # a quick check with one short timeout
```

Each run writes into a new folder `results/<date>_<time>/`. The charts go into `en/` and `pl/`. The folder also gets the log of the run and a copy of the series file.
To draw the charts again from the CSV files, without a new measurement, run `poetry run python plot_results.py` in `bench/`.
A full run of `lab_report.conf` takes about 2 to 3 hours. To keep it running after you close the terminal, start it in `tmux`:

```bash
tmux new-session -s loadtest "./bench/run_report.sh; exec bash"
```

Stop the worker before a run (`docker compose stop worker`). Its health checks add load to the database.

Results of a full run (1,000,000 rows, `.env` of the lab):

- Memory lowered at 2 CPU: query 04 takes 90 to 106 s from 512 to 160 MB. At 128 MB, queries 02, 03 and 04 have OOM kills. At 96 MB, every query has an OOM kill.
- CPU lowered at 512 MB: query 04 takes about 90 s at 2 to 1 CPU and 151 s at 0.5 CPU. The light queries take about 1 s at 0.5 CPU and 11 to 14 s at 0.05 CPU. Query 03 crosses 60 s at 0.2 CPU.
- CPU lowered at 256 MB: query 04 takes 82 s at 2 CPU, 151 s at 0.5 CPU and more than 180 s at 0.25 CPU.
- The grid of 192 or 128 MB and 0.5 or 0.25 CPU: the memory limit decides the OOM kills, the CPU limit only makes the queries slower. At 192 MB, 4 queries finish at both CPU limits, about two times slower at 0.25 CPU.
- Near the limit, the result changes from run to run: query 03 had an OOM kill at 192 MB, but finished at 160 MB.
- The OOM kills start at a high limit because `shared_buffers=512MB` does not fit into the memory limit of the container.

## Project structure

```
docker-compose.yml            full stack
docker-compose.limited.yml    full stack with database limits and supervision (limit values in .env)
.env                          passwords, ports, database limits (PG_*), not in the repository
data/                         CSV data files, not in the repository
worker/
  pyproject.toml, poetry.lock dependencies (Poetry)
  app/main.py                 start: migrations -> import -> monitoring
  app/loader.py               CSV import
  app/health.py               database availability monitoring
  app/models.py               database schema (for Alembic)
  migrations/                 Alembic migrations
  tests/                      unit tests
grafana/provisioning/
  datasources/postgres.yml    data source (PostgreSQL)
  dashboards/dashboards.yml   where Grafana loads dashboards from
  dashboards/apartments.json  dashboard
netdata/go.d/                 PostgreSQL collector configuration
scripts/smoke_test.sh         end-to-end test
scripts/count_records.sh      row counts of the CSV files
scripts/augment_to_million.py adds synthetic rows to the CSV files
scripts/query_times.sh        dashboard query times from the PostgreSQL log
bench/                        load test: lowers the limits, times the queries, draws charts
results/                      results of the load test, not in the repository
logs/                         worker logs (created automatically)
LAB_INSTRUCTIONS.md           this document
```
