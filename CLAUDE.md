# erp-migration-validator

Public portfolio project: validates an ERP data migration (Dolibarr on MariaDB -> staging -> PostgreSQL),
with planted defects and a validator that must detect exactly what was planted.

- Python 3.12 via `uv` (`uv sync`, `uv run pytest`, `uv run ruff check`).
- Everything runs in Docker (`docker compose`). Simulated data only. No real client data, no secrets in the repo (`.env` is git-ignored; use `.env.example`).
- License MIT. README in English with a Spanish summary at the top.
- Keep this repo free of anything about job search, LinkedIn or private planning. The roadmap and posts live elsewhere.
