# The migration: a faithful copy

`uv run erpval migrate` copies the 8 Dolibarr tables (MariaDB) into the PostgreSQL target, using the
column mapping in [target-schema.md](target-schema.md).

```bash
uv run erpval migrate           # copy everything (creates the target tables if missing)
uv run erpval migrate --reset   # drop and recreate the target first
```

You should see one line per table with the rows read and stored (they must match), and a total of
about 9,100 rows if you also ran `uv run erpval generate`.

## What it promises

- **A faithful copy.** It does not clean or fix anything. If the source has a problem (the demo data
  has a few), the target gets the same problem. Errors are planted *after* the copy, by the defect
  injector, so that every error in the target is a known one.
- **All or nothing.** Everything happens in one transaction. If something fails halfway, the target is left
  exactly as it was. A test proves it by making the run fail on purpose.
- **Safe to repeat.** Each table is emptied before it is filled, so running it twice gives the same result.
- **No silent loss.** A value that cannot be stored exactly (for example a number with more decimals than the
  column allows) stops the migration with a message that names the table, the column and the row id.

## How it is checked

An integration test migrates the real data, then reads every row of every table from both databases
and compares them value by value, with a normalization that does not use the migrator's own code.

> **Resumen (ES):** la migración es una copia fiel, en una sola transacción (todo o nada), repetible, y que nunca pierde datos en silencio. No limpia nada: los errores se plantan después, a propósito. Una prueba compara cada fila de las 8 tablas entre origen y destino.
