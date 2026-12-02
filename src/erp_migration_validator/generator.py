"""Deterministic generator of clean, simulated ERP data for Dolibarr.

Same seed, same data. All people, companies, e-mails and IBANs are invented
(e-mails use the reserved ``example.com`` domain). The data is *clean* on purpose:
no duplicates, no orphan keys, valid IBANs, totals that add up. Defects are planted
later by a separate injector, so that every error in the pipeline is a known one.

Run it against the Dolibarr from ``compose/docker-compose.yml``::

    uv run python -m erp_migration_validator.generator --dry-run   # only count rows
    uv run python -m erp_migration_validator.generator             # load into MariaDB

Generated rows use ids from ``ID_BASE`` upwards, so the demo rows that ship with
Dolibarr are never touched, and running the generator twice gives the same result.
"""

from __future__ import annotations

import os
import random
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

ID_BASE = 10_000  # generated rows start here; Dolibarr demo rows are below
CENT = Decimal("0.01")

# Dolibarr reference ids used by the generated rows
COUNTRIES = {"FR": 1, "ES": 4, "DE": 5}
UNIT_PIECE, UNIT_HOUR, UNIT_KG, UNIT_LITER = 1, 4, 6, 12
PAY_TRANSFER, PAY_CARD, PAY_CHEQUE = 2, 6, 7

# Tables in dependency order (parents first). Deleting walks it backwards.
TABLES = [
    "llx_societe",
    "llx_societe_rib",
    "llx_product",
    "llx_facture",
    "llx_facturedet",
    "llx_paiement",
    "llx_paiement_facture",
]

_COMPANY_START = [
    "Nova",
    "Atlas",
    "Iberia",
    "Rhein",
    "Loire",
    "Sierra",
    "Alba",
    "Norte",
    "Delta",
    "Orbita",
    "Vega",
    "Costa",
    "Aurora",
    "Brisa",
    "Cima",
    "Tormes",
    "Mistral",
    "Lumen",
]
_COMPANY_END = [
    "Logistics",
    "Foods",
    "Textiles",
    "Energy",
    "Trading",
    "Components",
    "Packaging",
    "Systems",
    "Retail",
    "Machinery",
    "Chemicals",
    "Services",
]
_DIAL = {"FR": 33, "ES": 34, "DE": 49}
_COMPANY_FORM = {"FR": "SARL", "ES": "S.L.", "DE": "GmbH"}
_CITIES = {
    "FR": [("Lyon", "69001"), ("Nantes", "44000"), ("Lille", "59000"), ("Toulouse", "31000")],
    "ES": [("Madrid", "28001"), ("Valencia", "46001"), ("Sevilla", "41001"), ("Bilbao", "48001")],
    "DE": [("Hamburg", "20095"), ("Köln", "50667"), ("Stuttgart", "70173"), ("Leipzig", "04109")],
}
_PRODUCTS = [  # (name, unit id, kg weight or None, base price, product type 0=goods 1=service)
    ("Steel bolt box", UNIT_PIECE, Decimal("2.4"), Decimal("18.50"), 0),
    ("Copper cable roll", UNIT_PIECE, Decimal("5.1"), Decimal("64.00"), 0),
    ("Industrial lubricant", UNIT_LITER, None, Decimal("9.80"), 0),
    ("Flour, bulk", UNIT_KG, None, Decimal("0.95"), 0),
    ("Olive oil, bulk", UNIT_LITER, None, Decimal("5.40"), 0),
    ("Cotton fabric", UNIT_KG, None, Decimal("7.20"), 0),
    ("Cardboard pallet", UNIT_PIECE, Decimal("12.0"), Decimal("11.00"), 0),
    ("Pump spare part", UNIT_PIECE, Decimal("0.8"), Decimal("42.00"), 0),
    ("Maintenance visit", UNIT_HOUR, None, Decimal("75.00"), 1),
    ("Installation service", UNIT_HOUR, None, Decimal("90.00"), 1),
    ("Consulting hour", UNIT_HOUR, None, Decimal("120.00"), 1),
    ("Training day", UNIT_PIECE, None, Decimal("450.00"), 1),
]
_VAT_RATES = [Decimal("21.0"), Decimal("20.0"), Decimal("10.0"), Decimal("19.0")]


@dataclass(frozen=True)
class GeneratorConfig:
    seed: int = 42
    customers: int = 300
    products: int = 48
    invoices: int = 1500
    start: date = date(2025, 1, 1)
    end: date = date(2026, 11, 30)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


# ---- IBAN -------------------------------------------------------------------------
_IBAN_LENGTH = {"FR": 27, "ES": 24, "DE": 22}


