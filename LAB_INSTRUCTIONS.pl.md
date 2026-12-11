# Instrukcja laboratoryjna

Ten dokument opisuje pełny przebieg laboratorium. Krótki opis projektu jest w [README.md](README.md).
English version: [LAB_INSTRUCTIONS.md](LAB_INSTRUCTIONS.md).

## Spis treści

- [Zanim zaczniesz](#zanim-zaczniesz)
- [Uruchomienie](#uruchomienie)
- [Parametry do zmiany](#parametry-do-zmiany)
- [Gdzie są dane bazy](#gdzie-są-dane-bazy)
- [Architektura](#architektura)
- [Wariant z limitami](#wariant-z-limitami-docker-composelimitedyml)
- [Przykładowy błąd - brak pamięci (OOM)](#przykładowy-błąd---brak-pamięci-oom)
- [Zapytania obciążające bazę](#zapytania-obciążające-bazę-analiza-ręczna)
- [Migracje](#migracje)
- [Zależności workera](#zależności-workera-poetry)
- [Testy](#testy)
- [Skrypty pomocnicze](#skrypty-pomocnicze)
- [Test obciążeniowy](#test-obciążeniowy)

## Zanim zaczniesz

### Wymagania

- Docker z Docker Compose v2 (Docker Desktop na Windows/macOS albo Docker Engine na Linuksie).
- Wolne porty: `5433`, `3001`, `19999` (można je zmienić w `.env`).
- Opcjonalnie do testu end-to-end: `bash`, `curl`, `jq`.

Nie trzeba instalować Pythona, PostgreSQL ani niczego innego - wszystko działa w kontenerach.

### Pobranie danych

Pliki CSV nie są w repozytorium.

1. Otwórz https://www.kaggle.com/datasets/krzysztofjamroz/apartment-prices-in-poland.
2. Pobierz archiwum i rozpakuj je.
3. Skopiuj 19 plików `apartments_pl_*.csv` i `apartments_rent_pl_*.csv` do katalogu `data/`.

Z Kaggle CLI (wymaga tokena API) kroki 2 i 3 to jedna komenda:

```bash
kaggle datasets download -d krzysztofjamroz/apartment-prices-in-poland --unzip -p data/
```

Worker ładuje każdy plik o nazwie w rodzaju `apartments_pl_2023_08.csv` lub `apartments_rent_pl_2024_06.csv`.
Pliki o innych nazwach (np. `apartments_pl_2023_08 (1).csv`) pomija z ostrzeżeniem w logu. Jeśli archiwum ma miesiące
po 2024-06, liczby wierszy będą inne niż w tym dokumencie.

### Dodanie wierszy syntetycznych

Pliki z Kaggle mają 266 415 wierszy. Czasy i awarie opisane w tym dokumencie dotyczą 1 000 000 wierszy.
Przed pierwszym startem dodaj wiersze syntetyczne:

```bash
python3 scripts/augment_to_million.py
```

Skrypt wymaga Pythona 3.12 lub nowszego i około 1 GB RAM. Działa około 20 sekund.
Dopisuje nowe wiersze do tych samych 19 plików w `data/`. Każdy nowy wiersz to zmieniona kopia
oryginalnego wiersza z tego samego pliku, a jego `id` zaczyna się od `syn`. Oryginalne wiersze się nie zmieniają.
Zmiany opisuje sekcja [Data](README.md#data) w README.

| Komenda | Wynik |
|---------|-------|
| `python3 scripts/augment_to_million.py` | razem 1 000 000 wierszy, ziarno 42 |
| `python3 scripts/augment_to_million.py --target 500000` | razem 500 000 wierszy |
| `python3 scripts/augment_to_million.py --target 0` | tylko oryginalne wiersze |
| `python3 scripts/augment_to_million.py --seed 7` | inne wiersze syntetyczne |

Skrypt najpierw usuwa wiersze syntetyczne, które plik już ma, więc można go uruchomić ponownie
na tych samych plikach. To samo ziarno daje te same pliki.

Worker ładuje każdy plik (po nazwie) tylko raz. Jeśli zmienisz pliki po pierwszym starcie, załaduj dane od nowa:

```bash
docker compose down -v
docker compose up -d --build
```

`./scripts/count_records.sh` pokazuje liczbę wierszy oryginalnych i syntetycznych w każdym pliku.

### Plik .env

Pliku `.env` nie ma w repozytorium, bo zawiera hasło do bazy. Utwórz `.env` w głównym katalogu
repozytorium z poniższą zawartością i zamień `change-me` na własne hasło. Użyj tylko liter i cyfr,
bo Netdata wstawia hasło do adresu URL połączenia.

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

## Uruchomienie

Są dwa pliki Docker Compose, każdy z pełną konfiguracją wszystkich usług:

1. **`docker-compose.yml`** - baza bez ograniczeń. Uruchamiany jako pierwszy: tworzy schemat i importuje dane.
2. **`docker-compose.limited.yml`** - ta sama konfiguracja, ale baza ma ograniczone CPU i pamięć,
   zmienione ustawienia PostgreSQL i automatyczny restart (nadzór). Na nim zmienia się parametry
   (ich wartości są w pliku `.env`) i obserwuje, jak wpływają na czas zapytań i stabilność bazy.

### Krok 1. Pełny stack (bez ograniczeń)

```bash
docker compose up -d --build
```

Pierwsze uruchomienie trwa ok. 1 minuty (budowa obrazu workera, pobranie obrazów, import danych).
Postęp widać w logach workera:

```bash
docker compose logs -f worker
```

Gdy pojawi się `Data ready: 1000000 listings from 19 files`, dane są w bazie. Otwórz teraz
Grafanę i zanotuj czasy zapytań - to punkt odniesienia.

### Krok 2. Stack z ograniczeniami

```bash
docker compose -f docker-compose.limited.yml up -d --build
```

Docker odtworzy tylko kontener `postgres` - już z limitami. Pozostałe usługi działają dalej,
a dane nie są importowane ponownie (patrz [Gdzie są dane bazy](#gdzie-są-dane-bazy)).

### Krok 3. Zmiana parametrów

Zmień wartości `PG_*` w pliku `.env` (opis w [Parametry do zmiany](#parametry-do-zmiany))
i uruchom ponownie tę samą komendę:

```bash
docker compose -f docker-compose.limited.yml up -d
```

Parametry można też podać jednorazowo, bez edycji pliku (zmienna w konsoli ma pierwszeństwo przed `.env`):

```bash
PG_CPUS=0.5 PG_MEMORY=256m docker compose -f docker-compose.limited.yml up -d
```

Powrót do bazy bez ograniczeń: `docker compose up -d`.

### Zatrzymanie

```bash
docker compose down        # zatrzymuje kontenery, dane bazy zostają
docker compose down -v     # zatrzymuje i usuwa wszystkie dane (przy następnym starcie import od nowa)
```

`docker compose down` działa tak samo dla obu plików (wspólna nazwa projektu `apartments`).

## Parametry do zmiany

Wartości parametrów zmieniaj w pliku `.env` (zmienne `PG_*`), a nie w `docker-compose.limited.yml`.
Po zmianie uruchom `docker compose -f docker-compose.limited.yml up -d` - Docker odtworzy kontener
`postgres` z nowymi wartościami. Przykład - słabszy serwer z większym `work_mem`:

```bash
# .env
PG_CPUS=0.5
PG_MEMORY=256m
PG_WORK_MEM=16MB
```

Zmienne `PG_*` używa tylko usługa `postgres` w `docker-compose.limited.yml` - `docker-compose.yml`
je pomija. Jednorazowo można też podać zmienną w konsoli (ma pierwszeństwo przed `.env`).
W `docker-compose.limited.yml` każdy parametr ma postać `${ZMIENNA:-wartość_domyślna}`:
wartość po `:-` obowiązuje tylko wtedy, gdy zmiennej nie ma w `.env` ani w konsoli.

### Zasoby kontenera (Docker)

| Zmienna       | Klucz w compose  | Domyślnie | Znaczenie |
|---------------|------------------|-----------|-----------|
| `PG_CPUS`     | `cpus`           | `0.2`     | ile rdzeni CPU może użyć baza (np. `0.2`, `1`, `2`). Mniej = wolniejsze zapytania, rośnie czas healthchecka |
| `PG_MEMORY`   | `mem_limit`      | `128m`    | limit pamięci RAM (np. `128m`, `512m`, `1g`). Przekroczenie = OOM killer zabija proces bazy |
| `PG_MEMORY`   | `memswap_limit`  | `128m`    | pamięć + swap. Ta sama wartość co `mem_limit` oznacza brak swapu |
| `PG_SHM_SIZE` | `shm_size`       | `64m`     | pamięć współdzielona `/dev/shm`, używana przez zapytania równoległe |
| -             | `restart`        | `unless-stopped` | nadzór: po awarii Docker sam uruchamia bazę ponownie |

### Ustawienia PostgreSQL (`command`)

| Zmienna                   | Parametr PostgreSQL               | Domyślnie | Znaczenie |
|---------------------------|-----------------------------------|-----------|-----------|
| `PG_SHARED_BUFFERS`       | `shared_buffers`                  | `32MB`    | pamięć podręczna danych w bazie. Mniej = więcej odczytów z dysku |
| `PG_WORK_MEM`             | `work_mem`                        | `4MB`     | pamięć na sortowanie / hash join w jednej operacji. Mniej = sortowanie na dysku (wolniej) |
| `PG_MAX_PARALLEL_WORKERS` | `max_parallel_workers_per_gather` | `0`       | ile dodatkowych procesów może wykonywać jedno zapytanie. `0` = bez równoległości |
| `PG_MAX_CONNECTIONS`      | `max_connections`                 | `100`     | maksymalna liczba połączeń. Po jej przekroczeniu nowe połączenia są odrzucane (`too many clients`) |
| -                         | `log_min_duration_statement`      | `1000`    | zapytania dłuższe niż 1 s trafiają do logu (`docker compose logs postgres`) |

### Przykładowe scenariusze

Ustawienia z kolumny „Ustawienia” wpisz w `.env` (pozostałe zmienne `PG_*` zostaw bez zmian).

| Scenariusz                    | Ustawienia                              | Czego się spodziewać |
|-------------------------------|-----------------------------------------|----------------------|
| brak pamięci                  | `PG_CPUS=0.2 PG_MEMORY=128m` (domyślne) | OOM killer zabija proces bazy, baza się restartuje, worker loguje awarię |
| słaby serwer, ale stabilny    | `PG_CPUS=0.5 PG_MEMORY=256m`            | zapytania 2-5 razy wolniejsze, wszystko działa |
| sortowanie na dysku           | `PG_WORK_MEM=64kB`                      | wolniejsze panele z funkcją okna i self joinem (ok. 1,5-2 razy) |
| więcej zasobów                | `PG_CPUS=4 PG_MEMORY=2g PG_MAX_PARALLEL_WORKERS=4 PG_WORK_MEM=64MB` | czasy wracają do poziomu zbliżonego do pełnego stacka |

Inne opcje Docker Compose, które można dodać do usługi `postgres`: `cpuset` (konkretne rdzenie, np. `"0,1"`),
`pids_limit` (limit liczby procesów), `blkio_config` (limit odczytu/zapisu dysku - wymaga podania urządzenia).

## Gdzie są dane bazy

Pliki bazy są zapisane na dysku w wolumenie Dockera `apartments_pgdata`
(sprawdzisz go: `docker volume inspect apartments_pgdata`). Oba pliki compose używają tego samego
wolumenu, więc:

- import danych wykonuje się tylko raz - przy pierwszym uruchomieniu `docker-compose.yml`,
- przełączanie między wariantami, `docker compose down` i restart komputera nie usuwają danych,
- dodatkowo worker zapisuje zaimportowane pliki w tabeli `data_loads` i pomija je przy kolejnym starcie.

Dane usuwa dopiero `docker compose down -v`.

Wolumen Dockera zamiast katalogu w projekcie jest celowy: PostgreSQL wymaga uprawnień `0700`
do katalogu danych, a tych nie da się ustawić na dyskach Windows (np. projekt na `E:\` w WSL
lub Docker Desktop) - baza w ogóle by nie wystartowała.

### Adresy

| Usługa       | Adres                     | Logowanie                                  |
|--------------|---------------------------|--------------------------------------------|
| Grafana      | http://localhost:3001     | `admin` / `admin` (podgląd działa bez logowania) |
| Netdata      | http://localhost:19999    | bez logowania (okno logowania do chmury można pominąć) |
| PostgreSQL   | `localhost:5433`          | baza `apartments`, użytkownik `app`, hasło z `.env` |
| Logi workera | `logs/worker.log`         | -                                          |

### Dostęp z innego komputera

Porty nasłuchują tylko na `127.0.0.1`, więc usługi otworzysz tylko na swoim komputerze
(w Windows z WSL 2 działa też `localhost` w przeglądarce Windows). Aby otworzyć je z innego
komputera (np. z maszyny wirtualnej w laboratorium), ustaw `BIND_ADDRESS=0.0.0.0` w `.env`
i uruchom `docker compose up -d`. Rób to tylko w zaufanej sieci - Grafana, Netdata i PostgreSQL
mają proste hasła laboratoryjne.

### Zajęty port?

Zmień `POSTGRES_HOST_PORT`, `GRAFANA_HOST_PORT` lub `NETDATA_HOST_PORT` w `.env` i uruchom
`docker compose up -d`. Zmienia się tylko port na komputerze - usługi w sieci Dockera łączą się dalej tak samo.

### Strefa czasowa logów

Zmienna `TZ` w `.env` (domyślnie `Europe/Warsaw`) ustawia strefę czasową we wszystkich kontenerach,
więc czasy w logach workera i PostgreSQL zgadzają się z czasem serwera. Na serwerze w innej strefie
zmień ją na wynik `cat /etc/timezone` (Linux) lub nazwę strefy z listy IANA, np. `Europe/London`.

## Architektura

```
                         komputer (host)
  ┌──────────────────────────────────────────────────────────────────────┐
  │  przeglądarka ──► :3001 Grafana          przeglądarka ──► :19999 Netdata │
  └──────────────────────────────────────────────────────────────────────┘
                 │                                        │
  ───────────────┼────────── sieć Dockera (apartments_default) ───────┼──────
                 │ SQL (dashboard)                         │ metryki PostgreSQL
                 ▼                                        ▼
          ┌─────────────┐   migracje, COPY CSV,    ┌──────────────────┐
          │   worker    │ ───────────────────────► │     postgres     │
          │  (Python)   │   healthcheck co 5 s     │  PostgreSQL 17   │
          └─────────────┘ ◄─────────────────────── └──────────────────┘
             │       │                                     │
     data/*.csv    logs/worker.log                volumen pgdata
     (tylko odczyt)                                    ▲
                                                       │ CPU / RAM kontenera
                                         Netdata (cgroups + docker.sock)
```

### Kontenery

| Kontener   | Obraz                       | Rola |
|------------|-----------------------------|------|
| `postgres` | `postgres:17-alpine`        | baza danych; pliki w wolumenie `apartments_pgdata`; healthcheck `pg_isready` |
| `worker`   | budowany z `worker/`        | migracje, import danych, monitorowanie dostępności bazy |
| `grafana`  | `grafana/grafana:13.2.3`    | wizualizacja danych z bazy; źródło danych i dashboard ładowane automatycznie (provisioning) |
| `netdata`  | `netdata/netdata:v2.12.0`   | monitoring w czasie rzeczywistym: metryki PostgreSQL oraz CPU / pamięć kontenerów |

Kolejność startu: `postgres` musi być zdrowy (`service_healthy`), dopiero wtedy startują `worker`,
`grafana` i `netdata`.

### Worker - co robi po kolei

1. Czeka, aż baza przyjmuje połączenia.
2. Uruchamia migracje Alembic (`alembic upgrade head`) z katalogu `worker/migrations/versions`.
3. Ładuje pliki `data/apartments_*.csv` poleceniem `COPY`. Każdy plik w jednej transakcji;
   nazwa pliku trafia do tabeli `data_loads`, więc przy kolejnym starcie nie jest ładowany ponownie.
   Z nazwy pliku wynika typ oferty (`sale` / `rent`) i miesiąc.
4. Co 5 sekund sprawdza bazę na stałym połączeniu i zapisuje wynik do `health_checks`.
   - Gdy połączenie się zerwie lub baza nie odpowiada - log `DATABASE DOWN`.
   - Gdy baza wróci - log `DATABASE UP again ... after X s of downtime` i wpis do `downtime_events`.
   - Gdy sprawdzenie trwa dłużej niż `HEALTH_SLOW_MS` - log `Database is slow`.
   - Gdy sprawdzenie trwa dłużej niż 5 s, PostgreSQL je przerywa (`statement_timeout`). Worker loguje
     `Database is slow` i nie zapisuje awarii, bo serwer odpowiedział.

   Stałe połączenie jest celowe: przy awarii (np. OOM killer zabija proces bazy) PostgreSQL zrywa
   wszystkie połączenia, więc worker zauważy nawet awarię, po której baza wstanie przed kolejnym sprawdzeniem.

Przykładowy log:

```
ERROR   [health] DATABASE DOWN at 2026-10-12T14:52:12+02:00: consuming input failed: server closed the connection unexpectedly
ERROR   [health] DATABASE UP again at 2026-10-12T14:52:17+02:00 after 5.1 s of downtime
WARNING [health] Database is slow: health check took 812 ms (6 active queries)
```

Jeśli worker się wyłączy (np. baza padnie w trakcie importu), Docker uruchamia go ponownie (`restart: unless-stopped`).

### Schemat bazy

| Tabela            | Zawartość |
|-------------------|-----------|
| `listings`        | ogłoszenia: miasto, metraż, pokoje, piętro, rok budowy, współrzędne, odległości od POI, cena, typ oferty, miesiąc |
| `data_loads`      | które pliki CSV zostały już załadowane |
| `health_checks`   | wyniki sprawdzeń workera (czas odpowiedzi, liczba aktywnych zapytań) |
| `downtime_events` | okresy niedostępności bazy |
| `alembic_version` | aktualna wersja migracji |

### Dashboard w Grafanie

Dashboard „Apartments - database load” otwiera się jako strona startowa i odświeża co 5 min.

- **Górny rząd - stan bazy** (dane od workera): liczba ogłoszeń, czas ostatniego sprawdzenia,
  wykres czasu odpowiedzi, liczba aktywnych zapytań, lista awarii.
- **Dolny rząd - ciężkie zapytania**:
  - mediana ceny za m² wg miesięcy (`percentile_cont`),
  - rentowność najmu wg miast (porównanie median sprzedaży i najmu),
  - pary podobnych mieszkań (self join tabeli),
  - liczba ofert w promieniu ok. 200 m (geograficzny self join - najcięższe zapytanie),
  - największe spadki cen tego samego ogłoszenia (funkcja okna `lag`),
  - cena za m² wg odległości od centrum.

Filtr **City** u góry ogranicza zapytania do wybranych miast. Czas wykonania zapytania widać
w *Query inspector* panelu.

## Wariant z limitami (`docker-compose.limited.yml`)

Plik zawiera pełną konfigurację wszystkich usług - taką samą jak `docker-compose.yml`. Różni się
tylko usługa `postgres`: ma limity zasobów, nadzór (`restart: unless-stopped`) i zmienione ustawienia
PostgreSQL (opis w [Parametry do zmiany](#parametry-do-zmiany)). Wartości limitów i ustawień zmienia się
w pliku `.env`, nie w tym pliku. Jeśli zmieniasz coś w innych usługach, zmień to w obu plikach.

Efekt limitów widać w Grafanie (czas zapytań, czas odpowiedzi healthchecka), w Netdata
(sekcja kontenera `apartments-postgres-1`: użycie CPU względem limitu, pamięć) i w logach workera.

Zmierzone czasy najcięższego panelu (laptop 8 rdzeni, 16 GB, na oryginalnych 266 415 wierszach):

| Tryb                        | Czas   | Wynik |
|-----------------------------|--------|-------|
| pełny stack                 | ~4 s   | OK |
| 0.5 CPU / 256 MB            | ~8 s   | OK, wolniej |
| 0.2 CPU / 128 MB (domyślne w `docker-compose.limited.yml`) | -      | OOM killer zabija proces bazy, PostgreSQL się restartuje, worker loguje awarię |

Awarię można też wywołać ręcznie: `docker compose stop postgres`, odczekać, `docker compose start postgres`.

## Przykładowy błąd - brak pamięci (OOM)

Prawdziwy przebieg z `docker-compose.limited.yml` (0.2 CPU / 128 MB) podczas odświeżania dashboardu.

**1. Log PostgreSQL** (`docker compose logs postgres`) - jądro zabija proces wykonujący najcięższe
zapytanie (self join), baza zrywa wszystkie połączenia i odtwarza się z WAL:

```
14:52:12.180 CEST [1] LOG:  server process (PID 91) was terminated by signal 9: Killed
14:52:12.180 CEST [1] DETAIL:  Failed process was running: SELECT a.city, count(*) AS "similar pairs", ... FROM listings a JOIN listings b ...
14:52:12.180 CEST [1] LOG:  terminating any other active server processes
14:52:12.280 CEST [420] FATAL:  the database system is in recovery mode
14:52:12.382 CEST [1] LOG:  all server processes terminated; reinitializing
14:52:12.884 CEST [424] LOG:  database system was not properly shut down; automatic recovery in progress
14:52:12.888 CEST [424] LOG:  redo done at 0/99C9740 system usage: CPU: user: 0.00 s, system: 0.00 s, elapsed: 0.00 s
```

`signal 9: Killed` oznacza, że proces zabił OOM killer (przekroczony `mem_limit`).
Potwierdzenie w Dockerze:

```bash
docker inspect apartments-postgres-1 --format '{{.State.OOMKilled}}'   # true
```

**2. Log workera** (`logs/worker.log`):

```
2026-10-12 14:52:12,182 ERROR   [health] DATABASE DOWN at 2026-10-12T14:52:12+02:00: consuming input failed: server closed the connection unexpectedly
2026-10-12 14:52:17,195 ERROR   [health] DATABASE UP again at 2026-10-12T14:52:17+02:00 after 5.1 s of downtime
```

**3. Tabela `downtime_events`** (panel „Downtime events” w Grafanie):

| started_at          | ended_at | duration [s] | error |
|---------------------|----------|--------------|-------|
| 2026-10-12 14:52:12 | 14:52:17 | 5.1          | consuming input failed: server closed the connection unexpectedly |

**4. Grafana** - panele, których zapytania trwały w chwili awarii, pokazują błąd (czerwony trójkąt w rogu panelu), np.:

```
db query error: unexpected EOF
failed to connect to `user=app database=apartments`: ... FATAL: the database system is in recovery mode (SQLSTATE 57P03)
```

Przy następnym odświeżeniu (5 min) panele ładują się znowu - baza działa dalej, bo PostgreSQL sam się odtworzył.

## Zapytania obciążające bazę (analiza ręczna)

Poniżej są zapytania z dolnego rzędu dashboardu („Heavy analytical queries”) w postaci gotowej
do wklejenia w `psql`, każde poprzedzone `EXPLAIN (ANALYZE, BUFFERS)`. Panele z górnego rzędu
(stan bazy) czytają małe tabele `health_checks` i `downtime_events`, więc tu ich nie ma.

Połączenie z bazą:

```bash
docker compose exec postgres psql -U app -d apartments     # z kontenera
psql -h localhost -p 5433 -U app -d apartments             # z komputera (hasło z .env)
```

W `psql` włącz `\timing on` - wtedy po każdym zapytaniu widać też czas po stronie klienta.

Uwagi:

- W Grafanie zapytania zawierają filtr `AND city IN ($city)`. Poniżej go nie ma - to odpowiada
  ustawieniu filtra **City** na `All`. Aby ograniczyć zapytanie do miast, dopisz np.
  `AND city IN ('warszawa', 'krakow')` (w self joinach: `AND a.city IN (...)`).
- `EXPLAIN ANALYZE` naprawdę wykonuje zapytanie. Na `docker-compose.limited.yml` z domyślnymi
  limitami zapytania 3 i 4 mogą wywołać OOM i restart bazy - tak samo jak z Grafany.
- Bez `EXPLAIN (ANALYZE, BUFFERS)` dostajesz samo zapytanie - tak, jak wykonuje je Grafana.
- Parametry PostgreSQL można zmienić tylko dla bieżącej sesji, bez restartu kontenera, np.
  `SET work_mem = '64MB';` albo `SET max_parallel_workers_per_gather = 0;`, i porównać plany.

Na co patrzeć w wyniku `EXPLAIN ANALYZE`:

| Element planu | Znaczenie |
|---------------|-----------|
| `Execution Time` | całkowity czas wykonania w bazie |
| `Sort Method: external merge  Disk: ...` | sortowanie nie zmieściło się w `work_mem` i poszło na dysk |
| `Sort Method: quicksort  Memory: ...` | sortowanie w pamięci |
| `Seq Scan` / `Index Scan` / `Bitmap Index Scan` | odczyt całej tabeli / odczyt przez indeks |
| `loops=N` | ile razy wykonano węzeł (czas `actual time` jest podany dla jednego wykonania) |
| `rows=` w `cost` vs w `actual` | szacunek planisty vs rzeczywistość; duża różnica = zły plan |
| `Workers Launched: N` | liczba procesów równoległych (`max_parallel_workers_per_gather`) |
| `Buffers: shared hit / read` | strony z pamięci podręcznej (`shared_buffers`) / z dysku |

Zmierzone czasy (pełny stack, laptop 8 rdzeni, 16 GB, domyślne ustawienia PostgreSQL, na oryginalnych 266 415 wierszach).
Na 1 000 000 wierszy z `.env` z laboratorium (4 CPU, 2 GB) zapytanie 3 trwa ok. 17 s, a zapytanie 4 ok. 92 s:

| # | Panel | `Execution Time` | Co obciąża bazę |
|---|-------|------------------|-----------------|
| 1 | Median sale price per m² by month | ~0,4 s | `Seq Scan` + sortowanie na dysku (~8 MB) |
| 2 | Gross rental yield by city | ~0,2 s | dwie agregacje `percentile_cont`, sortowanie na dysku |
| 3 | Similar listing pairs | ~2,3 s | self join (`Merge Join`), ok. 770 tys. par kandydatów |
| 4 | Sale listings within ~200 m | ~3,8 s | self join (`Nested Loop`), 21 501 przejść po indeksie - najcięższe |
| 5 | Biggest price drops (window function) | ~0,4 s | funkcja okna `lag`, sortowanie na dysku (~16 MB) |
| 6 | Median price per m² by distance to centre | ~0,1 s | `Seq Scan` + sortowanie na dysku (~12 MB) |

Tabela `listings` ma indeksy: `listings_pkey (id)`, `ix_listings_listing_id (listing_id)`
i `ix_listings_offer_month_city (offer_type, snapshot_month, city)`.

### 1. Mediana ceny za m² wg miesięcy (`percentile_cont`)

Agregacja po wszystkich ofertach sprzedaży. `percentile_cont` musi posortować wartości w każdej grupie.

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

### 2. Rentowność najmu wg miast (mediany sprzedaży i najmu)

Dwie osobne agregacje (sprzedaż i najem) po mieście i liczbie pokoi, potem złączenie wyników.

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

### 3. Pary podobnych mieszkań (self join)

Złączenie tabeli z samą sobą: to samo miasto, miesiąc, liczba pokoi i metraż ±1 m².
Liczba par rośnie z kwadratem liczby ofert w mieście, więc zapytanie zużywa dużo CPU i pamięci.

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

### 4. Liczba ofert w promieniu ok. 200 m (geograficzny self join)

Najcięższe zapytanie. Dla każdej oferty (ok. 80,7 tys. przy 1 000 000 wierszy) baza przegląda przez indeks wszystkie oferty
z tego samego miasta i sprawdza odległość. Warunek na współrzędnych nie korzysta z indeksu.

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

### 5. Największe spadki cen tego samego ogłoszenia (funkcja okna `lag`)

Funkcja okna wymaga posortowania wszystkich ofert sprzedaży po `listing_id` i miesiącu.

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

### 6. Cena za m² wg odległości od centrum

Agregacja po prawie całej tabeli (sprzedaż i najem) z grupowaniem po wyliczonej wartości.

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

## Migracje

Migracje są w `worker/migrations/versions` (Alembic), a schemat opisany w `worker/app/models.py`.
Worker wykonuje `alembic upgrade head` przy każdym starcie.

Wygenerowanie nowej migracji po zmianie `models.py`:

```bash
docker compose run --rm --build worker alembic revision --autogenerate -m "opis zmiany"
```

Nowy plik pojawi się na dysku w `worker/migrations/versions` i zostanie wykonany przy następnym
starcie workera (`docker compose up -d --build worker`).

## Zależności workera (Poetry)

Zależności są w `worker/pyproject.toml`, a dokładne wersje w `worker/poetry.lock`. Obraz Dockera
instaluje je poleceniem `poetry install`, więc na każdym komputerze są te same wersje.
Lokalnie (poza Dockerem) wystarczy `cd worker && poetry install`.

Dodanie biblioteki bez instalowania Poetry na komputerze:

```bash
docker compose run --rm --no-deps -v "$PWD/worker:/app" worker poetry add nazwa-biblioteki
docker compose build worker
```

## Testy

```bash
# testy jednostkowe (parsowanie plików CSV)
docker compose run --rm --no-deps --build worker pytest -q

# test end-to-end działającego stacka (wymaga curl i jq)
./scripts/smoke_test.sh

# testy generatora wierszy syntetycznych (w środowisku Poetry katalogu bench/)
cd bench && poetry run pytest ../scripts/tests
```

Test end-to-end sprawdza wszystkie usługi (baza, migracje, dane, worker, Grafana, Netdata)
i wykonuje każde zapytanie dashboardu przez API Grafany, podając czas. Uruchom go raz
na pełnym stacku i raz na stacku z limitami, żeby porównać wyniki.

## Skrypty pomocnicze

### Liczba wierszy

```bash
./scripts/count_records.sh
```

Skrypt pokazuje liczbę wierszy danych w każdym pliku `data/apartments_*.csv` oraz sumy dla
sprzedaży i najmu. Wiersze, których `id` zaczyna się od `syn`, to wiersze syntetyczne - skrypt
liczy je osobno od oryginalnych.

### Czasy zapytań

```bash
./scripts/query_times.sh
```

Skrypt czyta log PostgreSQL i pokazuje czas każdego zapytania z dashboardu: ostatni czas,
liczbę wykonań i najdłuższy czas. Pokazuje też zapytania, które liczą się w tej chwili.

Skrypt wymaga działającego stacka i pliku `.env`. PostgreSQL zapisuje zapytanie w logu tylko wtedy,
gdy trwa co najmniej 1 s, a ten próg (`log_min_duration_statement=1000`) ustawia tylko
`docker-compose.limited.yml`. Na pełnym stacku skrypt nie pokaże czasów.

## Test obciążeniowy

Skrypty w `bench/` krok po kroku obniżają limit CPU albo pamięci bazy.
W każdym kroku uruchamiają sześć ciężkich zapytań i zapisują dla każdego czas, timeout albo OOM.
Wyniki trafiają do plików CSV, jeden plik na serię. Drugi skrypt rysuje dla każdej serii dwa wykresy: mapę wyników i wykres czasów.
Pełny opis (po angielsku) jest w [bench/README.md](bench/README.md).

```bash
cd bench && poetry install && cd ..
./bench/run_report.sh                          # serie z bench/series/lab_report.conf
CHART_LANG=both ./bench/run_report.sh          # wykresy po angielsku i po polsku
ONLY=cpu_lowered_memory_192mb ./bench/run_report.sh   # tylko jedna seria z pliku
TIMEOUTS=10 ./bench/run_report.sh              # szybkie sprawdzenie z jednym krótkim timeoutem
```

Każde uruchomienie zapisuje do nowego folderu `results/<data>_<godzina>/`. Wykresy trafiają do `en/` i `pl/`. W folderze jest też log przebiegu i kopia pliku serii.
Żeby narysować wykresy ponownie z plików CSV, bez nowego pomiaru, uruchom `poetry run python plot_results.py` w `bench/`.
Pełny przebieg `lab_report.conf` trwa ok. 2-3 godzin. Żeby działał po zamknięciu terminala, uruchom go w `tmux`:

```bash
tmux new-session -s loadtest "./bench/run_report.sh; exec bash"
```

Przed testem zatrzymaj workera (`docker compose stop worker`). Jego sprawdzenia dostępności obciążają bazę.

Wyniki pełnego przebiegu (1 000 000 wierszy, `.env` z laboratorium):

- Pamięć obniżana przy 2 CPU: zapytanie 04 trwa 90-106 s od 512 do 160 MB. Przy 128 MB OOM mają zapytania 02, 03 i 04. Przy 96 MB OOM mają wszystkie zapytania.
- CPU obniżane przy 512 MB: zapytanie 04 trwa ok. 90 s przy 2-1 CPU i 151 s przy 0,5 CPU. Lekkie zapytania trwają ok. 1 s przy 0,5 CPU i 11-14 s przy 0,05 CPU. Zapytanie 03 przekracza 60 s przy 0,2 CPU.
- CPU obniżane przy 256 MB: zapytanie 04 trwa 82 s przy 2 CPU, 151 s przy 0,5 CPU i ponad 180 s przy 0,25 CPU.
- Siatka 192 lub 128 MB i 0,5 lub 0,25 CPU: o OOM decyduje limit pamięci, limit CPU tylko spowalnia zapytania. Przy 192 MB 4 zapytania kończą się przy obu limitach CPU, przy 0,25 CPU ok. dwa razy wolniej.
- Blisko granicy wynik zmienia się między przebiegami: zapytanie 03 miało OOM przy 192 MB, a przy 160 MB się zakończyło.
- OOM zaczyna się przy dużym limicie, bo `shared_buffers=512MB` nie mieści się w limicie pamięci kontenera.

## Struktura projektu

```
docker-compose.yml            pełny stack
docker-compose.limited.yml    cały stack z limitami bazy + nadzorem (wartości limitów w .env)
.env                          hasła, porty, limity bazy (PG_*), nie ma go w repozytorium
data/                         pliki CSV z danymi, nie ma ich w repozytorium
worker/
  pyproject.toml, poetry.lock zależności (Poetry)
  app/main.py                 start: migracje -> import -> monitorowanie
  app/loader.py               import CSV
  app/health.py               monitorowanie dostępności bazy
  app/models.py               schemat bazy (dla Alembic)
  migrations/                 migracje Alembic
  tests/                      testy jednostkowe
grafana/provisioning/
  datasources/postgres.yml    źródło danych (PostgreSQL)
  dashboards/dashboards.yml   skąd Grafana ładuje dashboardy
  dashboards/apartments.json  dashboard
netdata/go.d/                 konfiguracja kolektora PostgreSQL
scripts/smoke_test.sh         test end-to-end
scripts/count_records.sh      liczba wierszy w plikach CSV
scripts/augment_to_million.py dodaje wiersze syntetyczne do plików CSV
scripts/query_times.sh        czasy zapytań z dashboardu z logu PostgreSQL
bench/                        test obciążeniowy: obniża limity, mierzy zapytania, rysuje wykresy
results/                      wyniki testu obciążeniowego, nie ma ich w repozytorium
logs/                         logi workera (tworzone automatycznie)
LAB_INSTRUCTIONS.md           ten dokument po angielsku
LAB_INSTRUCTIONS.pl.md        ten dokument
```
