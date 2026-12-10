"""Needs the MariaDB and the sales API from compose/docker-compose.yml (`pytest -m integration`).

The real service, with its real limit and its real server errors, against the real MySQL.
"""

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from erp_migration_validator import extractor
from erp_migration_validator.generator import database_url

pytestmark = pytest.mark.integration
URL, TOKEN = "http://127.0.0.1:8000", "demo-token"


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(database_url())
    try:
        engine.connect().close()
        httpx.get(f"{URL}/health", timeout=3).raise_for_status()
    except (OperationalError, httpx.HTTPError) as error:
        pytest.skip(f"MariaDB or the sales API is not reachable: {error}")
    return engine


def test_extract_twice_gives_the_same_complete_copy(engine):
    first = extractor.extract(URL, TOKEN, engine)
    with engine.connect() as conn:
        a = conn.execute(text(f"SELECT * FROM {extractor.ORDERS} ORDER BY id")).all()
    second = extractor.extract(URL, TOKEN, engine)
    with engine.connect() as conn:
        b = conn.execute(text(f"SELECT * FROM {extractor.ORDERS} ORDER BY id")).all()
        customers = conn.execute(text(f"SELECT COUNT(*) FROM {extractor.CUSTOMERS}")).scalar_one()
    assert (first.customers, first.orders) == (second.customers, second.orders) == (300, 1500)
    assert a == b and customers == 300
