"""The PostgreSQL target, built from ``mapping.TABLES``.

Design choice: a *landing zone*. Only the primary key is declared. There are no foreign keys,
no NOT NULL and no unique constraints besides the key. A strict schema would reject bad rows at
load time, and then neither the defect injector nor the validator would have anything to find.
Finding them is the job of the validator, not of the database.
"""

from __future__ import annotations

import os

from sqlalchemy import Column, MetaData, Table, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.types import UserDefinedType

from erp_migration_validator.mapping import TABLES

SCHEMA = "erp"


class _Sql(UserDefinedType):
    """A column type written as plain PostgreSQL SQL (the strings in the mapping)."""

    cache_ok = True

    def __init__(self, sql: str):
        self.sql = sql

    def get_col_spec(self, **kw) -> str:
        return self.sql


def build_metadata() -> MetaData:
    metadata = MetaData(schema=SCHEMA)
    for table in TABLES:
        Table(
            table.target,
            metadata,
            *[
                Column(c.target, _Sql(c.type), primary_key=(c.target == table.key))
                for c in table.columns
            ],
        )
    return metadata


def target_url() -> str:
    """Connection URL from the same variables as ``.env.example`` (demo defaults)."""
    env = os.environ.get
    return (
        f"postgresql+psycopg://{env('TARGET_DB_USER', 'target')}:"
        f"{env('TARGET_DB_PASSWORD', 'change-me')}@{env('TARGET_DB_HOST', '127.0.0.1')}:"
        f"{env('TARGET_DB_PORT', '5432')}/{env('TARGET_DB_NAME', 'target')}"
    )


def create(engine: Engine | None = None, reset: bool = False) -> list[str]:
    """Create the schema and its tables. With ``reset``, drop them first. Returns table names."""
    engine = engine or create_engine(target_url())
    metadata = build_metadata()
    with engine.begin() as conn:
        if reset:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        metadata.create_all(conn)
    return [t.name for t in metadata.sorted_tables]
