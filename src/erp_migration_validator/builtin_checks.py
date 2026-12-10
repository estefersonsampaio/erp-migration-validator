"""The checks that ship with the validator. Importing this module registers them.

Row-level checks (one finding per bad row) use the same key as the manifest: (table, row id,
column). Table-level checks (row count, sums, checksum) report a finding with no row id: they say
"this table is not the same on both sides", which is expected whenever a defect was planted.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from decimal import Decimal

from sqlalchemy import text

from erp_migration_validator import mapping, target_schema
from erp_migration_validator.checks import Context, Finding, Rule, check
from erp_migration_validator.generator import is_valid_iban

S = target_schema.SCHEMA


def _norm(value):
    """Same value, same shape, whichever database it came from."""
    return Decimal(str(value)).normalize() if isinstance(value, (float, Decimal)) else value


def _need_source(ctx: Context):
    if ctx.source is None:
        raise RuntimeError("this check compares with the source database, but none is connected")
    return ctx.source


def _target_rows(ctx: Context, table: str, columns: list[str]) -> dict[int, tuple]:
    with ctx.target.connect() as conn:
        rows = conn.execute(text(f"SELECT id, {', '.join(columns)} FROM {S}.{table} ORDER BY id"))
        return {r[0]: tuple(_norm(v) for v in r[1:]) for r in rows}


def _source_rows(ctx: Context, table: str, columns: list[str]) -> dict[int, tuple]:
    spec = mapping.BY_TARGET[table]
    names = {c.target: c.source for c in spec.columns}
    with _need_source(ctx).connect() as conn:
        sql = f"SELECT rowid, {', '.join(names[c] for c in columns)} FROM {spec.source} ORDER BY rowid"
        return {r[0]: tuple(_norm(v) for v in r[1:]) for r in conn.execute(text(sql))}


def _finding(rule: Rule, table: str, row_id, column, message: str) -> Finding:
    return Finding(rule.id, rule.severity, table, row_id, column, message)


@check("not_null", "A required column must not be empty.", required=("table", "columns"))
def not_null(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table = rule.params["table"]
    with ctx.target.connect() as conn:
        for column in rule.params["columns"]:
            sql = f"SELECT id FROM {S}.{table} WHERE {column} IS NULL ORDER BY id"
            for (row_id,) in conn.execute(text(sql)):
                yield _finding(rule, table, row_id, column, f"{table}.{column} is empty")


@check(
    "duplicates",
    "No two rows may share the same business key (the later rows are reported).",
    required=("table", "columns"),
)
def duplicates(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table, columns = rule.params["table"], rule.params["columns"]
    complete = " AND ".join(f"{c} IS NOT NULL" for c in columns)
    sql = (
        "SELECT id, first_id FROM ("
        f" SELECT id, FIRST_VALUE(id) OVER w AS first_id, ROW_NUMBER() OVER w AS n"
        f" FROM {S}.{table} WHERE {complete}"
        f" WINDOW w AS (PARTITION BY {', '.join(columns)} ORDER BY id)"
        ") d WHERE n > 1 ORDER BY id"
    )
    with ctx.target.connect() as conn:
        for row_id, first_id in conn.execute(text(sql)):
            yield _finding(
                rule, table, row_id, None, f"same {', '.join(columns)} as {table} {first_id}"
            )


@check(
    "references",
    "A key must point to a row that exists in the parent table.",
    required=("table", "column", "parent"),
)
def references(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table, column, parent = (rule.params[k] for k in ("table", "column", "parent"))
    sql = (
        f"SELECT t.id, t.{column} FROM {S}.{table} t "
        f"LEFT JOIN {S}.{parent} p ON p.id = t.{column} "
        f"WHERE t.{column} IS NOT NULL AND p.id IS NULL ORDER BY t.id"
    )
    with ctx.target.connect() as conn:
        for row_id, value in conn.execute(text(sql)):
            yield _finding(
                rule,
                table,
                row_id,
                column,
                f"{table}.{column} = {value} but no {parent} has that id",
            )


@check(
    "iban_valid",
    "An IBAN must pass the check-digit test (mod 97).",
    required=("table", "column"),
)
def iban_valid(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table, column = rule.params["table"], rule.params["column"]
    sql = f"SELECT id, {column} FROM {S}.{table} WHERE {column} IS NOT NULL ORDER BY id"
    with ctx.target.connect() as conn:
        for row_id, value in conn.execute(text(sql)):
            if value.strip() and not is_valid_iban(value):
                yield _finding(
                    rule, table, row_id, column, f"IBAN {value!r} fails the check digits"
                )


@check(
    "compare_values",
    "Values must arrive unchanged: each one is compared with the source, row by row.",
    required=("table", "columns"),
)
def compare_values(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table, columns = rule.params["table"], rule.params["columns"]
    source, target = _source_rows(ctx, table, columns), _target_rows(ctx, table, columns)
    for row_id in sorted(source.keys() & target.keys()):
        for column, a, b in zip(columns, source[row_id], target[row_id], strict=True):
            if a != b:
                yield _finding(
                    rule, table, row_id, column, f"{table}.{column}: source {a!r}, target {b!r}"
                )


@check(
    "row_count",
    "The target must have as many rows as the source.",
    required=("tables",),
)
def row_count(rule: Rule, ctx: Context) -> Iterator[Finding]:
    for table in rule.params["tables"]:
        spec = mapping.BY_TARGET[table]
        with _need_source(ctx).connect() as conn:
            n_source = conn.execute(text(f"SELECT COUNT(*) FROM {spec.source}")).scalar_one()
        with ctx.target.connect() as conn:
            n_target = conn.execute(text(f"SELECT COUNT(*) FROM {S}.{table}")).scalar_one()
        if n_source != n_target:
            yield _finding(
                rule, table, None, None, f"source has {n_source} rows, target has {n_target}"
            )


@check(
    "sum_equal",
    "The total of a numeric column must be the same on both sides.",
    required=("table", "columns"),
    optional=("tolerance",),
)
def sum_equal(rule: Rule, ctx: Context) -> Iterator[Finding]:
    table, columns = rule.params["table"], rule.params["columns"]
    tolerance = Decimal(str(rule.params.get("tolerance", 0)))
    spec = mapping.BY_TARGET[table]
    names = {c.target: c.source for c in spec.columns}
    for column in columns:
        with _need_source(ctx).connect() as conn:
            total_source = conn.execute(
                text(f"SELECT SUM({names[column]}) FROM {spec.source}")
            ).scalar_one()
        with ctx.target.connect() as conn:
            total_target = conn.execute(text(f"SELECT SUM({column}) FROM {S}.{table}")).scalar_one()
        a, b = Decimal(str(total_source or 0)), Decimal(str(total_target or 0))
        if abs(a - b) > tolerance:
            yield _finding(
                rule,
                table,
                None,
                column,
                f"sum of {column}: source {a.normalize()}, target {b.normalize()}",
            )


@check(
    "checksum",
    "A fingerprint of every migrated column must match between source and target.",
    required=("tables",),
)
def checksum(rule: Rule, ctx: Context) -> Iterator[Finding]:
    for table in rule.params["tables"]:
        columns = [c.target for c in mapping.BY_TARGET[table].columns[1:]]  # without the id
        source, target = _source_rows(ctx, table, columns), _target_rows(ctx, table, columns)

        def fingerprint(rows: dict[int, tuple]) -> str:
            digest = hashlib.sha256()
            for row_id in sorted(rows):
                digest.update(repr((row_id, rows[row_id])).encode())
            return digest.hexdigest()[:12]

        a, b = fingerprint(source), fingerprint(target)
        if a != b:
            changed = sum(1 for i in source.keys() & target.keys() if source[i] != target[i])
            extra, missing = len(target.keys() - source.keys()), len(source.keys() - target.keys())
            yield _finding(
                rule,
                table,
                None,
                None,
                f"checksum {a} (source) != {b} (target): {changed} rows changed, "
                f"{extra} extra, {missing} missing",
            )


# ---------------------------------------------------------------------------------------------
# Checks between two systems: the sales staging tables (copied from the API) against the ERP.
# Both live in the MySQL server of Dolibarr, so each check is one query. The ERP side is the
# SOURCE database (not the migrated copy): this compares two systems, not a migration.
# ---------------------------------------------------------------------------------------------


@check(
    "cross_reference",
    "Every value in a sales column must exist in a column of the ERP (for example an order's "
    "invoice reference must be an invoice).",
    required=("staging_table", "column", "source_table", "source_column"),
)
def cross_reference(rule: Rule, ctx: Context) -> Iterator[Finding]:
    p = rule.params
    sql = (
        f"SELECT s.id, s.{p['column']} FROM {p['staging_table']} s "
        f"WHERE NOT EXISTS (SELECT 1 FROM {p['source_table']} t "
        f"WHERE t.{p['source_column']} = s.{p['column']}) ORDER BY s.id"
    )
    with _need_source(ctx).connect() as conn:
        for row_id, value in conn.execute(text(sql)):
            yield _finding(
                rule,
                p["staging_table"],
                row_id,
                p["column"],
                f"{value!r} does not exist in the ERP ({p['source_table']}.{p['source_column']})",
            )


def _same(a, b) -> bool:
    if isinstance(a, (Decimal, float)) or isinstance(b, (Decimal, float)):
        cent = Decimal("0.01")  # money: equal to the cent
        return Decimal(str(a)).quantize(cent) == Decimal(str(b)).quantize(cent)
    return a == b


@check(
    "cross_equal",
    "Rows that describe the same thing in both systems must carry the same value (money is "
    "compared to the cent).",
    required=("staging_table", "key", "column", "source_table", "source_key", "source_column"),
)
def cross_equal(rule: Rule, ctx: Context) -> Iterator[Finding]:
    p = rule.params
    sql = (
        f"SELECT s.id, s.{p['column']}, t.{p['source_column']} FROM {p['staging_table']} s "
        f"JOIN {p['source_table']} t ON t.{p['source_key']} = s.{p['key']} ORDER BY s.id"
    )
    with _need_source(ctx).connect() as conn:
        for row_id, mine, theirs in conn.execute(text(sql)):
            if not _same(mine, theirs):
                yield _finding(
                    rule,
                    p["staging_table"],
                    row_id,
                    p["column"],
                    f"{p['column']} is {mine} in sales but {theirs} in the ERP "
                    f"({p['source_table']}.{p['source_column']})",
                )


@check(
    "cross_unique",
    "A sales column must not repeat (the later rows are reported): the same company twice.",
    required=("staging_table", "column"),
)
def cross_unique(rule: Rule, ctx: Context) -> Iterator[Finding]:
    p = rule.params
    table, column = p["staging_table"], p["column"]
    sql = (
        "SELECT id, first_id FROM ("
        f" SELECT id, FIRST_VALUE(id) OVER w AS first_id, ROW_NUMBER() OVER w AS n"
        f" FROM {table} WINDOW w AS (PARTITION BY {column} ORDER BY id)"
        ") d WHERE n > 1 ORDER BY id"
    )
    with _need_source(ctx).connect() as conn:
        for row_id, first_id in conn.execute(text(sql)):
            yield _finding(rule, table, row_id, None, f"same {column} as {table} {first_id}")
