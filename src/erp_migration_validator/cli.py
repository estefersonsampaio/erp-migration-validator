"""Command line entry point: ``erpval``.

Commands: ``generate``, ``create-target``, ``migrate``, ``extract``, ``inject``, ``validate``,
``compare`` and ``demo`` (all of them in a row).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from importlib.metadata import version

import httpx
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from erp_migration_validator import (
    checks,
    compare,
    extractor,
    generator,
    injector,
    migrate,
    report,
    rules,
    target_schema,
    validator,
)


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

    ext = commands.add_parser(
        "extract", help="copy customers and orders from the sales API into MySQL staging tables"
    )
    ext.add_argument(
        "--url", default=os.environ.get("SALES_API_URL", "http://127.0.0.1:8000"), help="sales API"
    )
    ext.add_argument(
        "--token", default=os.environ.get("SALES_API_TOKEN", "demo-token"), help="API token"
    )
    ext.add_argument("--page-size", type=int, default=50, help="rows per request (at most 100)")
    ext.add_argument(
        "--seed",
        type=int,
        default=None,
        help="first ask the service to rebuild its data for this seed (use the one of `generate`)",
    )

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
        "--sales-defects",
        type=int,
        default=d.sales_defects,
        help="per sales defect type, planted in the sales staging tables (0 plants none)",
    )
    inj.add_argument(
        "--manifest", default=str(injector.DEFAULT_MANIFEST), help="where to write the manifest"
    )
    inj.add_argument(
        "--rules", default=str(rules.DEFAULT_RULES), help="rules used for the baseline photo"
    )

    val = commands.add_parser(
        "validate", help="run the rules in a YAML file against the PostgreSQL target"
    )
    val.add_argument("--rules", default=str(rules.DEFAULT_RULES), help="rules file (YAML)")
    val.add_argument(
        "--output",
        default=str(validator.DEFAULT_FINDINGS),
        help="where to write the findings (the report files go in the same folder)",
    )
    cmp_ = commands.add_parser(
        "compare", help="check that what the validator found is exactly what was planted"
    )
    cmp_.add_argument("--manifest", default=str(injector.DEFAULT_MANIFEST))
    cmp_.add_argument("--findings", default=str(validator.DEFAULT_FINDINGS))
    cmp_.add_argument("--output-dir", default="output", help="where to write comparison.json/.md")
    demo = commands.add_parser(
        "demo",
        help="run everything in a row: generate, migrate, inject, validate, compare",
    )
    demo.add_argument("--seed", type=int, default=generator.GeneratorConfig().seed)
    val.add_argument("--list-checks", action="store_true", help="show the available checks")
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
    elif args.command == "extract":
        return _extract(args)
    elif args.command == "inject":
        try:
            baseline = _baseline(args.rules)
            manifest = injector.inject(
                injector.InjectorConfig(
                    seed=args.seed,
                    duplicates=args.duplicates,
                    orphans=args.orphans,
                    swapped_units=args.swapped_units,
                    invalid_ibans=args.invalid_ibans,
                    nulls=args.nulls,
                    sales_defects=args.sales_defects,
                ),
                manifest_path=args.manifest,
                baseline_findings=baseline,
            )
        except (injector.InjectionError, rules.RuleError) as error:
            print(f"erpval: {error}", file=sys.stderr)
            return 1
        print(f"{'defect type':30s} {'planted':>7s}")
        for kind, n in manifest["planted"].items():
            print(f"{kind:30s} {n:7d}")
        print(f"Planted {len(manifest['defects'])} defects. Manifest: {args.manifest}")
    elif args.command == "validate":
        return _validate(args)
    elif args.command == "compare":
        return _compare(args)
    elif args.command == "demo":
        return _demo(args)
    return 0


def _extract(args) -> int:
    try:
        result = extractor.extract(args.url, args.token, page_size=args.page_size, seed=args.seed)
    except extractor.ExtractionError as error:
        print(f"erpval: {error}", file=sys.stderr)
        return 1
    except OperationalError:
        print(
            "erpval: cannot reach the MySQL database (Dolibarr's). Start the lab first.",
            file=sys.stderr,
        )
        return 1
    s = result.stats
    print(f"{extractor.CUSTOMERS}: {result.customers} rows")
    print(f"{extractor.ORDERS}: {result.orders} rows")
    print(
        f"{s.requests} requests, {s.retries} retries "
        f"({s.rate_limited} too many requests, {s.server_errors} server errors, "
        f"{s.network_errors} dropped connections), {s.waited:.1f} s waiting."
    )
    return 0


def _unreachable() -> str | None:
    """None if both databases answer, otherwise a message that says what to do."""
    for name, url in (
        ("Dolibarr", generator.database_url()),
        ("PostgreSQL", target_schema.target_url()),
    ):
        try:
            create_engine(url).connect().close()
        except OperationalError:
            return (
                f"cannot reach the {name} database. Start the lab first:\n"
                "  docker compose -f compose/docker-compose.yml up -d\n"
                "and wait 2 to 3 minutes for Dolibarr to install itself."
            )
    try:
        httpx.get(f"{os.environ.get('SALES_API_URL', 'http://127.0.0.1:8000')}/health", timeout=3)
    except httpx.HTTPError:
        return (
            "cannot reach the sales API. Start it:\n"
            "  docker compose -f compose/docker-compose.yml up -d sales-api"
        )
    return None


def _demo(args) -> int:
    """The whole experiment in one command. Stops at the first step that fails."""
    problem = _unreachable()
    if problem:
        print(f"erpval: {problem}", file=sys.stderr)
        return 2
    size = generator.GeneratorConfig()
    steps = [
        (
            "Generate clean simulated data in Dolibarr",
            [
                "generate",
                "--seed",
                str(args.seed),
                "--customers",
                str(size.customers),
                "--products",
                str(size.products),
                "--invoices",
                str(size.invoices),
            ],
        ),
        ("Migrate it to PostgreSQL (a faithful copy)", ["migrate", "--reset"]),
        (
            "Copy the sales API (second source) into staging tables",
            ["extract", "--seed", str(args.seed)],
        ),
        (
            "Photograph the clean copy, then plant known defects",
            ["inject", "--seed", str(args.seed)],
        ),
        ("Run the validator rules", ["validate"]),
        ("Compare: detected = planted?", ["compare"]),
    ]
    started = time.monotonic()
    code = 0
    for number, (title, argv) in enumerate(steps, 1):
        print(f"\n[{number}/{len(steps)}] {title}")
        code = main(argv)
        if code not in (0, 1) or (code == 1 and argv[0] != "compare"):
            print(f"erpval: step {number} failed (exit {code}), stopping.", file=sys.stderr)
            return code
    print(
        f"\nDone in {time.monotonic() - started:.1f}s. Open output/report.html to see the report."
    )
    return code


def _baseline(rules_path: str) -> list[tuple]:
    """Photo of the clean copy: what the validator already finds before anything is planted."""
    result = validator.run(
        rules.load_rules(rules_path),
        checks.Context(
            create_engine(generator.database_url()), create_engine(target_schema.target_url())
        ),
    )
    if result.failed_rules:
        raise injector.InjectionError(
            f"rule {result.failed_rules[0].rule.id!r} could not run: {result.failed_rules[0].error}"
        )
    return [f.key() for f in result.findings if f.row_id is not None]


def _compare(args) -> int:
    try:
        result = compare.load(args.manifest, args.findings)
    except FileNotFoundError as error:
        print(
            f"erpval: {error.filename} not found. Run `erpval inject` and `erpval validate`.",
            file=sys.stderr,
        )
        return 2
    print(f"{'defect type':30s} {'planted':>7s} {'detected':>8s}")
    for row in result.by_type():
        print(f"{row['type']:30s} {row['planted']:7d} {row['detected']:8d}")
    json_path, md_path = compare.write(result, args.output_dir)
    if result.ok:
        print(f"detected = planted: all {len(result.planted)} defects found, nothing else.")
    else:
        print(
            f"detected != planted: {len(result.missed)} missed, {len(result.unexpected)} unexpected."
        )
    print(f"Written: {json_path}, {md_path}")
    return 0 if result.ok else 1


def _validate(args) -> int:
    if args.list_checks:
        for spec in checks.CHECKS.values():
            keys = ", ".join(spec.required + tuple(f"[{o}]" for o in spec.optional))
            print(f"{spec.name:20s} {spec.summary}  (keys: {keys})")
        return 0
    try:
        loaded = rules.load_rules(args.rules)
    except rules.RuleError as error:
        print(f"erpval: {error}", file=sys.stderr)
        return 2
    result_report = validator.run(
        loaded,
        checks.Context(
            create_engine(generator.database_url()), create_engine(target_schema.target_url())
        ),
    )
    print(f"{'rule':36s} {'check':16s} {'findings':>8s}")
    for result in result_report.results:
        shown = "ERROR" if result.error else len(result.findings)
        print(f"{result.rule.id:36s} {result.rule.check:16s} {shown:>8}")
        if result.error:
            print(f"  {result.error}", file=sys.stderr)
    path = result_report.write(args.output)
    markdown, page = report.write_reports(result_report.to_dict(), path.parent)
    print(f"{len(result_report.findings)} findings in {len(loaded)} rules.")
    print(f"Written: {path}, {markdown}, {page}")
    return 1 if result_report.failed_rules else 0
