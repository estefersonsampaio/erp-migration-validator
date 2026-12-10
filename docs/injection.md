# The defect injector: breaking things on purpose, with a receipt

`uv run erpval inject` breaks a small, known set of rows in the PostgreSQL target (and in the sales staging tables) and writes a **manifest**: a
file that lists every change. Later, the validator has to find exactly what the manifest says.

```bash
uv run erpval migrate     # 1. a clean, faithful copy
uv run erpval extract     # 2. a clean copy of the sales API (the second source)
uv run erpval inject      # 3. plant 37 defects (25 + 12), write output/manifest.json
```

Run `erpval migrate` and `erpval extract` again at any time to get clean copies back.

## The five defect types

| Type | What is planted (5 of each by default) | Where |
|---|---|---|
| `duplicate_customer` | a second customer with the same name and business id | new row in `third_party` |
| `orphan_key` | a key that points to a row that does not exist | `invoice_line.product_id`, `bank_account.third_party_id`, `invoice.third_party_id` |
| `swapped_unit` | a unit of measure changed | `product.weight_unit` (kg to g), `invoice_line.unit_id` (another unit) |
| `invalid_iban` | an IBAN with wrong check digits | `bank_account.iban` |
| `null_required` | a required field left empty | `third_party.name`, `invoice.ref`, `invoice.invoice_date` |

Options: `--duplicates N --orphans N --swapped-units N --invalid-ibans N --nulls N --seed N --manifest PATH`.

## Four more types, planted in the sales data

When two systems are compared, new kinds of error appear that no single database shows. After `erpval extract` copies the sales API into the staging tables, `erpval inject` plants 3 of each of these (`--sales-defects` changes the number, 0 plants none):

| Type | What is wrong | How the validator sees it |
|---|---|---|
| `order_total_mismatch` | A sales order's total differs from its ERP invoice. | `sales-order-total-matches-invoice` |
| `order_without_invoice` | A sales order points to an invoice that does not exist. | `sales-order-has-invoice` |
| `customer_unknown_to_erp` | A sales customer has a tax id that no ERP customer has. | `sales-customer-known-to-erp` |
| `customer_duplicated_in_sales` | The same company appears twice in the sales system. | `sales-customer-unique` |

They are written in the same manifest (so a full run plants 25 + 12 = 37 defects), with their own random stream: the 25 migration defects are the same with or without them. Planting needs a clean copy of the sales data; if the staging tables already hold planted defects, `inject` asks you to run `erpval extract` again.

## Rules that keep the result honest

- **Only generated rows are touched** (ids from 10,000), never Dolibarr's own demo rows.
- **One defect per row**, so every finding maps to exactly one line of the manifest.
- **Same seed, same defects.** The manifest file is identical byte for byte.
- **All or nothing.** The changes and the manifest are written in one transaction.
- **No double injection.** A target that already has defects refuses a second run until you migrate again.

## The manifest

`output/manifest.json` (ignored by git) holds the seed, the row counts before planting, the **baseline photo** (what the validator already found on the clean copy), how many defects of
each type, and one entry per defect:

```json
{ "id": "D007", "type": "orphan_key", "table": "invoice_line", "row_id": 12345,
  "column": "product_id", "before": 10021, "after": 9000001, "related_id": null }
```

## How it is checked

An integration test compares every row of every table in source and target. The only differences must be the
ones in the manifest, no more and no fewer. Other tests cover the planning logic, the repeatability, the refusal of
a second run and a forced failure halfway (nothing is kept, no manifest is written).

> **Resumen (ES):** `erpval inject` rompe a propósito 37 filas conocidas (25 en el destino, 5 de cada tipo, y 12 en los datos de ventas, 3 de cada tipo) y escribe un manifiesto con cada cambio. Solo toca datos generados, una fila recibe como máximo un defecto, la misma semilla da el mismo resultado y todo ocurre en una transacción. Un test comprueba que las únicas diferencias entre origen y destino son las del manifiesto.
