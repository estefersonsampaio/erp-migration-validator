"""Runs the rules and collects what they find.

The validator never changes data. It runs every rule, keeps going if one rule itself breaks (the
failure is recorded, not hidden), and returns a ``Report`` that the next steps turn into a file
and compare with the manifest.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from erp_migration_validator import checks
from erp_migration_validator.checks import Context, Finding, Rule

DEFAULT_FINDINGS = Path("output/findings.json")


@dataclass
class RuleResult:
    rule: Rule
    findings: list[Finding] = field(default_factory=list)
    error: str | None = None  # the rule could not run (for example, the database failed)


@dataclass
class Report:
    results: list[RuleResult]

    @property
    def findings(self) -> list[Finding]:
        return [f for r in self.results for f in r.findings]

    @property
    def failed_rules(self) -> list[RuleResult]:
        return [r for r in self.results if r.error]

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "rules": [
                {
                    "id": r.rule.id,
                    "check": r.rule.check,
                    "severity": r.rule.severity,
                    "description": r.rule.description,
                    "findings": len(r.findings),
                    "error": r.error,
                }
                for r in self.results
            ],
            "findings": [asdict(f) for f in self.findings],
        }

    def write(self, path: Path | str = DEFAULT_FINDINGS) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path


def run(rules: list[Rule], ctx: Context) -> Report:
    """Run every rule, in file order."""
    results = []
    for rule in rules:
        result = RuleResult(rule)
        try:
            result.findings = list(checks.CHECKS[rule.check].run(rule, ctx))
        except Exception as error:  # noqa: BLE001 - one broken rule must not hide the others
            result.error = f"{type(error).__name__}: {error}"
        results.append(result)
    return Report(results)