def iban_check_digits(country: str, bban: str) -> str:
    """ISO 13616 check digits (mod 97) for a country code and a basic account number."""
    digits = "".join(str(int(c, 36)) for c in bban + country + "00")
    return f"{98 - int(digits) % 97:02d}"


def is_valid_iban(iban: str) -> bool:
    compact = iban.replace(" ", "").upper()
    if len(compact) < 15 or not compact.isalnum():
        return False
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def make_iban(country: str, rng: random.Random) -> str:
    bban_length = _IBAN_LENGTH[country] - 4
    bban = "".join(rng.choice("0123456789") for _ in range(bban_length))
    iban = f"{country}{iban_check_digits(country, bban)}{bban}"
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


# ---- generation -------------------------------------------------------------------
def _digits(rng: random.Random, n: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(n))


def generate(cfg: GeneratorConfig = GeneratorConfig()) -> dict[str, list[dict]]:
    """Build all rows in memory. Pure function: no database, no clock, no global state."""
    rng = random.Random(cfg.seed)
    span_days = (cfg.end - cfg.start).days
    rows: dict[str, list[dict]] = {t: [] for t in TABLES}

    # third parties and their bank accounts
    names: set[str] = set()
    for i in range(cfg.customers):
        sid = ID_BASE + i
        country = rng.choice(list(COUNTRIES))
        while True:  # unique names: duplicates are a planted defect, never a generated one
            name = (
                f"{rng.choice(_COMPANY_START)} {rng.choice(_COMPANY_END)} {_COMPANY_FORM[country]}"
            )
            if name not in names:
                names.add(name)
                break
        city, zip_code = rng.choice(_CITIES[country])
        slug = name.lower().replace(" ", "-").replace(".", "")
        rows["llx_societe"].append(
            {
                "rowid": sid,
                "nom": name,
                "code_client": f"CU{i + 1:05d}",
                "client": 1,
                "fournisseur": 1 if rng.random() < 0.15 else 0,
                "address": f"{rng.randint(1, 150)} Main Street",
                "zip": zip_code,
                "town": city,
                "fk_pays": COUNTRIES[country],
                "email": f"contact@{slug}.example.com",
                "phone": f"+{_DIAL[country]} {_digits(rng, 9)}",
                "siret": _digits(rng, 14),
                "tva_intra": f"{country}{_digits(rng, 9)}",
                "status": 1,
                "datec": datetime.combine(cfg.start, datetime.min.time()),
            }
        )
        rows["llx_societe_rib"].append(
            {
                "rowid": ID_BASE + i,
                "fk_soc": sid,
                "type": "ban",
                "label": f"{name} main account",
                "iban_prefix": make_iban(country, rng),
                "bic": f"BANK{country}{_digits(rng, 2)}XXX",
                "default_rib": 1,
                "datec": datetime.combine(cfg.start, datetime.min.time()),
            }
        )

    # products and services (the catalogue repeats with numbered variants)
    for i in range(cfg.products):
        name, unit, weight, price, ptype = _PRODUCTS[i % len(_PRODUCTS)]
        variant = i // len(_PRODUCTS) + 1
        factor = Decimal(str(1 + 0.07 * (variant - 1)))
        rows["llx_product"].append(
            {
                "rowid": ID_BASE + i,
                "ref": f"PRD{i + 1:04d}",
                "label": f"{name} v{variant}",
                "price": _money(price * factor),
                "price_base_type": "HT",
                "tva_tx": rng.choice(_VAT_RATES),
                "fk_product_type": ptype,
                "fk_unit": unit,
                "weight": weight,
                "weight_units": 0 if weight is not None else None,
                "tosell": 1,
                "tobuy": 1,
                "datec": datetime.combine(cfg.start, datetime.min.time()),
            }
        )
    products = rows["llx_product"]

    # invoices, lines and payments
    line_id = ID_BASE
    pay_id = ID_BASE
    link_id = ID_BASE
    counters: dict[str, int] = {}
    for i in range(cfg.invoices):
        fid = ID_BASE + i
        customer = rows["llx_societe"][rng.randrange(cfg.customers)]
        day = cfg.start + timedelta(days=rng.randint(0, span_days))
        month_key = day.strftime("%y%m")
        counters[month_key] = counters.get(month_key, 0) + 1
        vat = rng.choice(_VAT_RATES)

        total_ht = Decimal(0)
        total_tva = Decimal(0)
        for rank in range(1, rng.randint(1, 4) + 1):
            product = rng.choice(products)
            qty = Decimal(rng.randint(1, 20))
            unit_price = product["price"]
            line_ht = _money(qty * unit_price)
            line_tva = _money(line_ht * vat / 100)
            rows["llx_facturedet"].append(
                {
                    "rowid": line_id,
                    "fk_facture": fid,
                    "fk_product": product["rowid"],
                    "label": product["label"],
                    "qty": qty,
                    "subprice": unit_price,
                    "tva_tx": vat,
                    "total_ht": line_ht,
                    "total_tva": line_tva,
                    "total_ttc": line_ht + line_tva,
                    "product_type": product["fk_product_type"],
                    "fk_unit": product["fk_unit"],
                    "rang": rank,
                }
            )
            line_id += 1
            total_ht += line_ht
            total_tva += line_tva
        total_ttc = total_ht + total_tva

        # 70% paid in full, 15% partly paid, 15% unpaid
        roll = rng.random()
        pay_ttc = (
            [total_ttc]
            if roll < 0.70
            else ([_money(total_ttc * Decimal("0.4"))] if roll < 0.85 else [])
        )
        if roll < 0.70 and total_ttc > Decimal(200) and rng.random() < 0.3:  # two instalments
            first = _money(total_ttc / 2)
            pay_ttc = [first, total_ttc - first]
        paid = sum(pay_ttc, Decimal(0))
        fully_paid = paid == total_ttc
        rows["llx_facture"].append(
            {
                "rowid": fid,
                "ref": f"INV{month_key}-{counters[month_key]:04d}",
                "fk_soc": customer["rowid"],
                "datef": day,
                "datec": datetime.combine(day, datetime.min.time()),
                "date_lim_reglement": day + timedelta(days=30),
                "total_ht": total_ht,
                "total_tva": total_tva,
                "total_ttc": total_ttc,
                "fk_statut": 2 if fully_paid else 1,
                "paye": 1 if fully_paid else 0,
                "type": 0,
                "fk_currency": "EUR",
            }
        )
        for amount in pay_ttc:
            pay_day = day + timedelta(days=rng.randint(1, 45))
            rows["llx_paiement"].append(
                {
                    "rowid": pay_id,
                    "ref": f"PMT{pay_day.strftime('%y%m')}-{pay_id - ID_BASE + 1:05d}",
                    "datec": datetime.combine(pay_day, datetime.min.time()),
                    "datep": datetime.combine(pay_day, datetime.min.time()),
                    "amount": amount,
                    "fk_paiement": rng.choice([PAY_TRANSFER, PAY_CARD, PAY_CHEQUE]),
                    "statut": 0,
                }
            )
            rows["llx_paiement_facture"].append(
                {
                    "rowid": link_id,
                    "fk_paiement": pay_id,
                    "fk_facture": fid,
                    "amount": amount,
                }
            )
            pay_id += 1
            link_id += 1
    return rows


