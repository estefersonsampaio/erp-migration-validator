"""The rules file is checked before anything runs. No database needed."""

import pytest

from erp_migration_validator import rules

GOOD = """
rules:
  - id: customer-has-name
    check: not_null
    description: Every customer has a name.
    table: third_party
    columns: [name]
"""


def parse(text):
    return rules.parse_rules(text, "test.yaml")


def test_a_good_file_is_loaded():
    (rule,) = parse(GOOD)
    assert (rule.id, rule.check, rule.severity) == ("customer-has-name", "not_null", "error")
    assert rule.params == {"table": "third_party", "columns": ["name"]}


def test_the_default_rules_file_is_valid():
    assert len(rules.load_rules("rules/default.yaml")) >= 2


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (("check: not_null", "check: not_nul"), "Did you mean 'not_null'"),
        (("table: third_party", "table: third_prty"), "Did you mean 'third_party'"),
        (("columns: [name]", "columns: [nam]"), "Did you mean 'name'"),
        (("columns: [name]", "colums: [name]"), "Did you mean 'columns'"),
        (("columns: [name]", "columns: name"), "list of column names"),
        (("    columns: [name]\n", ""), "needs the key 'columns'"),
        (("check: not_null", "check: not_null\n    severity: loud"), "severity must be"),
        (("    description: Every customer has a name.\n", ""), "'description' is required"),
    ],
)
def test_mistakes_are_explained(change, expected):
    old, new = change
    assert old in GOOD
    with pytest.raises(rules.RuleError, match=expected):
        parse(GOOD.replace(old, new))


def test_the_error_names_the_file_and_the_rule():
    with pytest.raises(rules.RuleError, match=r"test\.yaml, rule 1 \(id 'customer-has-name'\)"):
        parse(GOOD.replace("not_null", "nope"))


def test_a_repeated_id_is_refused():
    twice = GOOD + GOOD.split("rules:")[1]
    with pytest.raises(rules.RuleError, match="used twice"):
        parse(twice)


@pytest.mark.parametrize("text", ["", "rules: []", "hello", "rules: [1]", "rules: [: bad"])
def test_a_file_that_is_not_a_list_of_rules_is_refused(text):
    with pytest.raises(rules.RuleError):
        parse(text)


def test_a_missing_file_is_reported():
    with pytest.raises(rules.RuleError, match="file not found"):
        rules.load_rules("does/not/exist.yaml")


def test_every_check_of_the_default_rules_is_known_and_the_names_are_valid():
    from erp_migration_validator import checks

    used = {r.check for r in rules.load_rules("rules/default.yaml")}
    assert used == set(checks.CHECKS)  # every shipped check is used by the default file


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "check: row_count\n    tables: [invoice, invoic]",
            "Did you mean 'invoice'",
        ),
        ("check: row_count\n    tables: invoice", "list of table names"),
        (
            "check: references\n    table: invoice\n    column: third_party_id\n    parent: thirdparty",
            "unknown table 'thirdparty'",
        ),
        (
            "check: references\n    table: invoice\n    column: nope\n    parent: third_party",
            "has no column 'nope'",
        ),
        (
            "check: references\n    table: invoice\n    column: [third_party_id]\n    parent: third_party",
            "single name",
        ),
        ("check: iban_valid\n    table: bank_account", "needs the key 'column'"),
    ],
)
def test_the_new_checks_validate_their_keys(text, expected):
    doc = f"rules:\n  - id: x\n    description: d\n    {text}\n"
    with pytest.raises(rules.RuleError, match=expected):
        parse(doc)
