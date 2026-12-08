# Shortcuts. On Windows without `make`, run the command on the right of each line instead.
COMPOSE = docker compose -f compose/docker-compose.yml

.PHONY: help up down demo test lint

help:           ## show this list
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/\t/'

up:             ## start Dolibarr and PostgreSQL (wait 2 to 3 minutes the first time)
	$(COMPOSE) up -d

down:           ## stop everything and delete the data
	$(COMPOSE) down -v

demo:           ## the whole experiment: generate, migrate, plant, validate, compare
	uv run erpval demo

test:           ## unit tests (add `-m integration` to the pytest line for the database ones)
	uv run pytest

lint:           ## style checks
	uv run ruff check . && uv run ruff format --check .
