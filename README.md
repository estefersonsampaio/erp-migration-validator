# erp-migration-validator

> **Resumen (ES):** Proyecto de portafolio, versión 1.0. Simula la migración de datos de un ERP (Dolibarr sobre MariaDB) hacia PostgreSQL y añade una segunda fuente, un servicio de ventas simulado con API. Planta 37 defectos conocidos (25 en la migración y 12 entre los dos sistemas) y un **validador** con 22 reglas que debe encontrar exactamente esos 37, ni uno más ni uno menos (*detectado = plantado*). Todo corre en Docker, con datos simulados y con un solo comando: `uv run erpval demo`.

[![CI](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml/badge.svg)](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml)

**Status: version 1.0, all four phases done.** The source ERP with its data, the migration to PostgreSQL, a second source (a simulated sales API), the defect injector and the validator, which finds exactly the 37 planted defects (`uv run erpval demo`). The CI proves the whole thing from scratch on a clean Linux machine on every push.

## What it is

ERP migrations fail quietly: duplicated customers, orphaned keys, swapped units, invalid IBANs, nulls in required fields. This project builds a small, reproducible lab for that problem:

1. An open-source ERP ([Dolibarr](https://www.dolibarr.org/)) on MariaDB is the **source**, loaded with simulated data (invoicing and finance scope).
2. A **migration** loads the data into PostgreSQL (the **target**).
3. A configurable **defect injector** plants known errors and writes a **manifest** of what it planted.
4. A **validator** (the core of the project) runs rules against source and target, produces a report and checks it against the manifest: *detected = planted*.
5. A second source, a simulated **sales service reached through an API** (token, pages, request limit, now and then a server error), is copied by an **extractor** into staging tables, so the validator also checks that the two systems agree.

Everything runs with `docker compose`. All data is simulated. No real client data and no secrets in this repository.

## Quick start: see the source ERP running

No programming knowledge needed. You only need **Docker** (Docker Desktop on Mac or Windows, Docker Engine on Linux) installed and open.

**1. Download the project**

```bash
git clone https://github.com/estefersonsampaio/erp-migration-validator.git
cd erp-migration-validator
```

**2. Start the ERP**

```bash
docker compose -f compose/docker-compose.yml up -d
```

This starts four things: Dolibarr (the ERP), its database, an empty PostgreSQL database that the migration will use later, and the simulated sales service. The first run downloads the images, builds the sales service and installs Dolibarr with demo data. **Wait 2 to 3 minutes.** If the page below shows an error at first, wait a little and reload.

**3. Open it in your browser**

- Address: <http://localhost:8080>
- User: `admin`
- Password: `change-me`

These are demo values for a local test lab. They are not secrets, and nothing is reachable from outside your computer.

**4. What you should see**

A small demo company with 27 third parties (customers and suppliers), 22 products, 6 invoices and 6 payments. Try *Third parties* and *Billing* in the menu. The database behind it has 444 tables.

**5. Stop it**

```bash
docker compose -f compose/docker-compose.yml stop
```

Your data is kept. Start it again with the command from step 2. To delete everything and start from zero:

```bash
docker compose -f compose/docker-compose.yml down -v
```

**6. Optional: add more simulated data**

The demo company is tiny. To fill it with a realistic volume (300 customers, 48 products, 1,500 invoices with their 3,773 lines and 1,550 payments), you need [uv](https://docs.astral.sh/uv/) (a Python tool). Then:

```bash
uv sync
uv run erpval generate
```

It is safe to run again: the same command always produces exactly the same data (for different data add `--seed 7`, for example). The demo rows that came with Dolibarr are never touched. Add `--dry-run` to only count rows without writing anything. Refresh the browser and look at *Billing*.

**7. Optional: run the whole experiment**

With the lab running (step 2), one command does everything: it fills Dolibarr with simulated data, copies it to PostgreSQL, copies the sales service's data too, plants 37 known errors (25 in the migration, 12 between the two systems), runs the validator and checks that it found exactly those 37.

```bash
uv sync
uv run erpval demo        # or: make demo
```

It takes a couple of seconds and ends with:

```text
detected = planted: all 37 defects found, nothing else.
```

Open `output/report.html` in your browser to see the validator's report, and `output/manifest.json` to see exactly what was planted.

Prefer to go one step at a time? These are the same steps, one by one:

```bash
uv run erpval generate    # clean simulated data in Dolibarr
uv run erpval migrate     # a faithful copy of 8 tables into PostgreSQL (about 9,100 rows)
uv run erpval extract     # copies the sales API (second source) into staging tables
uv run erpval inject      # photographs the clean copy, then plants 37 known defects
uv run erpval validate    # runs 22 rules, writes output/report.html
uv run erpval compare     # detected = planted?
```

Run `uv run erpval migrate` and `uv run erpval extract` again at any time to get clean copies back.

**Something not working?**

| Symptom | What to do |
|---|---|
| `Cannot connect to the Docker daemon` | Open Docker Desktop and wait until it says it is running. |
| The page does not load | Wait 2 to 3 minutes, then reload. Check with `docker compose -f compose/docker-compose.yml ps`. |
| `erpval: this target already has planted defects` | Run `uv run erpval migrate` first (it gives a clean copy), then `inject` again. |
| `erpval: ... staging tables already have planted defects` | Run `uv run erpval extract` first (it gives a clean copy of the sales data), then `inject` again. |
| `connection refused` on `migrate`, `extract` or `inject` | The lab is not up yet. Run `docker compose -f compose/docker-compose.yml ps` and wait until all four services are running. |
| `port is already allocated` | Another program uses port 8080. Run `DOLIBARR_WEB_PORT=8081 docker compose -f compose/docker-compose.yml up -d` and open port 8081 instead. |

> **Resumen (ES):** instala y abre Docker, clona el repositorio, ejecuta el comando del paso 2, espera 2 o 3 minutos y entra en <http://localhost:8080> con usuario `admin` y contraseña `change-me` (valores de demostración). Para parar: `stop`; para borrar todo: `down -v`.

## What data is in play

Dolibarr has 444 tables; the project migrates the 8 that cover invoicing and finance. The generated data is clean on purpose, so that every error found later is one that was planted.

![Source schema: 8 of Dolibarr's 444 tables](docs/source-schema.png)

Details, column by column, and where each defect type is planted: [docs/source-schema.md](docs/source-schema.md).

The second source is a simulated sales system with a web API (token, pages, request limit, now and then a server error): [docs/sales-api.md](docs/sales-api.md).

## The defect catalog

These are the nine errors the injector plants: five in the migration, four between the two systems. They are the classic ways data goes wrong without anyone noticing.

| Defect | In plain words | Real-life cause | What the validator will check |
|---|---|---|---|
| Duplicated customer | The same customer exists twice | Two systems merged, or a load run twice | Duplicates on name + business id |
| Orphan key | An invoice line points to a product that does not exist | A parent row was lost or loaded in the wrong order | Every link must have a parent |
| Swapped unit | A product weighs 2 "g" instead of 2 "kg" | Different unit codes in each system | Compare values with the source |
| Invalid IBAN | A bank account number that cannot be right | Typing errors, truncated fields | IBAN check digits (mod 97) |
| Null in a required field | An invoice without a date or number | A field that was optional in one system and required in another | Required fields must not be empty |

Four more only appear when two systems are compared, so they are planted in the sales data (3 of each):

| Defect | In plain words | Real-life cause | What the validator checks |
|---|---|---|---|
| Order total differs | The sales order says 120.00, the ERP invoice says 95.00 | Price or discount changed in one system only | Same total on both sides, to the cent |
| Order without invoice | A sales order points to an invoice that does not exist | An invoice was deleted or never created | Every order must find its invoice |
| Customer unknown to the ERP | A sales customer has a tax id the ERP has never seen | A typo, or a customer that only exists in sales | Every sales customer must exist in the ERP |
| Customer twice in sales | The same company appears twice in the sales system | Two sales reps created it separately | No company twice |

A full run plants 25 + 12 = 37 defects. How each one is planted, and the rules that keep the experiment honest: [docs/injection.md](docs/injection.md).

## Commands

| Command | What it does |
|---|---|
| `uv run erpval --version` | Shows the version. |
| `uv run erpval demo` | Runs everything in a row: generate, migrate, extract, inject, validate, compare. Option: `--seed`. Stops at the first step that fails. |
| `uv run erpval generate` | Fills the Dolibarr database with clean simulated data. Options: `--seed`, `--customers`, `--products`, `--invoices`, `--dry-run`. |
| `uv run erpval create-target` | Creates the empty tables in PostgreSQL. Option: `--reset`. (`migrate` does it for you.) |
| `uv run erpval migrate` | Copies the 8 tables from Dolibarr to PostgreSQL, unchanged. Options: `--reset`, `--batch-size`. Details: [docs/migration.md](docs/migration.md). |
| `uv run erpval extract` | Copies customers and orders from the sales API into two staging tables in MySQL, trying again after 429 and 500 answers. Safe to run twice (same result). Options: `--url`, `--token`, `--page-size`, `--seed` (rebuild the service's data for that seed first). Details: [docs/sales-api.md](docs/sales-api.md). |
| `uv run erpval inject` | Plants known defects in PostgreSQL and writes the manifest. Options: `--seed`, `--duplicates`, `--orphans`, `--swapped-units`, `--invalid-ibans`, `--nulls`, `--sales-defects`, `--manifest`. |
| `uv run erpval validate` | Runs the rules in `rules/default.yaml` against PostgreSQL and writes `output/findings.json` plus a readable report (`output/report.html` and `output/report.md`). Options: `--rules`, `--output`, `--list-checks`. Details: [docs/validator.md](docs/validator.md). |
| `uv run erpval compare` | The final test: checks that what the validator found is exactly what was planted (*detected = planted*). Writes `output/comparison.md`. Exit code 1 if anything was missed or unexpected. |

The validator has eleven checks (eight for the migration, three between two systems); the 22 rules that use them are in [rules/default.yaml](rules/default.yaml) and you can add your own in the same file.

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Preparation: environment, repository, flow diagram | **done** |
| 1 | Source ERP: Dolibarr + MariaDB in Docker, deterministic data generator, CLI base, CI | **done** |
| 2 | Migration with defects: PostgreSQL target, SQLAlchemy loader, defect injector and manifest | **done** |
| 3 | The validator: YAML rules, row counts, sums, checksums, referential integrity, HTML/Markdown report, detected = planted | **done** |
| 4 | Second source: simulated sales API (auth, pagination, rate limits, occasional 500s), extractor with retries, cross-system rules, v1.0 | **done** |

## Stack

Python 3.12 (managed with `uv`), Docker Compose, Dolibarr, MariaDB, PostgreSQL, FastAPI, httpx, SQLAlchemy, psycopg, pytest, ruff, GitHub Actions.

## Development

```bash
uv sync
uv run ruff check .          # lint
uv run ruff format --check . # formatting
uv run pytest                # unit tests (no database needed)
```

Integration tests run against the real databases and the sales service. Start the lab as in the quick start, then:

```bash
uv run erpval generate
uv run pytest -m integration
```

The CI (GitHub Actions) does both on every push: first lint and unit tests, then a clean Linux machine that starts everything in Docker with the same command as this README, generates the data twice, copies the sales API twice, migrates, checks every row, plants the defects, runs the validator and checks that detected = planted, and finally runs the one-command demo.

## License

MIT. See [LICENSE](LICENSE).
