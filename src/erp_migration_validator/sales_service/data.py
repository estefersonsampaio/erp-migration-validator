"""The sales system's data: customers and orders, derived from the ERP generator.

Same seed, same data. The sales system is a *different system* with its own ids and field names,
but it describes the same business:

  * every sales customer is an ERP customer (matched by ``tax_id``, the ERP's ``siret``);
  * every sales order has the ERP invoice it became (``invoice_ref``), with the same total.

That agreement is what the cross-source rules of the validator check later. The data is clean:
any disagreement the validator finds in the end was planted or introduced on the way.
"""

from __future__ import annotations

from dataclasses import dataclass

from erp_migration_validator import generator


@dataclass(frozen=True)
class SalesData:
    customers: list[dict]
    orders: list[dict]


def build(cfg: generator.GeneratorConfig | None = None) -> SalesData:
    """Customers and orders for the ERP data that ``generator.generate(cfg)`` would load."""
    erp = generator.generate(cfg or generator.GeneratorConfig())
    customers, sales_id = [], {}
    for n, row in enumerate(erp["llx_societe"], 1):
        sales_id[row["rowid"]] = n
        customers.append(
            {
                "id": n,
                "name": row["nom"],
                "tax_id": row["siret"],
                "email": row["email"],
                "country": row["tva_intra"][:2],
                "created_at": row["datec"].date().isoformat(),
            }
        )
    orders = []
    for n, invoice in enumerate(erp["llx_facture"], 1):
        orders.append(
            {
                "id": n,
                "customer_id": sales_id[invoice["fk_soc"]],
                "order_date": invoice["datef"].isoformat(),
                "total": str(invoice["total_ttc"]),
                "currency": invoice["fk_currency"],
                "status": "paid" if invoice["paye"] else "open",
                "invoice_ref": invoice["ref"],
            }
        )
    return SalesData(customers, orders)
