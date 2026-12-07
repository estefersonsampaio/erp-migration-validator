from datetime import date, datetime
from decimal import Decimal

import pytest

from erp_migration_validator.migrate import MigrationError, convert


def test_none_stays_none():
    for sql_type in ("INTEGER", "VARCHAR(10)", "DATE", "TIMESTAMP", "NUMERIC(14,2)"):
        assert convert(None, sql_type) is None


def test_integers_and_text():
    assert convert(5, "SMALLINT") == 5
    assert convert(7.0, "INTEGER") == 7
    assert convert("abc", "VARCHAR(10)") == "abc"


def test_dates():
    assert convert(datetime(2026, 1, 2, 3, 4), "DATE") == date(2026, 1, 2)
    assert convert(date(2026, 1, 2), "DATE") == date(2026, 1, 2)
    assert convert(datetime(2026, 1, 2, 3, 4), "TIMESTAMP") == datetime(2026, 1, 2, 3, 4)
    with pytest.raises(MigrationError):
        convert("0000-00-00", "DATE", "t.c")
    with pytest.raises(MigrationError):
        convert("0000-00-00 00:00:00", "TIMESTAMP", "t.c")


def test_numeric_is_exact_and_tolerates_float_noise():
    assert convert(83.33, "NUMERIC(14,2)") == Decimal("83.33")
    assert convert(2.9999999999, "NUMERIC(14,2)") == Decimal("3.00")  # float noise, not real digits
    assert convert(1.08333, "NUMERIC(24,8)") == Decimal("1.08333000")


def test_numeric_never_loses_real_digits_silently():
    with pytest.raises(MigrationError, match="losing digits"):
        convert(10.005, "NUMERIC(14,2)", "invoice.total_net (id 1)")
