"""The simulated sales API: token, pages, request limit, server errors, and agreement with the ERP."""

import pytest
from fastapi.testclient import TestClient

from erp_migration_validator import generator
from erp_migration_validator.sales_service import data as sales_data
from erp_migration_validator.sales_service.app import Settings, create_app

AUTH = {"Authorization": "Bearer demo-token"}
SMALL = {"customers": 30, "invoices": 120}


def make(clock=None, **overrides):
    """A client for a small, calm API (no failures, no practical limit) unless told otherwise."""
    values = {"failure_rate": 0.0, "rate_limit": 10_000, **SMALL, **overrides}
    app = create_app(Settings(**values), **({"clock": clock} if clock else {}))
    return TestClient(app)


def test_health_needs_no_token():
    assert make().get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "demo-token"}]
)
def test_no_token_or_a_wrong_one_gives_401(headers):
    answer = make().get("/customers", headers=headers)
    assert answer.status_code == 401
    assert "token" in answer.json()["error"].lower()


def test_pages_cover_everything_exactly_once():
    client = make()
    first = client.get("/orders?page_size=50", headers=AUTH).json()
    assert (first["total"], first["pages"], first["page"]) == (120, 3, 1)
    ids = []
    for page in range(1, first["pages"] + 1):
        ids += [
            o["id"]
            for o in client.get(f"/orders?page={page}&page_size=50", headers=AUTH).json()["items"]
        ]
    assert ids == list(range(1, 121))


def test_page_past_the_end_is_empty_not_an_error():
    answer = make().get("/customers?page=99", headers=AUTH)
    assert answer.status_code == 200 and answer.json()["items"] == []


@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page_size=101", "page=abc"])
def test_bad_paging_parameters_give_422(query):
    assert make().get(f"/customers?{query}", headers=AUTH).status_code == 422


def test_request_limit_gives_429_with_retry_after_and_then_recovers():
    now = [0.0]
    client = make(clock=lambda: now[0], rate_limit=3, rate_window=1.0)
    assert [client.get("/customers", headers=AUTH).status_code for _ in range(3)] == [200] * 3
    blocked = client.get("/customers", headers=AUTH)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    now[0] += 1.01  # the client waited
    assert client.get("/customers", headers=AUTH).status_code == 200


def test_health_does_not_count_against_the_limit():
    client = make(rate_limit=1)
    for _ in range(5):
        assert client.get("/health").status_code == 200


def test_server_errors_happen_and_are_repeatable():
    def run():
        client = make(failure_rate=0.3)
        return [client.get("/customers", headers=AUTH).status_code for _ in range(60)]

    first = run()
    assert 500 in first and 200 in first
    assert first == run()  # same seed, same failures


def test_every_request_fails_when_the_rate_is_one():
    assert make(failure_rate=1.0).get("/customers", headers=AUTH).status_code == 500


def test_data_is_deterministic():
    cfg = generator.GeneratorConfig(seed=5, customers=20, invoices=60)
    assert sales_data.build(cfg) == sales_data.build(cfg)
    other = sales_data.build(generator.GeneratorConfig(seed=6, customers=20, invoices=60))
    assert sales_data.build(cfg) != other


def test_sales_data_agrees_with_the_erp():
    cfg = generator.GeneratorConfig(customers=30, invoices=120)
    erp, sales = generator.generate(cfg), sales_data.build(cfg)
    erp_tax_ids = {s["siret"] for s in erp["llx_societe"]}
    assert {c["tax_id"] for c in sales.customers} == erp_tax_ids
    by_ref = {f["ref"]: f for f in erp["llx_facture"]}
    assert len(sales.orders) == len(by_ref) == 120
    customer_tax = {c["id"]: c["tax_id"] for c in sales.customers}
    erp_tax = {s["rowid"]: s["siret"] for s in erp["llx_societe"]}
    for order in sales.orders:
        invoice = by_ref[order["invoice_ref"]]
        assert order["total"] == str(invoice["total_ttc"])
        assert customer_tax[order["customer_id"]] == erp_tax[invoice["fk_soc"]]


def test_reload_rebuilds_the_data_for_another_seed_and_needs_the_token():
    client = make()
    before = client.get("/customers?page_size=1", headers=AUTH).json()["items"][0]
    assert client.post("/admin/reload?seed=9").status_code == 401
    assert client.post("/admin/reload?seed=9", headers=AUTH).json()["seed"] == 9
    after = client.get("/customers?page_size=1", headers=AUTH).json()["items"][0]
    assert after != before
    client.post("/admin/reload?seed=42&customers=30&invoices=120", headers=AUTH)
    assert client.get("/customers?page_size=1", headers=AUTH).json()["items"][0] == before


def test_reload_is_never_limited_or_failing():
    client = make(rate_limit=1, failure_rate=1.0)
    for _ in range(5):
        assert client.post("/admin/reload", headers=AUTH).status_code == 200