# ---- database ---------------------------------------------------------------------
def database_url() -> str:
    """Connection URL from the same variables as ``.env.example`` (demo defaults)."""
    env = os.environ.get
    return (
        f"mysql+pymysql://{env('DOLIBARR_DB_USER', 'dolibarr')}:"
        f"{env('DOLIBARR_DB_PASSWORD', 'change-me')}@{env('DOLIBARR_DB_HOST', '127.0.0.1')}:"
        f"{env('DOLIBARR_DB_PORT', '3306')}/{env('DOLIBARR_DB_NAME', 'dolibarr')}"
    )


def load(rows: dict[str, list[dict]], url: str | None = None) -> None:
    """Replace the previously generated rows (ids >= ID_BASE) with ``rows`` in one transaction."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url or database_url())
    with engine.begin() as conn:
        for table in reversed(TABLES):
            conn.execute(text(f"DELETE FROM {table} WHERE rowid >= :base"), {"base": ID_BASE})
        for table in TABLES:
            batch = rows[table]
            if not batch:
                continue
            cols = list(batch[0])
            sql = (
                f"INSERT INTO {table} ({', '.join(cols)}) "
                f"VALUES ({', '.join(':' + c for c in cols)})"
            )
            conn.execute(text(sql), batch)


def run(cfg: GeneratorConfig, dry_run: bool = False) -> dict[str, list[dict]]:
    """Generate, print a row count per table and (unless ``dry_run``) load into the database."""
    rows = generate(cfg)
    for table in TABLES:
        print(f"{table:24s} {len(rows[table]):6d} rows")
    if dry_run:
        print("Dry run: nothing was written.")
    else:
        load(rows)
        print("Loaded into the database.")
    return rows


def main(argv: list[str] | None = None) -> None:
    """Kept so ``python -m erp_migration_validator.generator`` still works."""
    from erp_migration_validator.cli import main as cli_main

    cli_main(["generate", *(argv if argv is not None else sys.argv[1:])])


if __name__ == "__main__":
    main()
