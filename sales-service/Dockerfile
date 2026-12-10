# The simulated sales API (second data source). Built from the repository root:
#   docker compose -f compose/docker-compose.yml up -d sales-api
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[sales]"
EXPOSE 8000
CMD ["uvicorn", "erp_migration_validator.sales_service.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
