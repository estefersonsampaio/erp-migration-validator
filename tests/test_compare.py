"""The comparison logic on plain data. No database needed."""

import json

from erp_migration_validator import compare


def defect(i, kind, table, row, column):
    return {"id": f"D{i:03d}", "type": kind, "table": table, "row_id": row, "column": column}


def finding(rule, table, row, column):
    return {"rule_id": rule, "table": table, "row_id": row, "column": column}


MANIFEST = {
    "defects": [
        defect(1, "duplicate_customer", "third_party", 900001, None),
        defect(2, "invalid_iban", "bank_account", 10010, "iban"),
        defect(3, "null_required", "invoice", 10200, "ref"),
    ],
    "baseline_findings": [["bank_account", 5, "iban"]],
}
GOOD = {
    "findings": [
        finding("customer-is-unique", "third_party", 900001, None),
        finding("iban-is-valid", "bank_account", 10010, "iban"),
        finding("iban-is-valid", "bank_account", 5, "iban"),  # baseline: already there
        finding("invoice-has-ref", "invoice", 10200, "ref"),
        finding("same-row-counts", "third_party", None, None),  # table-level: explains only
    ]
}


def test_exact_match_passes_and_the_baseline_is_ignored():
    result = compare.compare(MANIFEST, GOOD)
    assert result.ok
    assert len(result.matched) == 3
    assert result.baseline == {("bank_account", 5, "iban")}
    assert result.to_dict()["baseline_ignored"] == 1


def test_a_defect_the_validator_did_not_see_is_reported_as_missed():
    findings = {"findings": [f for f in GOOD["findings"] if f["rule_id"] != "iban-is-valid"]}
    result = compare.compare(MANIFEST, findings)
    assert not result.ok
    assert result.missed == {("bank_account", 10010, "iban")}
    assert not result.unexpected
    assert result.to_dict()["missed"][0]["defect"] == "D002"


def test_a_finding_nobody_planted_is_reported_as_unexpected():
    findings = {
        "findings": GOOD["findings"]
        + [finding("line-has-product", "invoice_line", 7, "product_id")]
    }
    result = compare.compare(MANIFEST, findings)
    assert not result.ok
    assert result.unexpected == {("invoice_line", 7, "product_id")}
    assert not result.missed


def test_without_a_baseline_the_old_problem_counts_as_unexpected():
    manifest = {**MANIFEST, "baseline_findings": []}
    assert compare.compare(manifest, GOOD).unexpected == {("bank_account", 5, "iban")}


def test_the_count_by_type_says_which_rules_saw_each_kind():
    rows = {r["type"]: r for r in compare.compare(MANIFEST, GOOD).by_type()}
    assert rows["invalid_iban"] == {
        "type": "invalid_iban",
        "planted": 1,
        "detected": 1,
        "rules": ["iban-is-valid"],
    }


def test_markdown_states_the_verdict(tmp_path):
    good = compare.render_markdown(compare.compare(MANIFEST, GOOD))
    assert "**detected = planted**" in good and "Missed" not in good
    bad_findings = {"findings": GOOD["findings"][:1]}
    bad = compare.render_markdown(compare.compare(MANIFEST, bad_findings))
    assert "**detected != planted**" in bad
    assert "## Missed" in bad and "D002 invalid_iban: bank_account #10010.iban" in bad
    paths = compare.write(compare.compare(MANIFEST, GOOD), tmp_path)
    assert json.loads(paths[0].read_text())["ok"] is True


def test_load_reads_the_two_files(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps(MANIFEST))
    (tmp_path / "f.json").write_text(json.dumps(GOOD))
    assert compare.load(tmp_path / "m.json", tmp_path / "f.json").ok
