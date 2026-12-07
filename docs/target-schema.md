# Target schema: where the migrated data lands (PostgreSQL)

The migration copies 8 Dolibarr tables (MariaDB) into PostgreSQL. This page shows **where every
column goes** and **why the target is built the way it is**. It is generated from
[`mapping.py`](../src/erp_migration_validator/mapping.py), which is the single source of truth: the
target tables, the migrator and the validator all read it, so they cannot drift apart.

## A landing zone, on purpose

The target declares **only the primary key** (`id`). It has **no foreign keys, no NOT NULL and no
unique constraints** besides that.

That looks sloppy, and it is a deliberate choice. A strict database would refuse a customer with a
missing name or an invoice that points to a customer that does not exist, so those errors could never
reach the target, and there would be nothing for the defect injector to plant or for the validator to
find. Real migrations often load into a permissive staging area first for the same reason. Here, finding
the problems is the **validator's** job, not the database's.

The links that a well-built schema would enforce are listed at the end. The validator checks every one.

## Rename and type rules

- Names go from Dolibarr's French abbreviations to plain English (`fk_soc` becomes `third_party_id`).
- `int`, `tinyint`, `smallint` become `INTEGER` or `SMALLINT`. `varchar(n)` stays `VARCHAR(n)`.
- `datetime` becomes `TIMESTAMP`, `date` becomes `DATE`.
- Money and quantities were floating point (`double`) in the source. They become **`NUMERIC`**, which is exact:
  totals use 2 decimals, unit prices keep 8 (the source has prices like 1.08333).
- No text may be cut: a test compares every `VARCHAR` in the target with the real length in Dolibarr and fails if
  the target is smaller.

## Column by column


### `llx_c_units` becomes `erp.unit`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `code` | `code` | `VARCHAR(3)` |
| `short_label` | `label` | `VARCHAR(5)` |
| `unit_type` | `unit_type` | `VARCHAR(10)` |

### `llx_societe` becomes `erp.third_party`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `nom` | `name` | `VARCHAR(128)` |
| `client` | `is_customer` | `SMALLINT` |
| `fournisseur` | `is_supplier` | `SMALLINT` |
| `address` | `address` | `VARCHAR(255)` |
| `zip` | `postal_code` | `VARCHAR(25)` |
| `town` | `city` | `VARCHAR(50)` |
| `fk_pays` | `country_id` | `INTEGER` |
| `email` | `email` | `VARCHAR(128)` |
| `phone` | `phone` | `VARCHAR(30)` |
| `siret` | `business_id` | `VARCHAR(128)` |
| `tva_intra` | `vat_number` | `VARCHAR(20)` |
| `datec` | `created_at` | `TIMESTAMP` |

### `llx_societe_rib` becomes `erp.bank_account`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `fk_soc` | `third_party_id` | `INTEGER` |
| `label` | `label` | `VARCHAR(200)` |
| `iban_prefix` | `iban` | `VARCHAR(100)` |
| `bic` | `bic` | `VARCHAR(20)` |

### `llx_product` becomes `erp.product`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `ref` | `ref` | `VARCHAR(128)` |
| `label` | `label` | `VARCHAR(255)` |
| `price` | `price` | `NUMERIC(24,8)` |
| `tva_tx` | `vat_rate` | `NUMERIC(6,3)` |
| `fk_product_type` | `product_type` | `SMALLINT` |
| `fk_unit` | `unit_id` | `INTEGER` |
| `weight` | `weight` | `NUMERIC(12,3)` |
| `weight_units` | `weight_unit` | `SMALLINT` |

### `llx_facture` becomes `erp.invoice`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `ref` | `ref` | `VARCHAR(30)` |
| `fk_soc` | `third_party_id` | `INTEGER` |
| `datef` | `invoice_date` | `DATE` |
| `total_ht` | `total_net` | `NUMERIC(14,2)` |
| `total_tva` | `total_vat` | `NUMERIC(14,2)` |
| `total_ttc` | `total_gross` | `NUMERIC(14,2)` |
| `fk_statut` | `status` | `SMALLINT` |
| `paye` | `is_paid` | `SMALLINT` |

### `llx_facturedet` becomes `erp.invoice_line`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `fk_facture` | `invoice_id` | `INTEGER` |
| `fk_product` | `product_id` | `INTEGER` |
| `qty` | `quantity` | `NUMERIC(12,4)` |
| `subprice` | `unit_price` | `NUMERIC(24,8)` |
| `total_ht` | `total_net` | `NUMERIC(14,2)` |
| `total_tva` | `total_vat` | `NUMERIC(14,2)` |
| `total_ttc` | `total_gross` | `NUMERIC(14,2)` |
| `fk_unit` | `unit_id` | `INTEGER` |

### `llx_paiement` becomes `erp.payment`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `ref` | `ref` | `VARCHAR(30)` |
| `datep` | `paid_at` | `TIMESTAMP` |
| `amount` | `amount` | `NUMERIC(14,2)` |

### `llx_paiement_facture` becomes `erp.payment_invoice`

| Dolibarr column | PostgreSQL column | Type |
|---|---|---|
| `rowid` | `id` | `INTEGER` |
| `fk_paiement` | `payment_id` | `INTEGER` |
| `fk_facture` | `invoice_id` | `INTEGER` |
| `amount` | `amount` | `NUMERIC(14,2)` |

## Links the validator checks (not enforced by the database)

| Child | Column | Parent |
|---|---|---|
| `bank_account` | `third_party_id` | `third_party` |
| `invoice` | `third_party_id` | `third_party` |
| `invoice_line` | `invoice_id` | `invoice` |
| `invoice_line` | `product_id` | `product` |
| `invoice_line` | `unit_id` | `unit` |
| `product` | `unit_id` | `unit` |
| `payment_invoice` | `payment_id` | `payment` |
| `payment_invoice` | `invoice_id` | `invoice` |

## Try it

With the databases from the [quick start](../README.md) running:

```bash
uv run erpval create-target          # create the empty tables
uv run erpval create-target --reset  # drop and recreate them
```

PostgreSQL listens on `localhost:5432`, database `target`, user `target`, password `change-me` (demo values).

> **Resumen (ES):** el destino es una «zona de aterrizaje»: solo clave primaria, sin claves foráneas ni NOT NULL, a propósito, para que los errores plantados lleguen al destino y el validador los encuentre. El mapeo columna a columna sale de un único archivo (`mapping.py`); el dinero pasa de `double` a `NUMERIC`.
