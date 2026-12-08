"""Turns the validator's findings into a report a person can read.

Two files with the same content: ``report.md`` (plain text, good for a pull request or an email)
and ``report.html`` (one self-contained page, open it in any browser). Both are built from the
dictionary that ``validator.Report.to_dict()`` produces, so they can also be rebuilt from
``findings.json`` without touching the databases.

The report is deterministic: the same findings always give the same files (no clock, no random
order).
"""

from __future__ import annotations

import html
from collections import defaultdict
from pathlib import Path

BASELINE_NOTE = (
    "Some findings can come from the demo data itself and not from a planted defect "
    "(for example, the invalid IBANs Dolibarr ships with). That is the baseline."
)
MAX_ROWS_PER_RULE = 20  # long lists stay in findings.json; the report shows the first rows


def _group(data: dict) -> list[dict]:
    """Rules in file order, each with its own findings attached."""
    by_rule = defaultdict(list)
    for finding in data["findings"]:
        by_rule[finding["rule_id"]].append(finding)
    return [{**rule, "rows": by_rule.get(rule["id"], [])} for rule in data["rules"]]


def _status(rule: dict) -> str:
    if rule["error"]:
        return "could not run"
    return "OK" if not rule["findings"] else f"{rule['findings']} found"


def _where(finding: dict) -> str:
    row = f" #{finding['row_id']}" if finding["row_id"] is not None else " (whole table)"
    column = f".{finding['column']}" if finding["column"] else ""
    return f"{finding['table']}{row}{column}"


def summary(data: dict) -> dict:
    rules = data["rules"]
    return {
        "rules": len(rules),
        "ok": sum(1 for r in rules if not r["error"] and not r["findings"]),
        "with_findings": sum(1 for r in rules if r["findings"]),
        "failed": sum(1 for r in rules if r["error"]),
        "findings": len(data["findings"]),
        "errors": sum(1 for f in data["findings"] if f["severity"] == "error"),
        "warnings": sum(1 for f in data["findings"] if f["severity"] == "warning"),
    }


def render_markdown(data: dict) -> str:
    s, groups = summary(data), _group(data)
    out = [
        "# Validation report",
        "",
        f"**{s['findings']} findings** from **{s['rules']} rules**: "
        f"{s['ok']} rules passed, {s['with_findings']} found problems"
        + (f", {s['failed']} could not run" if s["failed"] else "")
        + f". ({s['errors']} errors, {s['warnings']} warnings.)",
        "",
        "## Rules",
        "",
        "| Rule | Check | Severity | Result | What it checks |",
        "|---|---|---|---|---|",
    ]
    for r in groups:
        out.append(
            f"| `{r['id']}` | {r['check']} | {r['severity']} | {_status(r)} | {r['description']} |"
        )
    shown = [r for r in groups if r["rows"] or r["error"]]
    if shown:
        out += ["", "## What was found", ""]
    for r in shown:
        out += [f"### `{r['id']}`: {r['description']}", ""]
        if r["error"]:
            out += [f"The rule could not run: `{r['error']}`", ""]
        for f in r["rows"][:MAX_ROWS_PER_RULE]:
            out.append(f"- {_where(f)}: {f['message']}")
        hidden = len(r["rows"]) - MAX_ROWS_PER_RULE
        if hidden > 0:
            out.append(f"- ... and {hidden} more (see `findings.json`)")
        out.append("")
    out += [
        "---",
        BASELINE_NOTE,
        "",
    ]
    return "\n".join(out)


