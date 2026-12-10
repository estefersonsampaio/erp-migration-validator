"""Needs both databases from compose/docker-compose.yml. Run with `pytest -m integration`.

The key check: after injecting, the ONLY differences between source and target are the ones
written in the manifest. That is the promise the validator will be measured against.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from erp_migration_validator import injector, mapping, migrate, target_schema
from erp_migration_validator.generator import ID_BASE, database_url, is_valid_iban

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("fresh_staging")]
S = target_schema.SCHEMA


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


@pytest.fixture()
def planted(engines, tmp_path):
    """A fresh copy with defects planted. Returns (manifest, path)."""
    source, target = engines
    migrate.migrate(source, target)
    path = tmp_path / "manifest.json"
    return injector.inject(injector.InjectorConfig(sales_defects=0), target, path), path


def _norm(v):
    return Decimal(str(v)).normalize() if isinstance(v, (float, Decimal)) else v


def _source_rows(source, table):
    cols = ", ".join(c.source for c in table.columns)
    with source.connect() as conn:
        rows = conn.execute(text(f"SELECT {cols} FROM {table.source}")).all()
    return {r[0]: tuple(_norm(v) for v in r) for r in rows}


def _target_rows(target, table):
    cols = ", ".join(c.target for c in table.columns)
    with target.connect() as conn:
        rows = conn.execute(text(f"SELECT {cols} FROM {S}.{table.target}")).all()
    return {r[0]: tuple(_norm(v) for v in r) for r in rows}


def test_target_differs_from_source_exactly_as_the_manifest_says(engines, planted):
    source, target = engines
    manifest, _ = planted
    found = set()
    for table in mapping.TABLES:
        src, dst = _source_rows(source, table), _target_rows(target, table)
        names = [c.target for c in table.columns]
        for row_id in dst.keys() - src.keys():
            found.add((table.target, row_id, None))  # rows that only exist in the target
        assert src.keys() - dst.keys() == set(), "the injector must not delete rows"
        for row_id in src.keys() & dst.keys():
            for name, a, b in zip(names, src[row_id], dst[row_id], strict=True):
                if a != b:
                    found.add((table.target, row_id, name))
    expected = {(d["table"], d["row_id"], d["column"]) for d in manifest["defects"]}
    assert found == expected
    assert len(manifest["defects"]) == 25


def test_every_defect_is_what_the_manifest_claims(engines, planted):
    _, target = engines
    manifest, _ = planted
    with target.connect() as conn:
        for d in manifest["defects"]:
            if d["type"] == "duplicate_customer":
                rows = conn.execute(
                    text(
                        f"SELECT COUNT(*) FROM {S}.third_party WHERE id IN (:a, :b) "
                        f"GROUP BY name, business_id"
                    ),
                    {"a": d["row_id"], "b": d["related_id"]},
                ).all()
                assert rows == [(2,)], d["id"]
                continue
            value = conn.execute(
                text(f"SELECT {d['column']} FROM {S}.{d['table']} WHERE id = :id"),
                {"id": d["row_id"]},
            ).scalar()
            if d["type"] == "null_required":
                assert value is None, d["id"]
            elif d["type"] == "invalid_iban":
                assert not is_valid_iban(value) and is_valid_iban(d["before"]), d["id"]
            elif d["type"] == "orphan_key":
                parent = {"product_id": "product", "invoice_id": "invoice"}.get(
                    d["column"], "third_party"
                )
                exists = conn.execute(
                    text(f"SELECT COUNT(*) FROM {S}.{parent} WHERE id = :v"), {"v": value}
                ).scalar()
                assert exists == 0, d["id"]
            elif d["type"] == "swapped_unit":
                assert value == d["after"] != d["before"], d["id"]


def test_only_generated_rows_are_touched(engines, planted):
    manifest, _ = planted
    for d in manifest["defects"]:
        assert d["row_id"] >= ID_BASE
        if d["related_id"] is not None:
            assert d["related_id"] >= ID_BASE


def test_same_seed_gives_the_same_manifest(engines, tmp_path):
    source, target = engines
    texts = []
    for i in range(2):
        migrate.migrate(source, target)
        path = tmp_path / f"m{i}.json"
        injector.inject(injector.InjectorConfig(seed=7, sales_defects=0), target, path)
        texts.append(path.read_text())
    assert texts[0] == texts[1]


def test_the_manifest_file_matches_the_returned_manifest(planted):
    manifest, path = planted
    assert injector.load_manifest(path) == manifest
    assert sum(manifest["planted"].values()) == len(manifest["defects"])


def test_a_second_injection_is_refused_until_the_next_migration(engines, planted, tmp_path):
    source, target = engines
    with pytest.raises(injector.InjectionError, match="already has planted defects"):
        injector.inject(injector.InjectorConfig(sales_defects=0), target, tmp_path / "again.json")
    assert not (tmp_path / "again.json").exists()
    migrate.migrate(source, target)  # a fresh copy clears the marker
    injector.inject(injector.InjectorConfig(sales_defects=0), target, tmp_path / "again.json")


def test_a_failure_leaves_the_target_and_the_manifest_untouched(engines, monkeypatch, tmp_path):
    source, target = engines
    migrate.migrate(source, target)
    before = {t.target: _target_rows(target, t) for t in mapping.TABLES}
    real = injector._apply
    calls = {"n": 0}

    def explode_midway(conn, defect):
        calls["n"] += 1
        if calls["n"] > 12:
            raise injector.InjectionError("simulated failure")
        real(conn, defect)

    monkeypatch.setattr(injector, "_apply", explode_midway)
    path = tmp_path / "manifest.json"
    with pytest.raises(injector.InjectionError, match="simulated"):
        injector.inject(injector.InjectorConfig(sales_defects=0), target, path)
    monkeypatch.undo()
    assert {t.target: _target_rows(target, t) for t in mapping.TABLES} == before
    assert not path.exists()
    injector.inject(
        injector.InjectorConfig(sales_defects=0), target, path
    )  # still possible afterwards


def test_sales_defects_are_in_the_staging_tables_as_the_manifest_says(engines, tmp_path):
    source, target = engines
    migrate.migrate(source, target)
    manifest = injector.inject(injector.InjectorConfig(), target, tmp_path / "m.json")
    sales = [d for d in manifest["defects"] if d["table"].startswith("stg_")]
    assert len(sales) == 12 and manifest["planted"]["order_total_mismatch"] == 3
    with source.connect() as conn:
        for d in sales:
            if d["type"] == "customer_duplicated_in_sales":
                rows = conn.execute(
                    text("SELECT tax_id FROM stg_sales_customer WHERE id IN (:a, :b)"),
                    {"a": d["row_id"], "b": d["related_id"]},
                ).all()
                assert len(rows) == 2 and rows[0][0] == rows[1][0]
            else:
                value = conn.execute(
                    text(f"SELECT {d['column']} FROM {d['table']} WHERE id = :id"),
                    {"id": d["row_id"]},
                ).scalar_one()
                assert str(value) == str(d["after"])
                assert str(value) != str(d["before"])


def test_a_second_injection_is_refused_until_the_sales_data_is_copied_again(engines, tmp_path):
    from erp_migration_validator import extractor

    source, target = engines
    migrate.migrate(source, target)
    injector.inject(injector.InjectorConfig(), target, tmp_path / "m.json")
    migrate.migrate(source, target)  # a clean target, but the staging tables still have defects
    with pytest.raises(injector.InjectionError, match="erpval extract"):
        injector.inject(injector.InjectorConfig(), target, tmp_path / "m2.json")
    extractor.extract("http://127.0.0.1:8000", "demo-token", source, seed=42)
    injector.inject(injector.InjectorConfig(), target, tmp_path / "m2.json")  # now it works


def test_without_the_staging_tables_the_injector_says_what_to_run(engines, tmp_path):
    source, target = engines
    migrate.migrate(source, target)
    with source.begin() as conn:
        conn.execute(text("DROP TABLE stg_marker"))
    try:
        with pytest.raises(injector.InjectionError, match="erpval extract"):
            injector.inject(injector.InjectorConfig(), target, tmp_path / "m.json")
    finally:
        with source.begin() as conn:
            conn.execute(text("CREATE TABLE IF NOT EXISTS stg_marker (note VARCHAR(100))"))
