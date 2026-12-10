"""Needs both databases from compose/docker-compose.yml. Run with `pytest -m integration`.

The key checks of the project: on a clean copy the validator finds only what the demo data
already had; after the injector it finds exactly the manifest on top of that.
"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from erp_migration_validator import checks, injector, migrate, rules, target_schema, validator
from erp_migration_validator.generator import ID_BASE, database_url

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("fresh_staging")]


@pytest.fixture(scope="module")
def engines():
    source, target = create_engine(database_url()), create_engine(target_schema.target_url())
    try:
        source.connect().close()
        target.connect().close()
    except OperationalError as error:
        pytest.skip(f"database not reachable: {error}")
    return source, target


def _validate(source, target):
    report = validator.run(rules.load_rules("rules/default.yaml"), checks.Context(source, target))
    assert not report.failed_rules, [r.error for r in report.failed_rules]
    return report


def _row_level(report):
    return {f.key() for f in report.findings if f.row_id is not None}


def test_a_clean_copy_only_shows_what_the_demo_data_already_had(engines):
    source, target = engines
    migrate.migrate(source, target)
    report = _validate(source, target)
    assert report.findings, "the Dolibarr demo data has invalid IBANs, the baseline is not empty"
    assert {f.rule_id for f in report.findings} == {"iban-is-valid"}
    assert all(f.row_id < ID_BASE for f in report.findings), "only demo rows, never generated"


def test_it_finds_exactly_what_was_planted_on_top_of_the_baseline(engines, tmp_path):
    source, target = engines
    migrate.migrate(source, target)
    baseline = _row_level(_validate(source, target))
    manifest = injector.inject(
        injector.InjectorConfig(sales_defects=0), target, tmp_path / "m.json"
    )
    planted = {(d["table"], d["row_id"], d["column"]): d["type"] for d in manifest["defects"]}
    detected = _row_level(_validate(source, target)) - baseline
    assert detected == set(planted)
    assert len(planted) == 25


def test_the_table_level_checks_notice_the_damage(engines, tmp_path):
    source, target = engines
    migrate.migrate(source, target)
    assert not [f for f in _validate(source, target).findings if f.row_id is None]
    manifest = injector.inject(
        injector.InjectorConfig(sales_defects=0), target, tmp_path / "m.json"
    )
    table_level = [f for f in _validate(source, target).findings if f.row_id is None]

    counts = [f for f in table_level if f.rule_id == "same-row-counts"]
    assert [f.table for f in counts] == ["third_party"]  # only the duplicates add rows
    extra = manifest["planted"]["duplicate_customer"]
    prints = {f.table: f for f in table_level if f.rule_id == "same-table-fingerprints"}
    assert f"{extra} extra" in prints["third_party"].message  # the extra rows are the duplicates

    touched = {d["table"] for d in manifest["defects"]}
    assert {f.table for f in table_level if f.rule_id == "same-table-fingerprints"} == touched
    # the money did not change, so the money totals still match
    assert not [f for f in table_level if f.rule_id.startswith("same-") and "totals" in f.rule_id]


def test_the_command_writes_the_json_and_both_reports(engines, tmp_path):
    from erp_migration_validator.cli import main

    source, target = engines
    migrate.migrate(source, target)
    injector.inject(injector.InjectorConfig(sales_defects=0), target, tmp_path / "m.json")
    assert main(["validate", "--output", str(tmp_path / "out" / "findings.json")]) == 0
    folder = tmp_path / "out"
    assert sorted(p.name for p in folder.iterdir()) == ["findings.json", "report.html", "report.md"]
    assert "customer-is-unique" in (folder / "report.md").read_text()
    assert "<table>" in (folder / "report.html").read_text()


def _cycle(engines, tmp_path, rules_path="rules/default.yaml"):
    """migrate -> baseline photo -> inject -> validate -> compare, the way the CLI does it."""
    from erp_migration_validator import cli, compare

    source, target = engines
    migrate.migrate(source, target)
    manifest_path = tmp_path / "manifest.json"
    assert cli.main(["inject", "--manifest", str(manifest_path), "--rules", rules_path]) == 0
    findings = tmp_path / "findings.json"
    assert cli.main(["validate", "--rules", rules_path, "--output", str(findings)]) == 0
    return compare.load(manifest_path, findings), manifest_path, findings


def test_detected_equals_planted_end_to_end(engines, tmp_path):
    result, manifest_path, _ = _cycle(engines, tmp_path)
    assert result.ok, result.to_dict()
    assert len(result.planted) == 37 and len(result.matched) == 37  # 25 migration + 12 sales
    assert len(result.baseline) == 5  # the demo's invalid IBANs, photographed before planting
    assert all(r["detected"] == r["planted"] for r in result.by_type())
    assert sorted(r["planted"] for r in result.by_type()) == [3, 3, 3, 3, 5, 5, 5, 5, 5]
    import json

    assert len(json.loads(manifest_path.read_text())["baseline_findings"]) == 5


def test_a_missing_rule_makes_the_comparison_fail_with_the_missed_defects(engines, tmp_path):
    from erp_migration_validator import cli

    lines = Path("rules/default.yaml").read_text().split("\n  - id: ")
    kept = [b for b in lines if not b.startswith("customer-is-unique")]
    weak = tmp_path / "weak.yaml"
    weak.write_text("\n  - id: ".join(kept))
    result, manifest_path, findings = _cycle(engines, tmp_path, str(weak))
    assert not result.ok
    assert len(result.missed) == 5 and not result.unexpected
    assert {result.planted[k]["type"] for k in result.missed} == {"duplicate_customer"}
    code = cli.main(
        [
            "compare",
            "--manifest",
            str(manifest_path),
            "--findings",
            str(findings),
            "--output-dir",
            str(tmp_path / "cmp"),
        ]
    )
    assert code == 1
    assert "## Missed" in (tmp_path / "cmp" / "comparison.md").read_text()


def test_damage_nobody_planted_shows_up_as_unexpected(engines, tmp_path):
    from sqlalchemy import text

    from erp_migration_validator import cli, compare

    _, target = engines
    result, manifest_path, findings = _cycle(engines, tmp_path)
    with target.begin() as conn:  # break one more row by hand, outside the manifest
        conn.execute(text(f"UPDATE {target_schema.SCHEMA}.invoice SET ref = NULL WHERE id = 10001"))
    assert cli.main(["validate", "--output", str(findings)]) == 0
    result = compare.load(manifest_path, findings)
    assert result.unexpected == {("invoice", 10001, "ref")}
    assert not result.missed


def test_the_one_command_demo_ends_with_detected_equals_planted(engines, capsys):
    from erp_migration_validator import cli

    assert cli.main(["demo", "--seed", "5"]) == 0
    out = capsys.readouterr().out
    assert "detected = planted: all 37 defects found" in out
    assert cli.main(["generate"]) == 0  # put the default data back for the other tests
