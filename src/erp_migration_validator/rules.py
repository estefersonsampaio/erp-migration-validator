"""Reading the rules file (YAML) and checking it before anything runs.

A rules file looks like this::

    rules:
      - id: customer-has-name
        check: not_null
        description: Every customer must have a name.
        table: third_party
        columns: [name]

``id``, ``check`` and ``description`` are required, ``severity`` is ``error`` (default) or
``warning``. Every other key is a parameter of the check. A mistake (unknown check, unknown
table or column, missing or misspelled parameter, repeated id) stops the run with a message that
names the file, the rule and what to fix.
"""

from __future__ import annotations

import difflib
from pathlib import Path

import yaml

from erp_migration_validator import (  # noqa: F401 (registers the checks)
    builtin_checks,
    checks,
    extractor,
    mapping,
)

DEFAULT_RULES = Path("rules/default.yaml")
SEVERITIES = ("error", "warning")
COMMON_KEYS = ("id", "check", "description", "severity")


class RuleError(Exception):
    """The rules file is wrong. The message says where and how to fix it."""


def _suggest(word: str, options) -> str:
    close = difflib.get_close_matches(str(word), [str(o) for o in options], n=1)
    return f" Did you mean {close[0]!r}?" if close else ""


def _validate(raw: dict, where: str) -> checks.Rule:
    for key in ("id", "check", "description"):
        if not raw.get(key) or not isinstance(raw[key], str):
            raise RuleError(f"{where}: the key {key!r} is required and must be text.")
    rule_id = raw["id"]
    where = f"{where} (id {rule_id!r})"

    spec = checks.CHECKS.get(raw["check"])
    if spec is None:
        raise RuleError(
            f"{where}: unknown check {raw['check']!r}.{_suggest(raw['check'], checks.CHECKS)} "
            f"Available: {', '.join(sorted(checks.CHECKS))}."
        )
    severity = raw.get("severity", "error")
    if severity not in SEVERITIES:
        raise RuleError(f"{where}: severity must be one of {', '.join(SEVERITIES)}.")

    params = {k: v for k, v in raw.items() if k not in COMMON_KEYS}
    allowed = spec.required + spec.optional
    for key in params:
        if key not in allowed:
            raise RuleError(
                f"{where}: unknown key {key!r} for check {spec.name!r}.{_suggest(key, allowed)} "
                f"Allowed: {', '.join(allowed)}."
            )
    for key in spec.required:
        if key not in params:
            raise RuleError(f"{where}: check {spec.name!r} needs the key {key!r}.")

    _validate_names(params, where)
    return checks.Rule(rule_id, spec.name, raw["description"], severity, params)


def _validate_cross_names(params: dict, where: str) -> None:
    """Names in rules between two systems: sales staging tables and ERP tables."""
    staging = params["staging_table"]
    if staging not in extractor.COLUMNS:
        raise RuleError(
            f"{where}: unknown staging table {staging!r}.{_suggest(staging, extractor.COLUMNS)}"
        )
    for key in ("column", "key"):
        if key in params and params[key] not in extractor.COLUMNS[staging]:
            raise RuleError(
                f"{where}: staging table {staging!r} has no column {params[key]!r}."
                f"{_suggest(params[key], extractor.COLUMNS[staging])} "
                f"Columns: {', '.join(extractor.COLUMNS[staging])}."
            )
    if "source_table" in params:
        source = params["source_table"]
        if source not in mapping.BY_SOURCE:
            raise RuleError(
                f"{where}: unknown ERP table {source!r}.{_suggest(source, mapping.BY_SOURCE)}"
            )
        known = [c.source for c in mapping.BY_SOURCE[source].columns]
        for key in ("source_column", "source_key"):
            if key in params and params[key] not in known:
                raise RuleError(
                    f"{where}: ERP table {source!r} has no column {params[key]!r}."
                    f"{_suggest(params[key], known)} Columns: {', '.join(known)}."
                )


def _validate_names(params: dict, where: str) -> None:
    """Tables and columns must exist in the target (see mapping.py)."""
    if "staging_table" in params:
        _validate_cross_names(params, where)
        return
    names = []
    for key in ("tables",):
        if key in params:
            names += _as_list(params[key], key, where)
    for key in ("table", "parent"):
        if key in params:
            names += _as_list(params[key], key, where, single=True)
    for name in names:
        if name not in mapping.BY_TARGET:
            raise RuleError(f"{where}: unknown table {name!r}.{_suggest(name, mapping.BY_TARGET)}")
    if "table" not in params:
        return
    table = mapping.BY_TARGET[params["table"]]
    known = [c.target for c in table.columns]
    columns = []
    if "columns" in params:
        columns += _as_list(params["columns"], "columns", where)
    if "column" in params:
        columns += _as_list(params["column"], "column", where, single=True)
    for column in columns:
        if column not in known:
            raise RuleError(
                f"{where}: table {table.target!r} has no column {column!r}."
                f"{_suggest(column, known)} Columns: {', '.join(known)}."
            )


def _as_list(value, key: str, where: str, single: bool = False) -> list[str]:
    if single:
        if not isinstance(value, str):
            raise RuleError(f"{where}: {key!r} must be a single name.")
        return [value]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        label = "table names" if key == "tables" else "column names"
        raise RuleError(f"{where}: {key!r} must be a list of {label}.")
    return value


def parse_rules(text: str, source: str = "rules") -> list[checks.Rule]:
    """Turn YAML text into validated rules."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise RuleError(f"{source}: not valid YAML. {error}") from error
    if not isinstance(document, dict) or not isinstance(document.get("rules"), list):
        raise RuleError(f"{source}: the file must have a top-level list called 'rules'.")

    rules, seen = [], set()
    for number, raw in enumerate(document["rules"], 1):
        where = f"{source}, rule {number}"
        if not isinstance(raw, dict):
            raise RuleError(f"{where}: each rule must be a block of key: value lines.")
        rule = _validate(raw, where)
        if rule.id in seen:
            raise RuleError(f"{where}: the id {rule.id!r} is used twice.")
        seen.add(rule.id)
        rules.append(rule)
    if not rules:
        raise RuleError(f"{source}: the file has no rules.")
    return rules


def load_rules(path: Path | str = DEFAULT_RULES) -> list[checks.Rule]:
    path = Path(path)
    if not path.exists():
        raise RuleError(f"{path}: file not found.")
    return parse_rules(path.read_text(encoding="utf-8"), str(path))
