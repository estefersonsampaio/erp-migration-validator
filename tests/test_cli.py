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
