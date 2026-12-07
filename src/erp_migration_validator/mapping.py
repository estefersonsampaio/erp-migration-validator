"""Where each source column goes: Dolibarr (MariaDB) table and column -> PostgreSQL.

This is the single source of truth. The target schema is built from it, the migrator (next
step) reads it to copy the data, and the validator uses it to compare source and target.

Type notes (MariaDB -> PostgreSQL):
  int(11)/tinyint/smallint -> INTEGER/SMALLINT    varchar(n) -> VARCHAR(n)
  datetime -> TIMESTAMP     date -> DATE
  double(24,8) money      -> NUMERIC (exact decimals; the source stores floating point)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    source: str  # column in the Dolibarr table
    target: str  # column in PostgreSQL
    type: str  # PostgreSQL type, as written in SQL


@dataclass(frozen=True)
class TableMap:
    source: str  # Dolibarr table (llx_...)
    target: str  # PostgreSQL table
    columns: tuple[Column, ...]

    @property
    def key(self) -> str:
        return "id"


C = Column

TABLES: tuple[TableMap, ...] = (
    TableMap(
        "llx_c_units",
        "unit",
        (
            C("rowid", "id", "INTEGER"),
            C("code", "code", "VARCHAR(3)"),
            C("short_label", "label", "VARCHAR(5)"),
            C("unit_type", "unit_type", "VARCHAR(10)"),
        ),
    ),
    TableMap(
        "llx_societe",
        "third_party",
        (
            C("rowid", "id", "INTEGER"),
            C("nom", "name", "VARCHAR(128)"),
            C("client", "is_customer", "SMALLINT"),
            C("fournisseur", "is_supplier", "SMALLINT"),
            C("address", "address", "VARCHAR(255)"),
            C("zip", "postal_code", "VARCHAR(25)"),
            C("town", "city", "VARCHAR(50)"),
            C("fk_pays", "country_id", "INTEGER"),
            C("email", "email", "VARCHAR(128)"),
            C("phone", "phone", "VARCHAR(30)"),
            C("siret", "business_id", "VARCHAR(128)"),
            C("tva_intra", "vat_number", "VARCHAR(20)"),
            C("datec", "created_at", "TIMESTAMP"),
        ),
    ),
    TableMap(
        "llx_societe_rib",
        "bank_account",
        (
            C("rowid", "id", "INTEGER"),
            C("fk_soc", "third_party_id", "INTEGER"),
            C("label", "label", "VARCHAR(200)"),
            C("iban_prefix", "iban", "VARCHAR(100)"),
            C("bic", "bic", "VARCHAR(20)"),
        ),
    ),
    TableMap(
        "llx_product",
        "product",
        (
            C("rowid", "id", "INTEGER"),
            C("ref", "ref", "VARCHAR(128)"),
            C("label", "label", "VARCHAR(255)"),
            C("price", "price", "NUMERIC(24,8)"),
            C("tva_tx", "vat_rate", "NUMERIC(6,3)"),
            C("fk_product_type", "product_type", "SMALLINT"),
            C("fk_unit", "unit_id", "INTEGER"),
            C("weight", "weight", "NUMERIC(12,3)"),
            C("weight_units", "weight_unit", "SMALLINT"),
        ),
    ),
    TableMap(
        "llx_facture",
        "invoice",
        (
            C("rowid", "id", "INTEGER"),
            C("ref", "ref", "VARCHAR(30)"),
            C("fk_soc", "third_party_id", "INTEGER"),
            C("datef", "invoice_date", "DATE"),
            C("total_ht", "total_net", "NUMERIC(14,2)"),
            C("total_tva", "total_vat", "NUMERIC(14,2)"),
            C("total_ttc", "total_gross", "NUMERIC(14,2)"),
            C("fk_statut", "status", "SMALLINT"),
            C("paye", "is_paid", "SMALLINT"),
        ),
    ),
    TableMap(
        "llx_facturedet",
        "invoice_line",
        (
            C("rowid", "id", "INTEGER"),
            C("fk_facture", "invoice_id", "INTEGER"),
            C("fk_product", "product_id", "INTEGER"),
            C("qty", "quantity", "NUMERIC(12,4)"),
            C("subprice", "unit_price", "NUMERIC(24,8)"),
            C("total_ht", "total_net", "NUMERIC(14,2)"),
            C("total_tva", "total_vat", "NUMERIC(14,2)"),
            C("total_ttc", "total_gross", "NUMERIC(14,2)"),
            C("fk_unit", "unit_id", "INTEGER"),
        ),
    ),
    TableMap(
        "llx_paiement",
        "payment",
        (
            C("rowid", "id", "INTEGER"),
            C("ref", "ref", "VARCHAR(30)"),
            C("datep", "paid_at", "TIMESTAMP"),
            C("amount", "amount", "NUMERIC(14,2)"),
        ),
    ),
    TableMap(
        "llx_paiement_facture",
        "payment_invoice",
        (
            C("rowid", "id", "INTEGER"),
            C("fk_paiement", "payment_id", "INTEGER"),
            C("fk_facture", "invoice_id", "INTEGER"),
            C("amount", "amount", "NUMERIC(14,2)"),
        ),
    ),
)

# Links that are real foreign keys in a well-built schema. The target does NOT enforce them
# (see target_schema.py); the validator checks them.
LINKS: tuple[tuple[str, str, str], ...] = (
    ("bank_account", "third_party_id", "third_party"),
    ("invoice", "third_party_id", "third_party"),
    ("invoice_line", "invoice_id", "invoice"),
    ("invoice_line", "product_id", "product"),
    ("invoice_line", "unit_id", "unit"),
    ("product", "unit_id", "unit"),
    ("payment_invoice", "payment_id", "payment"),
    ("payment_invoice", "invoice_id", "invoice"),
)

BY_SOURCE = {t.source: t for t in TABLES}
BY_TARGET = {t.target: t for t in TABLES}
