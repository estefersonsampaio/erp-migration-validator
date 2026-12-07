"""Needs both databases from compose/docker-compose.yml. Run with `pytest -m integration`."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from erp_migration_validator import mapping, target_schema
from erp_migration_validator.generator import database_url

pytestmark = pytest.mark.integration


def _connect(url):
    try:
        return create_engine(url).connect()
    except OperationalError as error:
        pytest.skip(f"database not reachable: {error}")


@pytest.fixture(scope="module")
def source():
    with _connect(database_url()) as conn:
        yield conn


@pytest.fixture(scope="module")
def target():
    engine = create_engine(target_schema.target_url())
    try:
        target_schema.create(engine, reset=True)
    except OperationalError as error:
        pytest.skip(f"target database not reachable: {error}")
    with engine.connect() as conn:
        yield conn


def test_every_mapped_source_column_exists_and_fits(source):
    """The mapping must match the real Dolibarr schema, and text must fit in the target."""
    problems = []
    for table in mapping.TABLES:
        rows = source.execute(
            text(
                "select column_name, data_type, character_maximum_length "
                "from information_schema.columns "
                "where table_schema = database() and table_name = :t"
            ),
            {"t": table.source},
        ).all()
        found = {name: (kind, length) for name, kind, length in rows}
        for column in table.columns:
            if column.source not in found:
                problems.append(f"{table.source}.{column.source} does not exist")
                continue
            kind, length = found[column.source]
            if kind == "varchar" and column.type.startswith("VARCHAR"):
                target_length = int(column.type[8:-1])
                if target_length < length:
                    problems.append(
                        f"{table.source}.{column.source} varchar({length}) > target {target_length}"
                    )
    assert not problems, "\n".join(problems)


def test_target_tables_and_columns_match_the_mapping(target):
    rows = target.execute(
        text(
            "select table_name, column_name from information_schema.columns where table_schema = :s"
        ),
        {"s": target_schema.SCHEMA},
    ).all()
    found = {(t, c) for t, c in rows}
    expected = {(t.target, c.target) for t in mapping.TABLES for c in t.columns}
    assert found == expected


def test_target_has_no_foreign_keys(target):
    count = target.execute(
        text(
            "select count(*) from information_schema.table_constraints "
            "where table_schema = :s and constraint_type = 'FOREIGN KEY'"
        ),
        {"s": target_schema.SCHEMA},
    ).scalar()
    assert count == 0
