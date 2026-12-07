import re

from erp_migration_validator import mapping
from erp_migration_validator.target_schema import SCHEMA, build_metadata


def test_one_target_table_per_mapped_source_table():
    assert len(mapping.TABLES) == 8
    assert len({t.source for t in mapping.TABLES}) == 8
    assert len({t.target for t in mapping.TABLES}) == 8


def test_every_table_has_an_id_and_unique_column_names():
    for table in mapping.TABLES:
        targets = [c.target for c in table.columns]
        sources = [c.source for c in table.columns]
        assert "id" in targets, table.target
        assert len(targets) == len(set(targets)), table.target
        assert len(sources) == len(set(sources)), table.source
        assert table.columns[0].source == "rowid"


def test_links_point_to_real_columns():
    for table, column, parent in mapping.LINKS:
        assert column in [c.target for c in mapping.BY_TARGET[table].columns]
        assert parent in mapping.BY_TARGET


def test_metadata_is_a_landing_zone():
    """Only the primary key is declared: no foreign keys, no NOT NULL, nothing else."""
    metadata = build_metadata()
    assert {t.name for t in metadata.tables.values()} == {t.target for t in mapping.TABLES}
    for table in metadata.tables.values():
        assert table.schema == SCHEMA
        assert not table.foreign_keys
        assert [c.name for c in table.primary_key.columns] == ["id"]
        assert all(c.nullable for c in table.columns if not c.primary_key)


def test_column_types_are_written_as_postgres_sql():
    pattern = re.compile(r"^(INTEGER|SMALLINT|DATE|TIMESTAMP|VARCHAR\(\d+\)|NUMERIC\(\d+,\d+\))$")
    for table in mapping.TABLES:
        for column in table.columns:
            assert pattern.match(column.type), (table.target, column.target, column.type)
