"""The runner, with a fake check. No database needed."""

import json

import pytest

from erp_migration_validator import checks, validator
from erp_migration_validator.checks import Context, Finding, Rule


@pytest.fixture()
def fake_checks(monkeypatch):
    registry = dict(checks.CHECKS)
    monkeypatch.setattr(checks, "CHECKS", registry)

    @checks.check("fake_two", "Finds two rows.", required=("table",))
    def fake_two(rule, ctx):
        for row_id in (1, 2):
            yield Finding(rule.id, rule.severity, rule.params["table"], row_id, "x", "bad")

    @checks.check("fake_boom", "Always fails.", required=())
    def fake_boom(rule, ctx):
        raise RuntimeError("database went away")
        yield  # pragma: no cover

    return registry


def test_findings_are_collected_per_rule(fake_checks):
    rules = [Rule("a", "fake_two", "d", params={"table": "invoice"})]
    report = validator.run(rules, Context(None, None))
    assert [f.key() for f in report.findings] == [("invoice", 1, "x"), ("invoice", 2, "x")]
    assert report.results[0].error is None


def test_a_broken_rule_is_recorded_and_the_others_still_run(fake_checks):
    rules = [Rule("boom", "fake_boom", "d"), Rule("ok", "fake_two", "d", params={"table": "t"})]
    report = validator.run(rules, Context(None, None))
    assert report.failed_rules[0].error == "RuntimeError: database went away"
    assert len(report.results[1].findings) == 2


def test_the_report_is_written_as_json(fake_checks, tmp_path):
    rules = [Rule("a", "fake_two", "desc", "warning", {"table": "invoice"})]
    path = validator.run(rules, Context(None, None)).write(tmp_path / "out" / "findings.json")
    data = json.loads(path.read_text())
    assert data["rules"][0]["findings"] == 2
    assert data["findings"][0] == {
        "rule_id": "a",
        "severity": "warning",
        "table": "invoice",
        "row_id": 1,
        "column": "x",
        "message": "bad",
    }


def test_registering_a_check_twice_is_a_mistake(fake_checks):
    with pytest.raises(ValueError, match="twice"):
        checks.check("fake_two", "again", required=())(lambda r, c: iter(()))
