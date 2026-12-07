# erp-migration-validator

> **Resumen (ES):** Proyecto de portafolio en construcción (las Fases 1 y 2, el ERP de origen y la migración con defectos plantados, ya funcionan). Simula la migración de datos de un ERP (Dolibarr sobre MariaDB) hacia PostgreSQL, introduce defectos conocidos de forma controlada y construye un **validador** que debe detectar exactamente lo que se plantó. Todo corre en Docker con datos simulados. Se construye en público, por fases.

[![CI](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml/badge.svg)](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml)

**Status: work in progress.** Phases 1 and 2 are done and run: the source ERP with its data, the migration to PostgreSQL and the defect injector. The validator and the second source are the next phases. Each phase is marked as done only when it exists and runs, and the CI proves the setup from scratch on Linux.

## What it is

ERP migrations fail quietly: duplicated customers, orphaned keys, swapped units, invalid IBANs, nulls in required fields. This project builds a small, reproducible lab for that problem:

1. An open-source ERP ([Dolibarr](https://www.dolibarr.org/)) on MariaDB is the **source**, loaded with simulated data (invoicing and finance scope).
2. A **migration** loads the data into PostgreSQL (the **target**).
3. A configurable **defect injector** plants known errors and writes a **manifest** of what it planted.
4. A **validator** (the core of the project) runs rules against source and target, produces a report and checks it against the manifest: *detected = planted*.
5. A second source, a simulated **sales service reached through an API**, is added so the validator also checks consistency between two systems.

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

This starts three things: Dolibarr (the ERP), its database, and an empty PostgreSQL database that the migration will use later. The first run downloads the images and installs Dolibarr with demo data. **Wait 2 to 3 minutes.** If the page below shows an error at first, wait a little and reload.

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

**7. Optional: migrate and plant known errors**

With the data from step 6 in place, copy it to PostgreSQL and break 25 rows on purpose:

```bash
uv run erpval migrate     # a faithful copy of 8 tables into PostgreSQL (about 9,100 rows)
uv run erpval inject      # plants 25 known defects and writes output/manifest.json
```

Open `output/manifest.json` to see exactly what was planted. Run `uv run erpval migrate` again to get a clean copy back. The next phase adds the validator, which must find exactly these 25.

**Something not working?**

| Symptom | What to do |
|---|---|
| `Cannot connect to the Docker daemon` | Open Docker Desktop and wait until it says it is running. |
| The page does not load | Wait 2 to 3 minutes, then reload. Check with `docker compose -f compose/docker-compose.yml ps`. |
| `erpval: this target already has planted defects` | Run `uv run erpval migrate` first (it gives a clean copy), then `inject` again. |
| `connection refused` on `migrate` or `inject` | The databases are not up yet. Run `docker compose -f compose/docker-compose.yml ps` and wait until all three are running. |
| `port is already allocated` | Another program uses port 8080. Run `DOLIBARR_WEB_PORT=8081 docker compose -f compose/docker-compose.yml up -d` and open port 8081 instead. |

> **Resumen (ES):** instala y abre Docker, clona el repositorio, ejecuta el comando del paso 2, espera 2 o 3 minutos y entra en <http://localhost:8080> con usuario `admin` y contraseña `change-me` (valores de demostración). Para parar: `stop`; para borrar todo: `down -v`.

## What data is in play

Dolibarr has 444 tables; the project migrates the 8 that cover invoicing and finance. The generated data is clean on purpose, so that every error found later is one that was planted.

![Source schema: 8 of Dolibarr's 444 tables](docs/source-schema.png)

Details, column by column, and where each defect type will be planted: [docs/source-schema.md](docs/source-schema.md).

## The defect catalog

These are the five errors the injector plants. They are the classic ways an ERP migration goes wrong without anyone noticing.

| Defect | In plain words | Real-life cause | What the validator will check |
|---|---|---|---|
| Duplicated customer | The same customer exists twice | Two systems merged, or a load run twice | Duplicates on name + business id |
| Orphan key | An invoice line points to a product that does not exist | A parent row was lost or loaded in the wrong order | Every link must have a parent |
| Swapped unit | A product weighs 2 "g" instead of 2 "kg" | Different unit codes in each system | Compare values with the source |
| Invalid IBAN | A bank account number that cannot be right | Typing errors, truncated fields | IBAN check digits (mod 97) |
| Null in a required field | An invoice without a date or number | A field that was optional in one system and required in another | Required fields must not be empty |

How each one is planted, and the rules that keep the experiment honest: [docs/injection.md](docs/injection.md).

## Commands

| Command | What it does |
|---|---|
| `uv run erpval --version` | Shows the version. |
| `uv run erpval generate` | Fills the Dolibarr database with clean simulated data. Options: `--seed`, `--customers`, `--products`, `--invoices`, `--dry-run`. |
| `uv run erpval create-target` | Creates the empty tables in PostgreSQL. Option: `--reset`. (`migrate` does it for you.) |
| `uv run erpval migrate` | Copies the 8 tables from Dolibarr to PostgreSQL, unchanged. Options: `--reset`, `--batch-size`. Details: [docs/migration.md](docs/migration.md). |
| `uv run erpval inject` | Plants known defects in PostgreSQL and writes the manifest. Options: `--seed`, `--duplicates`, `--orphans`, `--swapped-units`, `--invalid-ibans`, `--nulls`, `--manifest`. |

The validator command arrives in the next phase.

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Preparation: environment, repository, flow diagram | **done** |
| 1 | Source ERP: Dolibarr + MariaDB in Docker, deterministic data generator, CLI base, CI | **done** |
| 2 | Migration with defects: PostgreSQL target, SQLAlchemy loader, defect injector and manifest | **done** |
| 3 | The validator: YAML rules, row counts, sums, checksums, referential integrity, HTML/Markdown report | planned |
| 4 | Second source: simulated sales API (auth, pagination, rate limits, occasional 500s), extractor, cross-system rules, v1.0 | planned |

## Stack

Python 3.12 (managed with `uv`), Docker Compose, Dolibarr, MariaDB, PostgreSQL, SQLAlchemy, psycopg, pytest, ruff, GitHub Actions.

## Development

```bash
uv sync
uv run ruff check .          # lint
uv run ruff format --check . # formatting
uv run pytest                # unit tests (no database needed)
```

Integration tests run against the real Dolibarr database. Start it as in the quick start, then:

```bash
uv run erpval generate
uv run pytest -m integration
```

The CI (GitHub Actions) does both on every push: first lint and unit tests, then a clean Linux machine that starts Dolibarr and PostgreSQL in Docker with the same command as this README, generates the data twice, migrates it, checks every row, plants the defects and checks the manifest.

## License

MIT. See [LICENSE](LICENSE).
