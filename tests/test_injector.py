"""Unit tests for the defect planner. No database needed."""

import random

import pytest

from erp_migration_validator import injector
from erp_migration_validator.generator import is_valid_iban, make_iban


def _candidates(n=40):
    rng = random.Random(1)
    ids = [10_000 + i for i in range(n)]
    cand = {
        ("third_party", "business_id"): [(i, "B") for i in ids],
        ("third_party", "name"): [(i, "N") for i in ids],
        ("product", "weight_unit"): [(i, 0) for i in ids],
        ("invoice_line", "unit_id"): [(i, 1) for i in ids],
        ("invoice_line", "product_id"): [(i, 10_000) for i in ids],
        ("bank_account", "iban"): [(i, make_iban("ES", rng)) for i in ids],
        ("bank_account", "third_party_id"): [(i, 10_000) for i in ids],
        ("invoice", "third_party_id"): [(i, 10_000) for i in ids],
        ("invoice", "ref"): [(i, f"INV{i}") for i in ids],
        ("invoice", "invoice_date"): [(i, "2026-01-01") for i in ids],
    }
    return cand


UNITS = [1, 2, 3, 4]


def test_plans_the_requested_number_of_each_type():
    cfg = injector.InjectorConfig(
        duplicates=3, orphans=4, swapped_units=2, invalid_ibans=6, nulls=5
    )
    defects = injector.plan(_candidates(), UNITS, cfg)
    for kind in injector.DEFECT_TYPES[:5]:  # the five types planted in the migration
        assert sum(d.type == kind for d in defects) == cfg.counts()[kind]


def test_same_seed_same_plan_other_seed_other_plan():
    a = injector.plan(_candidates(), UNITS, injector.InjectorConfig(seed=1))
    b = injector.plan(_candidates(), UNITS, injector.InjectorConfig(seed=1))
    c = injector.plan(_candidates(), UNITS, injector.InjectorConfig(seed=2))
    assert a == b
    assert a != c


def test_a_row_never_gets_two_defects():
    defects = injector.plan(_candidates(), UNITS, injector.InjectorConfig())
    touched = [(d.table, d.row_id) for d in defects if d.type != "duplicate_customer"]
    assert len(touched) == len(set(touched))
    originals = {d.related_id for d in defects if d.type == "duplicate_customer"}
    nulled = {d.row_id for d in defects if d.type == "null_required" and d.table == "third_party"}
    assert not originals & nulled


def test_defect_ids_are_unique_and_in_order():
    defects = injector.plan(_candidates(), UNITS, injector.InjectorConfig())
    assert [d.id for d in defects] == [f"D{i:03d}" for i in range(1, len(defects) + 1)]


def test_orphan_values_point_to_ids_no_row_has():
    defects = injector.plan(_candidates(), UNITS, injector.InjectorConfig())
    orphans = [d.after for d in defects if d.type == "orphan_key"]
    assert all(v >= injector.ORPHAN_ID_BASE for v in orphans)
    assert len(set(orphans)) == len(orphans)


def test_swapped_unit_really_changes_the_unit():
    defects = injector.plan(_candidates(), UNITS, injector.InjectorConfig(swapped_units=10))
    for d in defects:
        if d.type == "swapped_unit":
            assert d.before != d.after


def test_broken_iban_is_invalid_and_keeps_its_shape():
    rng = random.Random(7)
    for _ in range(50):
        good = make_iban("ES", rng)
        bad = injector.break_iban(good)
        assert is_valid_iban(good) and not is_valid_iban(bad)
        assert len(bad) == len(good) and bad[:2] == good[:2] and bad[4:] == good[4:]


def test_null_defects_set_the_value_to_none():
    defects = injector.plan(_candidates(), UNITS, injector.InjectorConfig(nulls=6))
    nulls = [d for d in defects if d.type == "null_required"]
    assert {(d.table, d.column) for d in nulls} == set(injector.NULL_TARGETS)
    assert all(d.after is None and d.before is not None for d in nulls)


def test_asking_for_more_than_exists_fails_with_a_clear_message():
    with pytest.raises(injector.InjectionError, match="Generate more data"):
        injector.plan(_candidates(n=3), UNITS, injector.InjectorConfig(nulls=30))


def test_zero_defects_is_allowed():
    cfg = injector.InjectorConfig(0, 0, 0, 0, 0, 0)
    assert injector.plan(_candidates(), UNITS, cfg) == []


ORDERS = [(i, f"{100 + i}.50", f"INV2501-{i:04d}") for i in range(1, 41)]
CUSTOMERS = [(i, f"{i:014d}") for i in range(1, 21)]


def test_sales_plan_has_the_requested_number_of_each_type_on_different_rows():
    cfg = injector.InjectorConfig(sales_defects=3)
    defects = injector.plan_sales(ORDERS, CUSTOMERS, cfg, first_number=26)
    for kind in injector.DEFECT_TYPES[5:]:
        assert sum(d.type == kind for d in defects) == 3
    assert defects[0].id == "D026" and defects[-1].id == "D037"
    changed = [(d.table, d.row_id) for d in defects if d.type != "customer_duplicated_in_sales"]
    originals = [d.related_id for d in defects if d.related_id]
    assert len(set(changed)) == len(changed)  # one defect per row
    assert not {r for t, r in changed if t == "stg_sales_customer"} & set(originals)


def test_sales_plan_is_deterministic_and_independent_of_the_migration_plan():
    cfg = injector.InjectorConfig(seed=9)
    assert injector.plan_sales(ORDERS, CUSTOMERS, cfg, 26) == injector.plan_sales(
        ORDERS, CUSTOMERS, cfg, 26
    )
    a = injector.plan(_candidates(), UNITS, injector.InjectorConfig(seed=9))
    b = injector.plan(_candidates(), UNITS, injector.InjectorConfig(seed=9, sales_defects=0))
    assert a == b  # the sales defects do not change what is planted in the migration


def test_sales_plan_changes_values_to_something_the_validator_can_see():
    defects = injector.plan_sales(ORDERS, CUSTOMERS, injector.InjectorConfig(), 26)
    for d in defects:
        if d.type == "order_total_mismatch":
            assert float(d.after) > float(d.before)
        if d.type == "order_without_invoice":
            assert d.after.startswith("INV9999-") and d.after != d.before
        if d.type == "customer_unknown_to_erp":
            assert d.after.startswith("9999999999") and d.after != d.before


def test_not_enough_sales_rows_is_a_clear_error():
    with pytest.raises(injector.InjectionError, match="need 3 sales"):
        injector.plan_sales(ORDERS[:2], CUSTOMERS, injector.InjectorConfig(), 26)
