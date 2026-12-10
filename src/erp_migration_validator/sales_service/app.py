"""The sales API: customers and orders, with the habits of a real service.

    GET /health                              no token needed
    GET /customers?page=1&page_size=50       needs  Authorization: Bearer <token>
    GET /orders?page=1&page_size=50          the same
    POST /admin/reload?seed=3                rebuild the data for another seed (needs the token)

What makes it a realistic source (and a good test for the extractor of the next step):

  * **token**: no token or a wrong one gives 401;
  * **pagination**: ``page`` and ``page_size`` (at most 100), with the total in every answer;
  * **request limit**: more than ``rate_limit`` requests in ``rate_window`` seconds gives 429 and a
    ``Retry-After`` header; the client must wait and try again;
  * **occasional server error**: a share of requests (``failure_rate``) gives 500; the client must
    try again. The errors come from a seeded random generator, so a run is repeatable.

Run it: ``docker compose -f compose/docker-compose.yml up -d sales-api`` (port 8000), or
``uvicorn erp_migration_validator.sales_service.app:create_app --factory``.
"""

from __future__ import annotations

import math
import os
import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from erp_migration_validator import generator
from erp_migration_validator.sales_service import data as sales_data

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 50


@dataclass(frozen=True)
class Settings:
    token: str = "demo-token"
    rate_limit: int = 20  # requests allowed...
    rate_window: float = 1.0  # ...in this many seconds
    failure_rate: float = 0.05  # share of requests that fail with a 500
    seed: int = 42  # seed of the failures (and of the data)
    customers: int = 300
    invoices: int = 1500

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        return cls(
            token=env("SALES_API_TOKEN", cls.token),
            rate_limit=int(env("SALES_API_RATE_LIMIT", cls.rate_limit)),
            rate_window=float(env("SALES_API_RATE_WINDOW", cls.rate_window)),
            failure_rate=float(env("SALES_API_FAILURE_RATE", cls.failure_rate)),
            seed=int(env("SALES_API_SEED", cls.seed)),
        )


@dataclass
class _Gate:
    """Counts requests (limit) and decides which ones fail (server errors)."""

    settings: Settings
    clock: Callable[[], float] = time.monotonic
    stamps: deque = field(default_factory=deque)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.settings.seed)

    def retry_after(self) -> int | None:
        """None when the request may go ahead, else the seconds to wait."""
        now, window = self.clock(), self.settings.rate_window
        while self.stamps and now - self.stamps[0] >= window:
            self.stamps.popleft()
        if len(self.stamps) >= self.settings.rate_limit:
            return max(1, math.ceil(window - (now - self.stamps[0])))
        self.stamps.append(now)
        return None

    def fails(self) -> bool:
        return self.rng.random() < self.settings.failure_rate


def create_app(
    settings: Settings | None = None, clock: Callable[[], float] = time.monotonic
) -> FastAPI:
    settings = settings or Settings.from_env()
    gate = _Gate(settings, clock)
    state = {
        "dataset": sales_data.build(
            generator.GeneratorConfig(
                seed=settings.seed, customers=settings.customers, invoices=settings.invoices
            )
        )
    }
    app = FastAPI(title="Simulated sales API", version="1.0")

    def authenticate(authorization: str | None = Header(default=None)) -> None:
        if authorization != f"Bearer {settings.token}":
            raise HTTPException(401, "Missing or wrong token. Send: Authorization: Bearer <token>")

    def guard(authorization: str | None = Header(default=None)) -> None:
        authenticate(authorization)
        wait = gate.retry_after()
        if wait is not None:
            raise HTTPException(
                429, "Too many requests. Wait and try again.", {"Retry-After": str(wait)}
            )
        if gate.fails():
            raise HTTPException(500, "Temporary server error. Try again.")

    def page_of(items: list[dict], page: int, page_size: int) -> dict:
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(items),
            "pages": math.ceil(len(items) / page_size),
        }

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/customers", dependencies=[Depends(guard)])
    def customers(
        page: int = Query(1, ge=1),
        page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ) -> dict:
        return page_of(state["dataset"].customers, page, page_size)

    @app.get("/orders", dependencies=[Depends(guard)])
    def orders(
        page: int = Query(1, ge=1),
        page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ) -> dict:
        return page_of(state["dataset"].orders, page, page_size)

    @app.post("/admin/reload", dependencies=[Depends(authenticate)])
    def reload(
        seed: int = Query(settings.seed),
        customers: int = Query(settings.customers, ge=1, le=5000),
        invoices: int = Query(settings.invoices, ge=1, le=50000),
    ) -> dict:
        """Rebuild the simulated data (the same seed as ``erpval generate`` gives matching data)."""
        state["dataset"] = sales_data.build(
            generator.GeneratorConfig(seed=seed, customers=customers, invoices=invoices)
        )
        return {"seed": seed, "customers": customers, "orders": invoices}

    @app.exception_handler(HTTPException)
    def http_error(_request, error: HTTPException) -> JSONResponse:
        return JSONResponse(
            {"error": error.detail}, status_code=error.status_code, headers=error.headers
        )

    return app
