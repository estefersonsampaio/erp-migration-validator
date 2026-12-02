"""Run against the real Dolibarr database (docker compose up -d). Skipped by default.

uv run erpval generate
uv run pytest -m integration
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from erp_migration_validator.generator import ID_BASE, GeneratorConfig, database_url

pytestmark = pytest.mark.integration

CHECKS = {
    "invoice without customer": "select count(*) from llx_facture f left join llx_societe s "
    "on s.rowid=f.fk_soc where s.rowid is null",
    "line without invoice": "select count(*) from llx_facturedet d left join llx_facture f "
    "on f.rowid=d.fk_facture where f.rowid is null",
    "line with missing product": "select count(*) from llx_facturedet d left join llx_product p "
    "on p.rowid=d.fk_product where d.fk_product is not null and p.rowid is null",
    "payment link without invoice": "select count(*) from llx_paiement_facture x left join "
    "llx_facture f on f.rowid=x.fk_facture where f.rowid is null",
    "payment link without payment": "select count(*) from llx_paiement_facture x left join "
    "llx_paiement p on p.rowid=x.fk_paiement where p.rowid is null",
    "bank account without customer": "select count(*) from llx_societe_rib r left join "
    "llx_societe s on s.rowid=r.fk_soc where s.rowid is null",
    "invoice total differs from its lines": "select count(*) from llx_facture f where "
    "abs(f.total_ht-(select coalesce(sum(total_ht),0) from llx_facturedet d "
    "where d.fk_facture=f.rowid))>0.005",
    "overpaid invoice": "select count(*) from llx_facture f where (select coalesce(sum(amount),0) "
    "from llx_paiement_facture x where x.fk_facture=f.rowid)>f.total_ttc+0.005",
}


@pytest.fixture(scope="module")
def conn():
    engine = create_engine(database_url())
    try:
        connection = engine.connect()
    except OperationalError as error:  # database not running: nothing to test
        pytest.skip(f"Dolibarr database not reachable: {error}")
    with connection:
        yield connection


def test_generated_row_counts(conn):
    cfg = GeneratorConfig()
    count = lambda table: conn.execute(
        text(f"select count(*) from {table} where rowid >= :b"), {"b": ID_BASE}
    ).scalar()
    assert count("llx_societe") == cfg.customers
    assert count("llx_product") == cfg.products
    assert count("llx_facture") == cfg.invoices


@pytest.mark.parametrize("name", CHECKS)
def test_generated_data_has_no_integrity_problems(conn, name):
    assert conn.execute(text(CHECKS[name])).scalar() == 0
