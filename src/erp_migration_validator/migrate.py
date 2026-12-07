"""Full load: copy the 8 Dolibarr tables (MariaDB) into the PostgreSQL target.

A faithful copy: no cleaning, no fixing. If the source has a problem, the target gets the same
problem. The defect injector (next step) plants new errors *after* this copy, and the validator
has to find them. Rules:

* One transaction. If anything fails, the target stays exactly as it was.
* Re-runnable: each table is emptied first, so running it twice gives the same result.
* Never lose data silently: a value that cannot be stored exactly (for example a number with
  more decimals than its column allows) stops the migration with a clear message.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Engine, create_engine, text

from erp_migration_validator import mapping, target_schema
from erp_migration_validator.generator import database_url

LOSS_TOLERANCE = Decimal("1e-6")  # float noise (2.9999999999) is fine; real digits are not


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class TableResult:
    source: str
    target: str
    source_rows: int
    target_rows: int


def convert(value, sql_type: str, where: str = ""):
    """Turn a value read from MariaDB into one PostgreSQL stores exactly."""
    if value is None:
        return None
    if sql_type in ("INTEGER", "SMALLINT"):
        return int(value)
    if sql_type.startswith("VARCHAR"):
        return str(value)
    if sql_type == "DATE":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        raise MigrationError(f"{where}: {value!r} is not a valid date")
    if sql_type == "TIMESTAMP":
        if isinstance(value, datetime):
            return value
        raise MigrationError(f"{where}: {value!r} is not a valid timestamp")
    if sql_type.startswith("NUMERIC"):
        scale = int(sql_type.rstrip(")").split(",")[1])
        exact = Decimal(str(value))
        stored = exact.quantize(Decimal(1).scaleb(-scale))
        if abs(stored - exact) > LOSS_TOLERANCE:
            raise MigrationError(
                f"{where}: {value!r} does not fit {sql_type} without losing digits"
            )
        return stored
    raise MigrationError(f"{where}: no conversion for type {sql_type}")


def _migrate_table(source_conn, target_conn, table: mapping.TableMap, batch_size: int) -> int:
    target_conn.execute(text(f"TRUNCATE {target_schema.SCHEMA}.{table.target}"))
    select = text(
        f"SELECT {', '.join(c.source for c in table.columns)} FROM {table.source} ORDER BY rowid"
    )
    names = [c.target for c in table.columns]
    insert = text(
        f"INSERT INTO {target_schema.SCHEMA}.{table.target} ({', '.join(names)}) "
        f"VALUES ({', '.join(':' + n for n in names)})"
    )
    copied = 0
    rows = source_conn.execution_options(stream_results=True).execute(select)
    while batch := rows.fetchmany(batch_size):
        params = [
            {
                c.target: convert(v, c.type, f"{table.source}.{c.source} (id {row[0]})")
                for c, v in zip(table.columns, row, strict=True)
            }
            for row in batch
        ]
        target_conn.execute(insert, params)
        copied += len(params)
    return copied


def migrate(
    source: Engine | None = None,
    target: Engine | None = None,
    batch_size: int = 1000,
    reset: bool = False,
) -> list[TableResult]:
    """Copy everything. Returns the row counts per table; raises if any count differs."""
    source = source or create_engine(database_url())
    target = target or create_engine(target_schema.target_url())
    target_schema.create(target, reset=reset)  # creates only what is missing unless reset
    results = []
    with source.connect() as source_conn, target.begin() as target_conn:
        # a fresh copy has no planted defects: clear the injector's marker (see injector.py)
        target_conn.execute(text(f"COMMENT ON SCHEMA {target_schema.SCHEMA} IS NULL"))
        for table in mapping.TABLES:
            _migrate_table(source_conn, target_conn, table, batch_size)
            n_source = source_conn.execute(text(f"SELECT COUNT(*) FROM {table.source}")).scalar()
            n_target = target_conn.execute(
                text(f"SELECT COUNT(*) FROM {target_schema.SCHEMA}.{table.target}")
            ).scalar()
            results.append(TableResult(table.source, table.target, n_source, n_target))
            if n_source != n_target:
                raise MigrationError(f"{table.source}: {n_source} rows read, {n_target} stored")
    return results
