"""The report is built from plain data. No database needed."""

from erp_migration_validator import report


def _data(extra_rows=0):
    rules = [
        {
            "id": "ok-rule",
            "check": "not_null",
            "severity": "error",
            "description": "All good.",
            "findings": 0,
            "error": None,
        },
        {
            "id": "bad-rule",
            "check": "references",
            "severity": "error",
            "description": "Links exist.",
            "findings": 2 + extra_rows,
            "error": None,
        },
        {
            "id": "soft-rule",
            "check": "checksum",
            "severity": "warning",
            "description": "Same.",
            "findings": 0,
            "error": None,
        },
        {
            "id": "broken-rule",
            "check": "row_count",
            "severity": "error",
            "description": "Counts.",
            "findings": 0,
            "error": "RuntimeError: database went away",
        },
    ]
    findings = [
        {
            "rule_id": "bad-rule",
            "severity": "error",
            "table": "invoice_line",
            "row_id": 10 + i,
            "column": "product_id",
            "message": f"<b>no product {i}</b>",
        }
        for i in range(2 + extra_rows)
    ]
    findings.append(
        {
            "rule_id": "bad-rule",
            "severity": "error",
            "table": "third_party",
            "row_id": None,
            "column": None,
            "message": "table level",
        }
    )
    rules[1]["findings"] += 1
    return {"version": 1, "rules": rules, "findings": findings}


def test_the_summary_counts_rules_and_findings():
    s = report.summary(_data())
    assert (s["rules"], s["ok"], s["with_findings"], s["failed"]) == (4, 2, 1, 1)
    assert (s["findings"], s["errors"], s["warnings"]) == (3, 3, 0)


def test_markdown_lists_every_rule_with_a_plain_result():
    md = report.render_markdown(_data())
    for word in ("ok-rule", "bad-rule", "broken-rule", "| OK |", "3 found", "could not run"):
        assert word in md
    assert "invoice_line #10.product_id" in md
    assert "third_party (whole table)" in md
    assert "database went away" in md


def test_long_lists_are_cut_and_point_to_the_json():
    md = report.render_markdown(_data(extra_rows=30))
    assert f"... and {33 - report.MAX_ROWS_PER_RULE} more" in md
    assert md.count("- invoice_line #") == report.MAX_ROWS_PER_RULE


def test_html_escapes_what_the_database_gives_it():
    page = report.render_html(_data())
    assert "<b>no product" not in page
    assert "&lt;b&gt;no product 0&lt;/b&gt;" in page
    assert page.startswith("<!doctype html>")


def test_the_same_data_gives_the_same_files(tmp_path):
    a = report.write_reports(_data(), tmp_path / "a")
    b = report.write_reports(_data(), tmp_path / "b")
    assert [p.name for p in a] == ["report.md", "report.html"]
    for x, y in zip(a, b, strict=True):
        assert x.read_text() == y.read_text()
