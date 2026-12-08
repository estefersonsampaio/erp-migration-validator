"""The checks the validator can run, and the registry that knows them.

A *check* is a small function: it receives a rule (what to look at) and a context (the two
databases) and yields one ``Finding`` for every row that breaks the rule. The rules live in a YAML
file (see ``rules.py``); each rule names one check and gives it its parameters.

Adding a check is three steps: write the function, decorate it with ``@check(...)`` saying which
parameters it takes, and use its name in a YAML rule. The loader rejects rules with unknown
parameters, so typos are caught before anything runs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from sqlalchemy import Engine


@dataclass(frozen=True)
class Rule:
    """One line of the rules file."""

    id: str
    check: str
    description: str
    severity: str = "error"  # "error" or "warning"
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Finding:
    """One row that breaks one rule. This is what the report lists."""

    rule_id: str
    severity: str
    table: str  # target table
    row_id: int | None  # None: the finding is about the whole table
    column: str | None
    message: str

    def key(self) -> tuple[str, int | None, str | None]:
        """What identifies the problem, in the same shape as a manifest entry."""
        return (self.table, self.row_id, self.column)


@dataclass(frozen=True)
class Context:
    """The two databases a check may read. Checks only read, they never write."""

    source: Engine | None
    target: Engine


CheckFunction = Callable[[Rule, Context], Iterator[Finding]]


@dataclass(frozen=True)
class CheckSpec:
    name: str
    summary: str  # one plain sentence, shown by `erpval validate --list-checks`
    required: tuple[str, ...]  # parameters every rule of this kind must give
    optional: tuple[str, ...]
    run: CheckFunction


CHECKS: dict[str, CheckSpec] = {}


def check(name: str, summary: str, required: tuple[str, ...], optional: tuple[str, ...] = ()):
    """Register a check function under ``name``."""

    def register(function: CheckFunction) -> CheckFunction:
        if name in CHECKS:
            raise ValueError(f"check {name!r} is registered twice")
        CHECKS[name] = CheckSpec(name, summary, required, optional, function)
        return function

    return register