_CSS = """
*{box-sizing:border-box}body{font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
margin:0;background:#f6f3ec;color:#1d1b1a;line-height:1.45}
main{max-width:980px;margin:0 auto;padding:40px 24px 64px}
h1{font-size:34px;margin:0 0 8px}h2{font-size:22px;margin:40px 0 12px}
h3{font-size:17px;margin:26px 0 8px}code{background:#ece6d8;padding:1px 6px;border-radius:5px;font-size:.92em}
.cards{display:flex;gap:14px;flex-wrap:wrap;margin:22px 0}
.card{background:#fff;border:1px solid #ddd5c4;border-radius:14px;padding:14px 20px;min-width:150px}
.card b{display:block;font-size:30px;line-height:1.1}.card span{color:#6d655a;font-size:14px}
.card.bad b{color:#c23a1f}.card.good b{color:#2f7d4f}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #ddd5c4;border-radius:10px;
overflow:hidden;font-size:14.5px}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid #eee7d8;vertical-align:top}
th{background:#efe9db;font-size:12.5px;letter-spacing:.06em;text-transform:uppercase;color:#6d655a}
tr:last-child td{border-bottom:0}
.badge{display:inline-block;padding:2px 10px;border-radius:99px;font-size:13px;font-weight:600;white-space:nowrap}
.ok{background:#dcefe3;color:#1f6b41}.found{background:#fbd9d0;color:#a52f17}
.fail{background:#1d1b1a;color:#fff}.warn{background:#fdecc8;color:#8a5a00}
ul{margin:6px 0 0;padding-left:20px}li{margin:3px 0}
.note{margin-top:40px;padding-top:16px;border-top:1px solid #ddd5c4;color:#6d655a;font-size:14px}
"""


def render_html(data: dict) -> str:
    e = html.escape
    s, groups = summary(data), _group(data)

    def card(value, label, kind=""):
        return f'<div class="card {kind}"><b>{value}</b><span>{e(label)}</span></div>'

    def badge(r):
        kind = (
            "fail"
            if r["error"]
            else "ok"
            if not r["findings"]
            else ("warn" if r["severity"] == "warning" else "found")
        )
        return f'<span class="badge {kind}">{e(_status(r))}</span>'

    rows = "".join(
        f"<tr><td><code>{e(r['id'])}</code></td><td>{e(r['check'])}</td>"
        f"<td>{e(r['severity'])}</td><td>{badge(r)}</td><td>{e(r['description'])}</td></tr>"
        for r in groups
    )
    details = []
    for r in groups:
        if not (r["rows"] or r["error"]):
            continue
        items = "".join(
            f"<li><code>{e(_where(f))}</code> {e(f['message'])}</li>"
            for f in r["rows"][:MAX_ROWS_PER_RULE]
        )
        if len(r["rows"]) > MAX_ROWS_PER_RULE:
            items += f"<li>... and {len(r['rows']) - MAX_ROWS_PER_RULE} more (see <code>findings.json</code>)</li>"
        error = f"<p>The rule could not run: <code>{e(r['error'])}</code></p>" if r["error"] else ""
        details.append(
            f"<h3><code>{e(r['id'])}</code> {e(r['description'])}</h3>{error}<ul>{items}</ul>"
        )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Validation report</title><style>{_CSS}</style></head><body><main>"
        "<h1>Validation report</h1>"
        f"<p>{s['findings']} findings from {s['rules']} rules.</p>"
        '<div class="cards">'
        + card(s["rules"], "rules run")
        + card(s["ok"], "rules passed", "good")
        + card(s["with_findings"], "rules with findings", "bad" if s["with_findings"] else "")
        + card(s["failed"], "rules that could not run", "bad" if s["failed"] else "")
        + card(s["findings"], "findings in total")
        + "</div><h2>Rules</h2><table><tr><th>Rule</th><th>Check</th><th>Severity</th>"
        f"<th>Result</th><th>What it checks</th></tr>{rows}</table>"
        + ("<h2>What was found</h2>" + "".join(details) if details else "")
        + f'<p class="note">{e(BASELINE_NOTE)}</p></main></body></html>\n'
    )


def write_reports(data: dict, folder: Path | str) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    md, page = folder / "report.md", folder / "report.html"
    md.write_text(render_markdown(data), encoding="utf-8")
    page.write_text(render_html(data), encoding="utf-8")
    return md, page
