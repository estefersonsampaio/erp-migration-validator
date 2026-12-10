"""Checks between two systems, on a tiny pretend ERP and a tiny pretend sales staging area."""

import pytest
import yaml
from sqlalchemy import create_engine, text

from erp_migration_validator import builtin_checks, checks, rules  # noqa: F401
from erp_migration_validator.checks import Context, Rule


@pytest.fixture
def both(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'both.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE llx_facture (rowid INT, ref TEXT, total_ttc REAL)"))
        conn.execute(text("CREATE TABLE llx_societe (rowid INT, siret TEXT)"))
        conn.execute(text("CREATE TABLE stg_sales_order (id INT, invoice_ref TEXT, total NUMERIC)"))
        conn.execute(text("CREATE TABLE stg_sales_customer (id INT, tax_id TEXT)"))
        conn.execute(
            text("INSERT INTO llx_facture VALUES (1,'A',10.10),(2,'B',20.00),(3,'C',0.30)")
        )
        conn.execute(text("INSERT INTO llx_societe VALUES (1,'111'),(2,'222')"))
    return engine


def run(name, ctx_engine, **params):
    rule = Rule("r", name, "d", "error", params)
    return list(checks.CHECKS[name].run(rule, Context(ctx_engine, ctx_engine)))


def put(engine, sql):
    with engine.begin() as conn:
        conn.execute(text(sql))


REF = {
    "staging_table": "stg_sales_order",
    "column": "invoice_ref",
    "source_table": "llx_facture",
    "source_column": "ref",
}
EQUAL = {
    "staging_table": "stg_sales_order",
    "key": "invoice_ref",
    "column": "total",
    "source_table": "llx_facture",
    "source_key": "ref",
    "source_column": "total_ttc",
}


def test_cross_reference_reports_orders_without_an_invoice(both):
    put(both, "INSERT INTO stg_sales_order VALUES (1,'A',10.10),(2,'ZZZ',5),(3,'B',20)")
    found = run("cross_reference", both, **REF)
    assert [(f.table, f.row_id, f.column) for f in found] == [("stg_sales_order", 2, "invoice_ref")]


def test_cross_equal_compares_money_to_the_cent_not_as_floating_point(both):
    # 0.30 and 10.10 are not exact in floating point; they must still count as equal
    put(both, "INSERT INTO stg_sales_order VALUES (1,'A',10.10),(2,'B',20.01),(3,'C',0.30)")
    found = run("cross_equal", both, **EQUAL)
    assert [(f.row_id, f.column) for f in found] == [(2, "total")]
    assert "20.01" in found[0].message and "20" in found[0].message


def test_cross_equal_ignores_orders_that_have_no_invoice(both):
    put(both, "INSERT INTO stg_sales_order VALUES (1,'NOPE',99)")
    assert (
        run("cross_equal", both, **EQUAL) == []
    )  # that is cross_reference's finding, not this one's


def test_cross_unique_reports_only_the_later_rows(both):
    put(both, "INSERT INTO stg_sales_customer VALUES (1,'111'),(2,'222'),(3,'111'),(4,'111')")
    found = run("cross_unique", both, staging_table="stg_sales_customer", column="tax_id")
    assert [(f.row_id, f.column) for f in found] == [(3, None), (4, None)]
    assert "stg_sales_customer 1" in found[0].message


def test_clean_data_gives_no_findings(both):
    put(both, "INSERT INTO stg_sales_order VALUES (1,'A',10.10),(2,'B',20)")
    put(both, "INSERT INTO stg_sales_customer VALUES (1,'111'),(2,'222')")
    assert run("cross_reference", both, **REF) == []
    assert run("cross_equal", both, **EQUAL) == []
    assert run("cross_unique", both, staging_table="stg_sales_customer", column="tax_id") == []


def test_the_default_rules_include_the_four_sales_rules():
    ids = [r.id for r in rules.load_rules("rules/default.yaml")]
    assert len(ids) == 22 and {i for i in ids if i.startswith("sales-")} == {
        "sales-order-has-invoice",
        "sales-order-total-matches-invoice",
        "sales-customer-known-to-erp",
        "sales-customer-unique",
    }


def parse(**overrides):
    rule = {"id": "x", "check": "cross_reference", "description": "d", **REF, **overrides}
    return rules.parse_rules(yaml.safe_dump({"rules": [rule]}))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"staging_table": "stg_sales_ordr"}, "Did you mean 'stg_sales_order'"),
        ({"column": "invoice_rf"}, "Did you mean 'invoice_ref'"),
        ({"source_table": "llx_factur"}, "Did you mean 'llx_facture'"),
        ({"source_column": "reff"}, "Did you mean 'ref'"),
    ],
)
def test_mistyped_names_in_cross_rules_are_caught_before_running(overrides, message):
    with pytest.raises(rules.RuleError, match=message):
        parse(**overrides)
