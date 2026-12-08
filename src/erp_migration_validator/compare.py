"""The final test of the project: *detected = planted*.

Inputs: the manifest (what the injector broke, plus the baseline photo it took first) and the
findings (what the validator reported after the damage). Both identify a problem the same way:
(table, row id, column).

    detected   = row-level findings, minus the baseline (problems that were already there)
    planted    = the manifest entries
    matched    = detected and planted        (the validator found it)
    missed     = planted, not detected       (a defect the validator failed to see)
    unexpected = detected, not planted       (a false alarm, or damage nobody planted)

The test passes only when there are no missed and no unexpected entries.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

Key = tuple[str, int | None, str | None]
DEFAULT_COMPARISON = Path("output/comparison.json")


@dataclass
class Comparison:
    planted: dict[Key, dict]  # manifest entries by key
    detected: dict[Key, list[str]]  # findings (after the baseline) by key: rule ids that saw it
    baseline: set[Key] = field(default_factory=set)

    @property
    def matched(self) -> set[Key]:
        return set(self.planted) & set(self.detected)

    @property
    def missed(self) -> set[Key]:
        return set(self.planted) - set(self.detected)

    @property
    def unexpected(self) -> set[Key]:
        return set(self.detected) - set(self.planted)

    @property
    def ok(self) -> bool:
        return not self.missed and not self.unexpected

    def by_type(self) -> list[dict]:
        rows: dict[str, dict] = {}
        for key, defect in self.planted.items():
            row = rows.setdefault(
                defect["type"],
                {"type": defect["type"], "planted": 0, "detected": 0, "rules": set()},
            )
            row["planted"] += 1
            if key in self.detected:
                row["detected"] += 1
                row["rules"].update(self.detected[key])
        return [{**r, "rules": sorted(r["rules"])} for r in rows.values()]

    def to_dict(self) -> dict:
        def listing(keys, source=None):
            out = []
            for key in sorted(keys, key=lambda k: (k[0], -1 if k[1] is None else k[1], k[2] or "")):
                entry = {"table": key[0], "row_id": key[1], "column": key[2]}
                if source and key in source:
                    entry["defect"] = source[key]["id"]
                    entry["type"] = source[key]["type"]
                if key in self.detected:
                    entry["rules"] = sorted(self.detected[key])
                out.append(entry)
            return out

        return {
            "version": 1,
            "ok": self.ok,
            "planted": len(self.planted),
            "matched": len(self.matched),
            "missed": listing(self.missed, self.planted),
            "unexpected": listing(self.unexpected),
            "baseline_ignored": len(self.baseline),
            "by_type": self.by_type(),
        }


def _key(entry: dict) -> Key:
    return (entry["table"], entry["row_id"], entry["column"])


def compare(manifest: dict, findings: dict) -> Comparison:
    """Compare a manifest with the validator's findings (both as loaded from their JSON files)."""
    baseline = {tuple(k) for k in manifest.get("baseline_findings", [])}
    seen: dict[Key, set[str]] = defaultdict(set)
    for finding in findings["findings"]:
        if finding["row_id"] is not None:  # table-level findings explain, they do not identify
            seen[_key(finding)].add(finding["rule_id"])
    detected = {k: sorted(rules) for k, rules in seen.items() if k not in baseline}
    planted = {_key(d): d for d in manifest["defects"]}
    return Comparison(planted, detected, baseline)


def load(manifest_path: Path | str, findings_path: Path | str) -> Comparison:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    findings = json.loads(Path(findings_path).read_text(encoding="utf-8"))
    return compare(manifest, findings)


def _where(entry: dict) -> str:
    column = f".{entry['column']}" if entry["column"] else ""
    return f"{entry['table']} #{entry['row_id']}{column}"


def render_markdown(result: Comparison) -> str:
    data = result.to_dict()
    verdict = (
        f"**detected = planted**: all {data['planted']} planted defects were found, nothing else."
        if result.ok
        else f"**detected != planted**: {len(data['missed'])} missed, "
        f"{len(data['unexpected'])} unexpected."
    )
    out = [
        "# Detected versus planted",
        "",
        verdict,
        "",
        (
            f"{data['matched']} of {data['planted']} planted defects were found. "
            f"{data['baseline_ignored']} problems that were already there before planting "
            "(the baseline) are not counted."
        ),
        "",
        "| Defect type | Planted | Detected | Found by |",
        "|---|---:|---:|---|",
    ]
    for row in data["by_type"]:
        rules = ", ".join(f"`{r}`" for r in row["rules"]) or "-"
        out.append(f"| {row['type']} | {row['planted']} | {row['detected']} | {rules} |")
    if data["missed"]:
        out += ["", "## Missed (planted, not detected)", ""]
        out += [f"- {e['defect']} {e['type']}: {_where(e)}" for e in data["missed"]]
    if data["unexpected"]:
        out += ["", "## Unexpected (detected, not planted)", ""]
        out += [f"- {_where(e)} (rules: {', '.join(e['rules'])})" for e in data["unexpected"]]
    out.append("")
    return "\n".join(out)


def write(result: Comparison, folder: Path | str) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    as_json, as_md = folder / "comparison.json", folder / "comparison.md"
    as_json.write_text(json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8")
    as_md.write_text(render_markdown(result), encoding="utf-8")
    return as_json, as_md
