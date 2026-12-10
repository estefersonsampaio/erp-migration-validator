"""The extractor: copies the sales API into staging tables in MySQL (MariaDB).

Why a staging area? The validator compares databases. An API answers page by page, sometimes with
an error, so the data is first copied, whole, into two plain tables (``stg_sales_customer`` and
``stg_sales_order``) next to the Dolibarr tables. From then on it is ordinary data.

What a careful client does, and this one does:

  * **it tries again** when the service says 429 (too many requests: it waits as long as
    ``Retry-After`` says) or fails with a 500, with a pause that grows each time (0.5 s, 1 s, 2 s...);
  * **it does not try again** when trying again cannot help: a wrong token (401) or a bad request
    (422) stop the run at once, with a clear message;
  * **it checks it got everything**: the rows it collected must equal the ``total`` the service
    announced, with no id twice;
  * **it is idempotent**: both tables are replaced in a single transaction, so running it twice gives
    the same tables, and a run that fails halfway leaves the previous copy untouched.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from sqlalchemy import Engine, create_engine, text

from erp_migration_validator import generator

CUSTOMERS, ORDERS = "stg_sales_customer", "stg_sales_order"
MARKER = "stg_marker"  # one row here = the injector has planted defects in the staging tables
RETRYABLE = range(500, 600)

DDL = {
    CUSTOMERS: f"""CREATE TABLE IF NOT EXISTS {CUSTOMERS} (
        id INT PRIMARY KEY, name VARCHAR(255) NOT NULL, tax_id VARCHAR(32) NOT NULL,
        email VARCHAR(255), country CHAR(2), created_at DATE)""",
    ORDERS: f"""CREATE TABLE IF NOT EXISTS {ORDERS} (
        id INT PRIMARY KEY, customer_id INT NOT NULL, order_date DATE NOT NULL,
        total DECIMAL(14,2) NOT NULL, currency CHAR(3) NOT NULL, status VARCHAR(16) NOT NULL,
        invoice_ref VARCHAR(32) NOT NULL)""",
    MARKER: f"CREATE TABLE IF NOT EXISTS {MARKER} (note VARCHAR(100))",
}
COLUMNS = {
    CUSTOMERS: ["id", "name", "tax_id", "email", "country", "created_at"],
    ORDERS: ["id", "customer_id", "order_date", "total", "currency", "status", "invoice_ref"],
}


class ExtractionError(Exception):
    """The extraction cannot finish. The message says why and what to do."""


@dataclass
class Stats:
    """What it cost to get the data: useful to see that the retries really happened."""

    requests: int = 0
    rate_limited: int = 0  # answers 429
    server_errors: int = 0  # answers 5xx
    network_errors: int = 0  # connection dropped in the middle
    waited: float = 0.0  # seconds spent waiting before a new try

    @property
    def retries(self) -> int:
        return self.rate_limited + self.server_errors + self.network_errors


@dataclass
class SalesClient:
    http: httpx.Client
    token: str
    max_attempts: int = 8
    base_delay: float = 0.5
    max_delay: float = 8.0
    sleep: Callable[[float], None] = time.sleep
    stats: Stats = field(default_factory=Stats)

    def _wait(self, seconds: float) -> None:
        self.stats.waited += seconds
        self.sleep(seconds)

    def get(self, path: str, **params) -> dict:
        """GET with the retry rules above. Returns the JSON answer."""
        last = "no answer"
        for attempt in range(1, self.max_attempts + 1):
            delay = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
            self.stats.requests += 1
            try:
                answer = self.http.get(
                    path, params=params, headers={"Authorization": f"Bearer {self.token}"}
                )
            except httpx.ConnectError as error:
                raise ExtractionError(
                    f"cannot reach the sales API ({error}). Is it running? "
                    "docker compose -f compose/docker-compose.yml up -d sales-api"
                ) from error
            except httpx.TransportError as error:  # dropped halfway: worth another try
                self.stats.network_errors += 1
                last = f"connection problem ({type(error).__name__})"
                self._wait(delay)
                continue
            if answer.status_code == 200:
                return answer.json()
            if answer.status_code == 429:
                self.stats.rate_limited += 1
                last = "429 too many requests"
                self._wait(float(answer.headers.get("Retry-After", delay)))
            elif answer.status_code in RETRYABLE:
                self.stats.server_errors += 1
                last = f"{answer.status_code} server error"
                self._wait(delay)
            else:  # 401, 422...: asking again gives the same answer
                raise ExtractionError(f"{path}: {answer.status_code} {_reason(answer)}")
        raise ExtractionError(f"{path}: still failing after {self.max_attempts} tries ({last}).")

    def fetch_all(self, path: str, page_size: int = 50) -> list[dict]:
        """Every row of a list endpoint, page by page, checked against the announced total."""
        rows: list[dict] = []
        page, pages = 1, 1
        while page <= pages:
            body = self.get(path, page=page, page_size=page_size)
            rows += body["items"]
            pages, total = body["pages"], body["total"]
            page += 1
        ids = [r["id"] for r in rows]
        if len(rows) != total or len(set(ids)) != len(ids):
            raise ExtractionError(
                f"{path}: collected {len(rows)} rows ({len(set(ids))} different), "
                f"the service announced {total}. Nothing was written."
            )
        return rows


def _reason(answer: httpx.Response) -> str:
    try:
        return str(answer.json().get("error", ""))
    except ValueError:
        return answer.text[:100]


@dataclass(frozen=True)
class Result:
    customers: int
    orders: int
    stats: Stats


def store(engine: Engine, customers: list[dict], orders: list[dict]) -> None:
    """Replace both staging tables in ONE transaction (all or nothing, same result every run)."""
    with engine.begin() as conn:
        for table in (CUSTOMERS, ORDERS, MARKER):
            conn.execute(text(DDL[table]))
        for table in (MARKER, ORDERS, CUSTOMERS):  # children first; a fresh copy has no defects
            conn.execute(text(f"DELETE FROM {table}"))
        for table, rows in ((CUSTOMERS, customers), (ORDERS, orders)):
            if rows:
                cols = COLUMNS[table]
                conn.execute(
                    text(
                        f"INSERT INTO {table} ({', '.join(cols)}) "
                        f"VALUES ({', '.join(':' + c for c in cols)})"
                    ),
                    [{c: row[c] for c in cols} for row in rows],
                )


def reload_service(http: httpx.Client, token: str, seed: int) -> None:
    """Ask the simulated service to rebuild its data for ``seed`` (same size as the generator)."""
    size = generator.GeneratorConfig()
    try:
        answer = http.post(
            "/admin/reload",
            params={"seed": seed, "customers": size.customers, "invoices": size.invoices},
            headers={"Authorization": f"Bearer {token}"},
        )
    except httpx.TransportError as error:
        raise ExtractionError(
            f"cannot reach the sales API ({error}). Is it running? "
            "docker compose -f compose/docker-compose.yml up -d sales-api"
        ) from error
    if answer.status_code != 200:
        raise ExtractionError(f"/admin/reload: {answer.status_code} {_reason(answer)}")


def extract(
    url: str,
    token: str,
    engine: Engine | None = None,
    page_size: int = 50,
    http: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    seed: int | None = None,
) -> Result:
    """Read customers and orders from the API and store them. Raises ExtractionError on failure.

    With ``seed`` the service first rebuilds its data for that seed, so that it agrees with an ERP
    generated with the same seed.
    """
    http = http or httpx.Client(base_url=url, timeout=10)
    if seed is not None:
        reload_service(http, token, seed)
    client = SalesClient(http, token, sleep=sleep)
    customers = client.fetch_all("/customers", page_size)
    orders = client.fetch_all("/orders", page_size)
    store(engine or create_engine(generator.database_url()), customers, orders)
    return Result(len(customers), len(orders), client.stats)
