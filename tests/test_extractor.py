"""The extractor: retries, no retries when they cannot help, completeness and idempotence."""

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from erp_migration_validator import extractor
from erp_migration_validator.extractor import ExtractionError, SalesClient
from erp_migration_validator.sales_service.app import Settings, create_app

TOKEN = "demo-token"


def scripted(*answers):
    """An HTTP client that gives the scripted answers in order (an exception is raised)."""
    queue = list(answers)

    def handler(request):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.Client(base_url="http://x", transport=httpx.MockTransport(handler))


def ok(items=(), total=None, pages=1):
    body = {
        "items": list(items),
        "page": 1,
        "page_size": 50,
        "total": total or len(items),
        "pages": pages,
    }
    return httpx.Response(200, json=body)


def client_for(http, waits=None, **kwargs):
    return SalesClient(http, TOKEN, sleep=(waits if waits is not None else []).append, **kwargs)


def test_a_server_error_is_retried_with_growing_pauses():
    waits = []
    client = client_for(scripted(httpx.Response(500), httpx.Response(503), ok([{"id": 1}])), waits)
    assert client.get("/orders")["items"] == [{"id": 1}]
    assert waits == [0.5, 1.0]
    assert (client.stats.requests, client.stats.server_errors) == (3, 2)


def test_too_many_requests_waits_as_long_as_retry_after_says():
    waits = []
    limited = httpx.Response(429, headers={"Retry-After": "3"})
    client = client_for(scripted(limited, ok()), waits)
    client.get("/orders")
    assert waits == [3.0] and client.stats.rate_limited == 1


def test_a_dropped_connection_is_retried():
    client = client_for(scripted(httpx.ReadError("dropped"), ok()))
    client.get("/orders")
    assert client.stats.network_errors == 1


@pytest.mark.parametrize("status", [401, 403, 422])
def test_errors_that_cannot_improve_are_not_retried(status):
    waits = []
    client = client_for(scripted(httpx.Response(status, json={"error": "nope"})), waits)
    with pytest.raises(ExtractionError, match=str(status)):
        client.get("/orders")
    assert client.stats.requests == 1 and waits == []


def test_it_gives_up_after_the_maximum_number_of_tries():
    client = client_for(scripted(*[httpx.Response(500)] * 3), max_attempts=3)
    with pytest.raises(ExtractionError, match="after 3 tries"):
        client.get("/orders")
    assert client.stats.requests == 3


def test_the_service_being_down_stops_at_once_and_says_what_to_run():
    client = client_for(scripted(httpx.ConnectError("refused")))
    with pytest.raises(ExtractionError, match="docker compose"):
        client.get("/orders")
    assert client.stats.requests == 1


def test_missing_rows_are_detected():
    # the service announces 3 rows but the pages hold 2
    client = client_for(scripted(ok([{"id": 1}, {"id": 2}], total=3)))
    with pytest.raises(ExtractionError, match="announced 3"):
        client.fetch_all("/orders")


def test_the_same_row_twice_is_detected():
    client = client_for(scripted(ok([{"id": 1}, {"id": 1}], total=2)))
    with pytest.raises(ExtractionError, match="1 different"):
        client.fetch_all("/orders")


def shaky_service():
    """The real sales API, in this process: strict limit and many server errors, time simulated."""
    now = [0.0]
    settings = Settings(
        rate_limit=5, rate_window=1.0, failure_rate=0.25, customers=30, invoices=120
    )
    app = create_app(settings, clock=lambda: now[0])
    return TestClient(app), lambda seconds: now.__setitem__(0, now[0] + seconds)


def test_everything_arrives_even_from_a_shaky_service():
    http, sleep = shaky_service()
    client = SalesClient(http, TOKEN, sleep=sleep, max_attempts=12)
    orders = client.fetch_all("/orders", page_size=10)
    assert [o["id"] for o in orders] == list(range(1, 121))
    assert client.stats.rate_limited > 0 and client.stats.server_errors > 0


@pytest.fixture
def staging(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'staging.db'}")


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()


def test_running_twice_gives_the_same_tables(staging):
    http, sleep = shaky_service()
    first = extractor.extract("", TOKEN, staging, http=http, sleep=sleep)
    with staging.connect() as conn:
        snapshot = conn.execute(text(f"SELECT * FROM {extractor.ORDERS} ORDER BY id")).all()
    http2, sleep2 = shaky_service()
    second = extractor.extract("", TOKEN, staging, http=http2, sleep=sleep2)
    with staging.connect() as conn:
        again = conn.execute(text(f"SELECT * FROM {extractor.ORDERS} ORDER BY id")).all()
    assert (first.customers, first.orders) == (second.customers, second.orders) == (30, 120)
    assert snapshot == again and count(staging, extractor.ORDERS) == 120


def test_a_failed_write_keeps_the_previous_copy(staging):
    good = [
        {
            "id": 1,
            "name": "A",
            "tax_id": "1",
            "email": None,
            "country": "ES",
            "created_at": "2025-01-01",
        }
    ]
    order = {
        "id": 1,
        "customer_id": 1,
        "order_date": "2025-01-02",
        "total": "9.50",
        "currency": "EUR",
        "status": "paid",
        "invoice_ref": "INV2501-0001",
    }
    extractor.store(staging, good, [order])
    broken = {**order, "id": 2, "total": None}  # NOT NULL: the second table fails to load
    with pytest.raises(IntegrityError):
        extractor.store(staging, good, [order, broken])
    assert (count(staging, extractor.CUSTOMERS), count(staging, extractor.ORDERS)) == (1, 1)


def test_a_failed_extraction_writes_nothing(staging):
    http = scripted(httpx.Response(401, json={"error": "token"}))
    with pytest.raises(ExtractionError):
        extractor.extract("", "wrong", staging, http=http)
    with staging.connect() as conn:  # not even the tables were created
        assert conn.execute(text("SELECT name FROM sqlite_master")).all() == []
