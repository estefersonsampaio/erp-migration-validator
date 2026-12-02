# Source schema: what we migrate and what we leave out

Dolibarr 24.0.4 on MariaDB 11.8 creates **444 tables**. A real ERP is big on purpose: most tables are menus, permissions, accounting charts and settings that have nothing to do with a data migration. This project migrates a small, meaningful slice: **invoicing and finance**.

## In scope: 8 tables

| Table | What it holds | Demo rows | Columns |
|---|---|---:|---:|
| `llx_societe` | Third parties: customers and suppliers | 27 | 101 |
| `llx_societe_rib` | Bank accounts of third parties (IBAN) | 8 | 52 |
| `llx_product` | Products and services | 22 | 86 |
| `llx_facture` | Invoice headers | 6 | 74 |
| `llx_facturedet` | Invoice lines | 9 | 51 |
| `llx_paiement` | Payments received | 6 | 20 |
| `llx_paiement_facture` | Which payment pays which invoice | 6 | 7 |
| `llx_c_units` | Units of measure (kg, h, piece...) | 37 | 8 |

Dolibarr table names start with `llx_`. Only a handful of columns matter for the migration; the rest are optional fields, and the migration copies the ones listed in the [column scope](#column-scope).

## How the tables connect

```
llx_societe  1 ──< N  llx_facture  1 ──< N  llx_facturedet >── N 1  llx_product
     │                    │                                           │
     │ 1                  │ 1                                         └─ llx_c_units
     N                    N
llx_societe_rib      llx_paiement_facture  N ──1  llx_paiement
```

Read it as: one customer has many invoices; one invoice has many lines; each line may point to a product; one payment can be split across invoices (and one invoice can be paid in parts) through `llx_paiement_facture`.

**Important:** the database declares only some of these links as real foreign keys (for example `facture.fk_soc`, `facturedet.fk_facture` and the two links of `paiement_facture`). Others, like `facturedet.fk_product` and `societe_rib.fk_soc`, are plain numbers that the application is trusted to keep valid. That is exactly the kind of link that breaks silently in a migration, so the validator checks all of them.

## Column scope

| Table | Columns migrated |
|---|---|
| `llx_societe` | `rowid`, `nom`, `client`, `fournisseur`, `address`, `zip`, `town`, `fk_pays`, `email`, `phone`, `siret`, `tva_intra`, `datec` |
| `llx_societe_rib` | `rowid`, `fk_soc`, `label`, `iban_prefix` (the IBAN), `bic` |
| `llx_product` | `rowid`, `ref`, `label`, `price`, `tva_tx`, `fk_product_type`, `fk_unit`, `weight`, `weight_units` |
| `llx_facture` | `rowid`, `ref`, `fk_soc`, `datef`, `total_ht`, `total_tva`, `total_ttc`, `fk_statut`, `paye` |
| `llx_facturedet` | `rowid`, `fk_facture`, `fk_product`, `qty`, `subprice`, `total_ht`, `total_tva`, `total_ttc`, `fk_unit` |
| `llx_paiement` | `rowid`, `ref`, `datep`, `amount` |
| `llx_paiement_facture` | `rowid`, `fk_paiement`, `fk_facture`, `amount` |
| `llx_c_units` | `rowid`, `code`, `short_label`, `unit_type` |

## Out of scope (and why)

Accounting charts and entries, bank reconciliation, stock, orders and proposals, projects, users and permissions, menus, mail templates, logs. They are either configuration or other business areas. Leaving them out keeps the project small enough to explain and to finish; the same method would extend to them.

## Where each planted defect lands

| Defect | Where it is planted | How the validator should see it |
|---|---|---|
| Duplicated customer | a second row in `societe` with the same `nom` and `siret` | duplicate rule on the business key |
| Orphan key | `facturedet.fk_product` or `societe_rib.fk_soc` (the links with no real foreign key), or `facture.fk_soc` in the target, pointing to a row that does not exist | referential integrity rule |
| Swapped unit | `product.weight_units` or `facturedet.fk_unit` changed (kg to g) | checksum and value-distribution rule |
| Invalid IBAN | `societe_rib.iban_prefix` with a broken check digit | format and checksum rule on the IBAN |
| Null in a required field | `societe.nom`, `facture.ref` or `facture.datef` emptied | not-null rule |

## What the demo data already looks like (baseline)

Before planting anything we measured the original data:

- **Clean on integrity:** no invoices without a customer, no lines without an invoice, no payments without an invoice, and every invoice total equals the sum of its lines (`total_ttc = total_ht + total_tva`).
- **Not perfect on its own:** 15 of 27 third parties have no email, and some demo IBANs are already invalid (one is literally `aaa`).
- Invoices total 146.70 and payments total 121.90, because one invoice is unpaid and another only partly paid. That difference is normal business, not an error.

This matters for the rule *detected = planted*. The validator will also report the demo's own quirks, so each run takes a **baseline snapshot** first and the manifest only counts what the injector planted on top of it.

## Reproduce these numbers

```bash
docker compose -f compose/docker-compose.yml exec dolibarr-db \
  mariadb -udolibarr -pchange-me dolibarr -e "select count(*) from llx_societe"
```

> **Resumen (ES):** de las 444 tablas de Dolibarr migramos 8 (terceros, cuentas bancarias, productos, facturas, líneas, pagos y unidades). Varios vínculos entre ellas no son claves foráneas reales en la base de datos, por eso el validador los comprueba. Los datos de demostración ya traen rarezas (emails vacíos, algún IBAN inválido), así que cada ejecución toma primero una foto de partida y el manifiesto solo cuenta lo que el inyector planta.
