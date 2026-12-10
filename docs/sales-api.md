# The simulated sales API (second data source)

*Resumen en español: un servicio web simulado de ventas (clientes y pedidos) que se comporta como uno real: pide un token, entrega los datos por páginas, limita las peticiones (429) y falla de vez en cuando (500). Sus datos coinciden a propósito con los del ERP.*

A company rarely has one system. Besides the ERP, there is usually a sales platform, reached through a web API. This one is simulated, runs in Docker and gives the validator a second source to compare against the ERP.

## Start it

```bash
docker compose -f compose/docker-compose.yml up -d --build sales-api
curl http://127.0.0.1:8000/health
curl -H "Authorization: Bearer demo-token" "http://127.0.0.1:8000/orders?page_size=2"
```

## What it serves

| Request | Answer |
|---|---|
| `GET /health` | `{"status": "ok"}`. No token needed, never limited. |
| `GET /customers?page=1&page_size=50` | Customers: `id`, `name`, `tax_id`, `email`, `country`, `created_at`. |
| `POST /admin/reload?seed=3` | Rebuilds the data for another seed (needs the token; never limited or failing). `erpval extract --seed N` and `erpval demo` use it so the sales data matches an ERP generated with the same seed. |
| `GET /orders?page=1&page_size=50` | Orders: `id`, `customer_id`, `order_date`, `total`, `currency`, `status`, `invoice_ref`. |

Every list answer has `items`, `page`, `page_size`, `total` and `pages`. `page_size` is at most 100. A page past the end is an empty list, not an error.

## How it misbehaves, on purpose

A client that only works on a perfect API is not ready for a real one. So the service is not perfect:

| Situation | Answer | What the client must do |
|---|---|---|
| No token, or a wrong one | `401` | Fix the token. Do not retry. |
| More than 20 requests in 1 second | `429` with `Retry-After` | Wait that many seconds, then try again. |
| About 5% of requests (random but repeatable) | `500` | Try again. |
| Bad `page` or `page_size` | `422` | Fix the request. |

The failures come from a seeded random generator, so a run can be repeated exactly.

## Settings (environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `SALES_API_TOKEN` | `demo-token` | The token every request must send as `Authorization: Bearer <token>`. |
| `SALES_API_FAILURE_RATE` | `0.05` | Share of requests that fail with a 500. `0` turns failures off. |
| `SALES_API_RATE_LIMIT` / `SALES_API_RATE_WINDOW` | `20` / `1` | Requests allowed per window of seconds. |
| `SALES_API_SEED` | `42` | Seed of the data and of the failures. Use the same seed as `erpval generate`. |
| `SALES_API_PORT` | `8000` | Port on your machine (compose only). |

## The data agrees with the ERP, on purpose

The sales data is built from the same generator as the ERP, so the two systems describe the same business:

- every sales customer is an ERP customer, matched by `tax_id` (the ERP's `siret`);
- every sales order has the ERP invoice it became (`invoice_ref`), with the same total.

The data is clean. Any disagreement the validator finds later is one that was planted or that appeared on the way.

## The extractor: `erpval extract`

The validator compares databases, so the API data is first copied into two plain tables, `stg_sales_customer` and `stg_sales_order`, in the same MySQL as Dolibarr (they are called *staging* tables: a waiting room before the comparison).

```bash
uv run erpval extract
```

A careful client does four things, and this one does them:

| Situation | What `extract` does |
|---|---|
| `429` too many requests | Waits as long as `Retry-After` says, then asks again. |
| `500` server error, or the connection drops | Waits (0.5 s, then 1 s, 2 s... up to 8 s) and asks again, up to 8 tries per page. |
| `401` wrong token, `422` bad request | Stops at once with a clear message: asking again would give the same answer. |
| The service is not running | Stops at once and says which command starts it. |

It also checks that it received everything (the rows collected must equal the `total` the service announced, with no id twice).

**Safe to run twice.** Both tables are replaced in a single transaction. Running it again gives the same tables. If a run fails halfway, nothing is written and the previous copy stays as it was.

The command ends with a line like `36 requests, 4 retries (1 too many requests, 3 server errors...)`: proof that the retries happened and the data is complete anyway.

## What happens with the data afterwards

After `extract`, four rules of the validator compare the staging tables with the ERP (see [validator.md](validator.md)), and `erpval inject` plants 3 defects of each of four types in them (see [injection.md](injection.md)). `erpval demo` does all of it, from the top, in one command.
