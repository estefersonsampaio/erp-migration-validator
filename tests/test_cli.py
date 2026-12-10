import pytest

from erp_migration_validator.cli import build_parser, main


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        build_parser().parse_args(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith("erpval ")


def test_command_is_required():
    with pytest.raises(SystemExit) as exit_info:
        build_parser().parse_args([])
    assert exit_info.value.code == 2


def test_generate_dry_run_counts_rows_and_writes_nothing(capsys):
    assert (
        main(["generate", "--dry-run", "--customers", "5", "--products", "12", "--invoices", "9"])
        == 0
    )
    out = capsys.readouterr().out
    assert "llx_societe" in out and "5 rows" in out
    assert "Dry run: nothing was written." in out


def test_inject_options_have_sensible_defaults():
    args = build_parser().parse_args(["inject"])
    assert (args.seed, args.duplicates, args.orphans) == (42, 5, 5)
    assert str(args.manifest).endswith("manifest.json")


def test_readme_documents_every_command():
    """Keep the README honest: each CLI command appears in its commands table."""
    from pathlib import Path

    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    parser = build_parser()
    commands = next(a for a in parser._actions if a.dest == "command").choices
    for name in commands:
        assert f"`uv run erpval {name}`" in readme, name


def test_validate_lists_the_checks(capsys):
    assert main(["validate", "--list-checks"]) == 0
    assert "not_null" in capsys.readouterr().out


def test_validate_stops_on_a_bad_rules_file(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("rules:\n  - id: x\n    check: nope\n    description: d\n")
    assert main(["validate", "--rules", str(bad)]) == 2
    assert "unknown check" in capsys.readouterr().err


def test_compare_without_the_files_explains_what_to_run(tmp_path, capsys):
    code = main(
        ["compare", "--manifest", str(tmp_path / "m.json"), "--findings", str(tmp_path / "f.json")]
    )
    assert code == 2
    assert "erpval inject" in capsys.readouterr().err


def _fake_main(monkeypatch, codes=None):
    """Record the commands `demo` runs instead of running them."""
    from erp_migration_validator import cli

    calls = []
    monkeypatch.setattr(cli, "_unreachable", lambda: None)

    def fake(argv):
        calls.append(argv)
        return (codes or {}).get(argv[0], 0)

    monkeypatch.setattr(cli, "main", fake)
    return calls


def test_demo_runs_the_six_steps_in_order_with_the_same_seed(monkeypatch, capsys):
    calls = _fake_main(monkeypatch)
    assert main(["demo", "--seed", "7"]) == 0
    assert [c[0] for c in calls] == [
        "generate",
        "migrate",
        "extract",
        "inject",
        "validate",
        "compare",
    ]
    assert calls[0][:3] == ["generate", "--seed", "7"]
    assert calls[2] == ["extract", "--seed", "7"] and calls[3] == ["inject", "--seed", "7"]
    assert "[6/6]" in capsys.readouterr().out


def test_demo_stops_at_the_first_failing_step(monkeypatch, capsys):
    calls = _fake_main(monkeypatch, {"migrate": 1})
    assert main(["demo"]) == 1
    assert [c[0] for c in calls] == ["generate", "migrate"]
    assert "step 2 failed" in capsys.readouterr().err


def test_demo_returns_the_verdict_of_the_comparison(monkeypatch):
    _fake_main(monkeypatch, {"compare": 1})
    assert main(["demo"]) == 1  # detected != planted must fail the whole demo


def test_demo_tells_the_user_to_start_docker_when_a_database_is_down(monkeypatch, capsys):
    from erp_migration_validator import cli

    monkeypatch.setattr(cli, "_unreachable", lambda: "cannot reach the PostgreSQL database.")
    assert main(["demo"]) == 2
    assert "cannot reach" in capsys.readouterr().err


def test_unreachable_message_names_the_docker_command(monkeypatch):
    from erp_migration_validator import cli

    monkeypatch.setenv("TARGET_DB_PORT", "1")
    monkeypatch.setenv("DOLIBARR_DB_PORT", "1")
    message = cli._unreachable()
    assert message and "docker compose" in message


def test_extract_options_have_sensible_defaults():
    args = build_parser().parse_args(["extract"])
    assert args.url.startswith("http://") and args.page_size == 50 and args.token
