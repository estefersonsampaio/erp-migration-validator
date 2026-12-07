"""Command line entry point: ``erpval``.

Commands so far: ``generate``, ``create-target``, ``migrate`` and ``inject``. The validator
gets its own command in the next phase.
"""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import version

from erp_migration_validator import generator, injector, migrate, target_schema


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

    target = commands.add_parser(
        "create-target", help="create the empty tables in the PostgreSQL target"
    )
    target.add_argument("--reset", action="store_true", help="drop and recreate them first")

    mig = commands.add_parser(
        "migrate", help="copy the 8 Dolibarr tables into the PostgreSQL target (full load)"
    )
    mig.add_argument("--reset", action="store_true", help="drop and recreate the target first")
    mig.add_argument("--batch-size", type=int, default=1000)

    inj = commands.add_parser(
        "inject", help="plant known defects in the PostgreSQL target and write a manifest"
    )
    d = injector.InjectorConfig()
    inj.add_argument("--seed", type=int, default=d.seed, help="same seed, same defects")
    inj.add_argument("--duplicates", type=int, default=d.duplicates, help="duplicated customers")
    inj.add_argument("--orphans", type=int, default=d.orphans, help="keys pointing nowhere")
    inj.add_argument("--swapped-units", type=int, default=d.swapped_units, help="wrong units")
    inj.add_argument("--invalid-ibans", type=int, default=d.invalid_ibans, help="broken IBANs")
    inj.add_argument("--nulls", type=int, default=d.nulls, help="empty required fields")
    inj.add_argument(
        "--manifest", default=str(injector.DEFAULT_MANIFEST), help="where to write the manifest"
    )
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
    elif args.command == "create-target":
        tables = target_schema.create(reset=args.reset)
        print(f"Target ready: {len(tables)} tables in schema '{target_schema.SCHEMA}':")
        print("  " + ", ".join(tables))
    elif args.command == "migrate":
        results = migrate.migrate(batch_size=args.batch_size, reset=args.reset)
        print(f"{'source table':24s} {'target table':18s} {'read':>7s} {'stored':>7s}")
        for r in results:
            print(f"{r.source:24s} {r.target:18s} {r.source_rows:7d} {r.target_rows:7d}")
        print(f"Migrated {sum(r.target_rows for r in results)} rows in one transaction.")
    elif args.command == "inject":
        try:
            manifest = injector.inject(
                injector.InjectorConfig(
                    seed=args.seed,
                    duplicates=args.duplicates,
                    orphans=args.orphans,
                    swapped_units=args.swapped_units,
                    invalid_ibans=args.invalid_ibans,
                    nulls=args.nulls,
                ),
                manifest_path=args.manifest,
            )
        except injector.InjectionError as error:
            print(f"erpval: {error}", file=sys.stderr)
            return 1
        print(f"{'defect type':22s} {'planted':>7s}")
        for kind, n in manifest["planted"].items():
            print(f"{kind:22s} {n:7d}")
        print(f"Planted {len(manifest['defects'])} defects. Manifest: {args.manifest}")
    return 0
