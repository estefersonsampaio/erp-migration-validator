"""Needs both databases from compose/docker-compose.yml. Run with `pytest -m integration`."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from erp_migration_validator import mapping, migrate, target_schema
from erp_migration_validator.generator import database_url

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engines():
    source = create_engine(database_url())
    target = create_engine(target_schema.target_url())
    try:
        source.connect().close()
        target.connect().close()
    except OperationalError as error:
        pytest.skip(f"database not reachable: {error}")
    return source, target


def _normal(value):
    """Compare values from both databases without using the migrator's own conversion."""
    if isinstance(value, (float, Decimal)):
        return Decimal(str(value)).normalize()
    return value


def _rows(engine, sql):
    with engine.connect() as conn:
        return [tuple(_normal(v) for v in row) for row in conn.execute(text(sql)).all()]


def test_every_row_arrives_unchanged(engines):
    source, target = engines
    results = migrate.migrate(source, target, reset=True)
    assert all(r.source_rows == r.target_rows for r in results)
    for table in mapping.TABLES:
        src = _rows(
            source,
            f"SELECT {', '.join(c.source for c in table.columns)} FROM {table.source} ORDER BY rowid",
        )
        dst = _rows(
            target,
            f"SELECT {', '.join(c.target for c in table.columns)} "
            f"FROM {target_schema.SCHEMA}.{table.target} ORDER BY id",
        )
        assert src, f"{table.source} has no rows to compare"
        assert src == dst, table.source


def test_running_twice_gives_the_same_result(engines):
    source, target = engines
    first = migrate.migrate(source, target)
    second = migrate.migrate(source, target)
    assert first == second


def test_a_failure_leaves_the_target_untouched(engines, monkeypatch):
    source, target = engines
    migrate.migrate(source, target, reset=True)
    before = {r.target: r.target_rows for r in migrate.migrate(source, target)}

    real = migrate.convert
    calls = {"n": 0}

    def explode_midway(value, sql_type, where=""):
        calls["n"] += 1
        if calls["n"] > 5000:  # well into the run, after several tables were already rewritten
            raise migrate.MigrationError("simulated failure")
        return real(value, sql_type, where)

    monkeypatch.setattr(migrate, "convert", explode_midway)
    with pytest.raises(migrate.MigrationError, match="simulated"):
        migrate.migrate(source, target)
    monkeypatch.undo()

    with target.connect() as conn:
        after = {
            t.target: conn.execute(
                text(f"SELECT COUNT(*) FROM {target_schema.SCHEMA}.{t.target}")
            ).scalar()
            for t in mapping.TABLES
        }
    assert after == before
