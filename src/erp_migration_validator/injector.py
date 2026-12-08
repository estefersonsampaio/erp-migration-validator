"""The defect injector: plants known errors in the PostgreSQL target and writes a manifest.

It runs AFTER ``erpval migrate``. The migration is a faithful copy, so at that point the target
equals the source. The injector then breaks a small, known set of rows and records every change
in a manifest (a JSON file). The validator (next phase) must find exactly what the manifest says:
*detected = planted*.

Five defect types, each with a few variants:

  duplicate_customer  a second ``third_party`` row with the same name and business id
  orphan_key          a foreign key that points to a row that does not exist
  swapped_unit        a unit of measure changed (kg -> g, or an invoice line in another unit)
  invalid_iban        an IBAN whose check digits are wrong
  null_required       a required field left empty (customer name, invoice ref or invoice date)

Rules that keep the result clean and easy to check:
  * only rows created by ``erpval generate`` are touched (id >= 10000), never Dolibarr's demo rows;
  * a row receives at most one defect, so every finding maps to exactly one manifest entry;
  * the same seed on the same data always plants the same defects, and the manifest is identical;
  * everything happens in one transaction, and the manifest is written before it is committed.
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, text

from erp_migration_validator import mapping, target_schema
from erp_migration_validator.generator import ID_BASE, is_valid_iban

MANIFEST_VERSION = 1
DEFAULT_MANIFEST = Path("output/manifest.json")
PLANTED_ID_BASE = 900_000  # ids for rows the injector adds (duplicates)
ORPHAN_ID_BASE = 9_000_000  # ids that no row has, used by broken foreign keys
GRAMS = -3  # Dolibarr stores weight units as powers of ten: 0 = kg, -3 = g

DEFECT_TYPES = (
    "duplicate_customer",
    "orphan_key",
    "swapped_unit",
    "invalid_iban",
    "null_required",
)

# (table, column) choices for the variants. Order matters: variants are used in turn.
ORPHAN_TARGETS = (
    ("invoice_line", "product_id"),
    ("bank_account", "third_party_id"),
    ("invoice", "third_party_id"),
)
NULL_TARGETS = (
    ("third_party", "name"),
    ("invoice", "ref"),
    ("invoice", "invoice_date"),
)
SWAP_TARGETS = (
    ("product", "weight_unit"),
    ("invoice_line", "unit_id"),
)


class InjectionError(Exception):
    """The target is not in a state where defects can be planted, or there is nothing to break."""


@dataclass(frozen=True)
class InjectorConfig:
    seed: int = 42
    duplicates: int = 5
    orphans: int = 5
    swapped_units: int = 5
    invalid_ibans: int = 5
    nulls: int = 5

    def counts(self) -> dict[str, int]:
        return {
            "duplicate_customer": self.duplicates,
            "orphan_key": self.orphans,
            "swapped_unit": self.swapped_units,
            "invalid_iban": self.invalid_ibans,
            "null_required": self.nulls,
        }


@dataclass(frozen=True)
class Defect:
    id: str  # D001, D002, ...
    type: str  # one of DEFECT_TYPES
    table: str  # target table
    row_id: int  # id of the row that is wrong (for a duplicate: the new row)
    column: str | None  # column that was changed (None for a duplicate: the whole row is new)
    before: object  # value before the change (None for a duplicate)
    after: object  # value after the change (None for a duplicate)
    related_id: int | None  # duplicate: id of the original row


# ---------------------------------------------------------------------------------------------
# Planning: decide what to break. Pure logic on rows read from the target, easy to test.
# ---------------------------------------------------------------------------------------------


def _split(total: int, parts: int) -> list[int]:
    """Share ``total`` between ``parts`` variants as evenly as possible (5, 3 -> 2, 2, 1)."""
    return [total // parts + (1 if i < total % parts else 0) for i in range(parts)]


def break_iban(iban: str) -> str:
    """Return the same IBAN with wrong check digits (same length, same spacing)."""
    compact = iban.replace(" ", "")
    digits = int(compact[2:4])
    for step in range(1, 100):
        wrong = f"{(digits + step) % 100:02d}"
        broken = compact[:2] + wrong + compact[4:]
        if not is_valid_iban(broken):
            # keep the original grouping in blocks of four
            return " ".join(broken[i : i + 4] for i in range(0, len(broken), 4))
    raise InjectionError(f"could not break the IBAN {iban!r}")  # pragma: no cover


def plan(
    candidates: dict[tuple[str, str | None], list[tuple]],
    unit_ids: list[int],
    cfg: InjectorConfig,
) -> list[Defect]:
    """Choose the defects.

    ``candidates[(table, column)]`` lists ``(id, value)`` for the generated rows whose column is
    not empty (``column`` None: ids of all generated rows). A row is used at most once.
    """
    rng = random.Random(cfg.seed)
    used: dict[str, set[int]] = {}
    defects: list[Defect] = []

    def take(table: str, column: str | None, n: int) -> list[tuple]:
        pool = [r for r in candidates[(table, column)] if r[0] not in used.setdefault(table, set())]
        if len(pool) < n:
            raise InjectionError(
                f"need {n} rows in {table}{'.' + column if column else ''}, only {len(pool)} "
                "available. Generate more data (erpval generate) or ask for fewer defects."
            )
        chosen = rng.sample(pool, n)
        used[table].update(r[0] for r in chosen)
        return chosen

    def add(kind: str, table: str, row_id: int, column, before, after, related=None) -> None:
        defects.append(
            Defect(f"D{len(defects) + 1:03d}", kind, table, row_id, column, before, after, related)
        )

    # 1. duplicate customers: first, so their originals are not reused by the null defects
    for k, (original_id, _) in enumerate(take("third_party", "business_id", cfg.duplicates), 1):
        add("duplicate_customer", "third_party", PLANTED_ID_BASE + k, None, None, None, original_id)

    # 2. orphan keys
    k = 0
    for (table, column), n in zip(ORPHAN_TARGETS, _split(cfg.orphans, len(ORPHAN_TARGETS))):
        for row_id, value in take(table, column, n):
            k += 1
            add("orphan_key", table, row_id, column, value, ORPHAN_ID_BASE + k)

    # 3. swapped units
    n_weight, n_line = _split(cfg.swapped_units, len(SWAP_TARGETS))
    for row_id, value in take("product", "weight_unit", n_weight):
        add("swapped_unit", "product", row_id, "weight_unit", value, GRAMS)
    for row_id, value in take("invoice_line", "unit_id", n_line):
        other = rng.choice([u for u in unit_ids if u != value])
        add("swapped_unit", "invoice_line", row_id, "unit_id", value, other)

    # 4. invalid IBANs
    for row_id, iban in take("bank_account", "iban", cfg.invalid_ibans):
        add("invalid_iban", "bank_account", row_id, "iban", iban, break_iban(iban))

    # 5. nulls in required fields
    for (table, column), n in zip(NULL_TARGETS, _split(cfg.nulls, len(NULL_TARGETS))):
        for row_id, value in take(table, column, n):
            add("null_required", table, row_id, column, value, None)

    return defects


# ---------------------------------------------------------------------------------------------
# Reading the target and applying the plan.
# ---------------------------------------------------------------------------------------------

_SCHEMA = target_schema.SCHEMA
_MARKER = "erpval: defects injected"


def _json_safe(value):
    return value if value is None or isinstance(value, (int, str)) else str(value)


def _read_candidates(conn: Connection) -> dict[tuple[str, str | None], list[tuple]]:
    wanted: set[tuple[str, str | None]] = {
        ("third_party", "business_id"),
        ("product", "weight_unit"),
        ("invoice_line", "unit_id"),
        ("bank_account", "iban"),
        *ORPHAN_TARGETS,
        *NULL_TARGETS,
    }
    out: dict[tuple[str, str | None], list[tuple]] = {}
    for table, column in sorted(wanted):
        extra = ""
        if (table, column) == ("product", "weight_unit"):
            # only products that really have a weight in kilograms
            extra = " AND weight IS NOT NULL AND weight_unit = 0"
        if (table, column) == ("third_party", "business_id"):
            # a duplicate needs both name and business id
            extra = " AND name IS NOT NULL"
        rows = conn.execute(
            text(
                f"SELECT id, {column} FROM {_SCHEMA}.{table} "
                f"WHERE id >= :base AND {column} IS NOT NULL{extra} ORDER BY id"
            ),
            {"base": ID_BASE},
        ).all()
        out[(table, column)] = [tuple(r) for r in rows]
    return out


def _row_counts(conn: Connection) -> dict[str, int]:
    return {
        t.target: conn.execute(text(f"SELECT COUNT(*) FROM {_SCHEMA}.{t.target}")).scalar_one()
        for t in mapping.TABLES
    }


def _apply(conn: Connection, defect: Defect) -> None:
    table = f"{_SCHEMA}.{defect.table}"
    if defect.type == "duplicate_customer":
        columns = [c.target for c in mapping.BY_TARGET[defect.table].columns]
        others = ", ".join(columns[1:])
        result = conn.execute(
            text(
                f"INSERT INTO {table} ({', '.join(columns)}) "
                f"SELECT :new_id, {others} FROM {table} WHERE id = :original"
            ),
            {"new_id": defect.row_id, "original": defect.related_id},
        )
    else:
        result = conn.execute(
            text(
                f"UPDATE {table} SET {defect.column} = :after "
                f"WHERE id = :id AND {defect.column} IS NOT DISTINCT FROM :before"
            ),
            {"after": defect.after, "id": defect.row_id, "before": defect.before},
        )
    if result.rowcount != 1:  # the plan and the data disagree: stop, nothing is kept
        raise InjectionError(f"{defect.id}: expected to change one row, changed {result.rowcount}")


def inject(
    cfg: InjectorConfig = InjectorConfig(),
    target: Engine | None = None,
    manifest_path: Path | str = DEFAULT_MANIFEST,
    baseline_findings: list[tuple] | None = None,
) -> dict:
    """Plant the defects, write the manifest, return it. Everything in one transaction.

    ``baseline_findings`` is the validator's photo of the clean copy, as (table, row id, column)
    keys. It is stored in the manifest so the final comparison can ignore what was already there.
    """
    target = target or create_engine(target_schema.target_url())
    manifest_path = Path(manifest_path)
    with target.begin() as conn:
        marker = conn.execute(
            text("SELECT obj_description(CAST(:schema AS regnamespace), 'pg_namespace')"),
            {"schema": _SCHEMA},
        ).scalar()
        if marker and marker.startswith(_MARKER):
            raise InjectionError(
                "this target already has planted defects. Run `erpval migrate` to get a clean "
                "copy first."
            )
        baseline = _row_counts(conn)
        if not all(baseline.values()):
            raise InjectionError("the target is empty. Run `erpval generate` and `erpval migrate`.")

        unit_ids = [r[0] for r in conn.execute(text(f"SELECT id FROM {_SCHEMA}.unit ORDER BY id"))]
        defects = plan(_read_candidates(conn), unit_ids, cfg)
        for defect in defects:
            _apply(conn, defect)

        manifest = {
            "version": MANIFEST_VERSION,
            "seed": cfg.seed,
            "baseline_rows": baseline,
            "planted": {t: sum(d.type == t for d in defects) for t in DEFECT_TYPES},
            "defects": [{k: _json_safe(v) for k, v in asdict(d).items()} for d in defects],
        }
        if baseline_findings is not None:
            manifest["baseline_findings"] = sorted(
                (list(k) for k in baseline_findings),
                key=lambda k: (k[0], -1 if k[1] is None else k[1], k[2] or ""),
            )
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        conn.execute(text(f"COMMENT ON SCHEMA {_SCHEMA} IS '{_MARKER} (seed {cfg.seed})'"))
    return manifest


def load_manifest(path: Path | str = DEFAULT_MANIFEST) -> dict:
    """Read a manifest back (the validator uses this)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))
