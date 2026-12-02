# erp-migration-validator

> **Resumen (ES):** Proyecto de portafolio en construcción. Simula la migración de datos de un ERP (Dolibarr sobre MariaDB) hacia PostgreSQL, introduce defectos conocidos de forma controlada y construye un **validador** que debe detectar exactamente lo que se plantó. Todo corre en Docker con datos simulados. Se construye en público, por fases.

**Status: work in progress.** Nothing below is finished yet. Each phase is marked as done only when it exists and runs.

## What it is

ERP migrations fail quietly: duplicated customers, orphaned keys, swapped units, invalid IBANs, nulls in required fields. This project builds a small, reproducible lab for that problem:

1. An open-source ERP ([Dolibarr](https://www.dolibarr.org/)) on MariaDB is the **source**, loaded with simulated data (invoicing and finance scope).
2. A **migration** loads the data into PostgreSQL (the **target**).
3. A configurable **defect injector** plants known errors and writes a **manifest** of what it planted.
4. A **validator** (the core of the project) runs rules against source and target, produces a report and checks it against the manifest: *detected = planted*.
5. A second source, a simulated **sales service reached through an API**, is added so the validator also checks consistency between two systems.

Everything runs with `docker compose`. All data is simulated. No real client data and no secrets in this repository.

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Preparation: environment, repository, flow diagram | in progress |
| 1 | Source ERP: Dolibarr + MariaDB in Docker, deterministic data generator, CLI base, CI | planned |
| 2 | Migration with defects: PostgreSQL target, SQLAlchemy loader, defect injector and manifest | planned |
| 3 | The validator: YAML rules, row counts, sums, checksums, referential integrity, HTML/Markdown report | planned |
| 4 | Second source: simulated sales API (auth, pagination, rate limits, occasional 500s), extractor, cross-system rules, v1.0 | planned |

## Stack

Python 3.12 (managed with `uv`), Docker Compose, Dolibarr, MariaDB, PostgreSQL, SQLAlchemy, pytest, ruff, GitHub Actions.

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

The Docker setup and the one-command demo arrive in later phases.

## License

MIT. See [LICENSE](LICENSE).
