"""Command line entry point: ``erpval``.

Today it has one command, ``generate``. The migration, the defect injector and the
validator get their own commands in the next phases.
"""

from __future__ import annotations

import argparse
from importlib.metadata import version

from erp_migration_validator import generator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="erpval", description="ERP migration validator: a lab for data migration errors."
    )
    parser.add_argument(
        "--version", action="version", version=f"erpval {version('erp-migration-validator')}"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    gen = commands.add_parser("generate", help="fill the Dolibarr source with clean simulated data")
    defaults = generator.GeneratorConfig()
    gen.add_argument("--seed", type=int, default=defaults.seed, help="same seed, same data")
    gen.add_argument("--customers", type=int, default=defaults.customers)
    gen.add_argument("--products", type=int, default=defaults.products)
    gen.add_argument("--invoices", type=int, default=defaults.invoices)
    gen.add_argument("--dry-run", action="store_true", help="count rows, write nothing")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "generate":
        generator.run(
            generator.GeneratorConfig(
                seed=args.seed,
                customers=args.customers,
                products=args.products,
                invoices=args.invoices,
            ),
            dry_run=args.dry_run,
        )
    return 0
