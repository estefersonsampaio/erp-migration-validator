# erp-migration-validator

> **Resumen (ES):** Proyecto de portafolio en construcción (la Fase 1, el ERP de origen con sus datos, ya funciona). Simula la migración de datos de un ERP (Dolibarr sobre MariaDB) hacia PostgreSQL, introduce defectos conocidos de forma controlada y construye un **validador** que debe detectar exactamente lo que se plantó. Todo corre en Docker con datos simulados. Se construye en público, por fases.

[![CI](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml/badge.svg)](https://github.com/estefersonsampaio/erp-migration-validator/actions/workflows/ci.yml)

**Status: work in progress.** Phase 1 (the source ERP and its data) is done and runs. The migration, the defect injector and the validator are the next phases. Each phase is marked as done only when it exists and runs, and the CI proves the setup from scratch on Linux.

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

The first run downloads the images and installs Dolibarr with demo data. **Wait 2 to 3 minutes.** If the page below shows an error at first, wait a little and reload.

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

**Something not working?**

| Symptom | What to do |
|---|---|
| `Cannot connect to the Docker daemon` | Open Docker Desktop and wait until it says it is running. |
| The page does not load | Wait 2 to 3 minutes, then reload. Check with `docker compose -f compose/docker-compose.yml ps`. |
| `port is already allocated` | Another program uses port 8080. Run `DOLIBARR_WEB_PORT=8081 docker compose -f compose/docker-compose.yml up -d` and open port 8081 instead. |

> **Resumen (ES):** instala y abre Docker, clona el repositorio, ejecuta el comando del paso 2, espera 2 o 3 minutos y entra en <http://localhost:8080> con usuario `admin` y contraseña `change-me` (valores de demostración). Para parar: `stop`; para borrar todo: `down -v`.

## What data is in play

Dolibarr has 444 tables; the project migrates the 8 that cover invoicing and finance. The generated data is clean on purpose, so that every error found later is one that was planted.

![Source schema: 8 of Dolibarr's 444 tables](docs/source-schema.png)

Details, column by column, and where each defect type will be planted: [docs/source-schema.md](docs/source-schema.md).

## Commands

| Command | What it does |
|---|---|
| `uv run erpval --version` | Shows the version. |
| `uv run erpval generate` | Fills the Dolibarr database with clean simulated data. Options: `--seed`, `--customers`, `--products`, `--invoices`, `--dry-run`. |

More commands arrive with each phase (migrate, inject defects, validate).

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Preparation: environment, repository, flow diagram | **done** |
| 1 | Source ERP: Dolibarr + MariaDB in Docker, deterministic data generator, CLI base, CI | **done** |
| 2 | Migration with defects: PostgreSQL target, SQLAlchemy loader, defect injector and manifest | planned |
| 3 | The validator: YAML rules, row counts, sums, checksums, referential integrity, HTML/Markdown report | planned |
| 4 | Second source: simulated sales API (auth, pagination, rate limits, occasional 500s), extractor, cross-system rules, v1.0 | planned |

## Stack

Python 3.12 (managed with `uv`), Docker Compose, Dolibarr, MariaDB, PostgreSQL, SQLAlchemy, pytest, ruff, GitHub Actions.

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

The CI (GitHub Actions) does both on every push: first lint and unit tests, then a clean Linux machine that starts Dolibarr in Docker with the same command as this README, generates the data twice and checks it.

## License

MIT. See [LICENSE](LICENSE).
