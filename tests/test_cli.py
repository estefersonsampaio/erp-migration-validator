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
