# The validator: rules in a YAML file

`uv run erpval validate` reads the rules in [`rules/default.yaml`](../rules/default.yaml), runs them against the PostgreSQL
target and writes every problem it finds to `output/findings.json`, plus a report anyone can read. It only reads: it never changes any data.

```bash
uv run erpval validate                    # run the default rules
uv run erpval validate --rules my.yaml    # run your own file
uv run erpval validate --list-checks      # what can a rule do?
```

## A rule, line by line

```yaml
rules:
  - id: customer-has-name              # a unique name, used in the report
    check: not_null                    # which check to run
    description: Every third party must have a name.   # plain words, shown in the report
    severity: error                    # optional: error (default) or warning
    table: third_party                 # the rest are the check's own keys
    columns: [name]
```

## The report

Every run also writes two readable files next to the JSON: `output/report.html` (one self-contained page, open it in your
browser) and `output/report.md` (plain text). They show how many rules passed, a table with one line per rule (OK or how
many problems it found) and, below it, the rows that broke each rule. Long lists are cut after 20 rows per rule, and the
full list stays in `findings.json`. The same findings always give the same report.

## Detected = planted

`uv run erpval compare` is the final test of the project. It reads the manifest (what the injector broke) and the findings
(what the validator reported) and compares them, defect by defect:

- **matched**: planted and detected, the validator did its job;
- **missed**: planted but not detected, a defect the validator cannot see;
- **unexpected**: detected but not planted, a false alarm or damage nobody planted.

It passes only with no missed and no unexpected, and then it prints `detected = planted`. Otherwise it lists each missed
and unexpected problem and exits with code 1. The result is in `output/comparison.md` and `output/comparison.json`.

**The baseline.** The demo data already has a few problems (invalid IBANs). `erpval inject` first runs the validator on the
clean copy and stores that photo in the manifest (`baseline_findings`), so the comparison ignores what was already there.

## The whole experiment in one command

`uv run erpval demo` (or `make demo`) runs generate, migrate, inject, validate and compare in a row, with the same seed
for the data and for the defects, and stops at the first step that fails. Its exit code is the verdict of the
comparison, so it can sit in a CI pipeline. If a database is not running it says so and prints the `docker compose`
command to start the lab. It works with any seed (`--seed 7`): the validator is checked against different data and
different defects, not against one fixed example.

## Rules between two systems

Four rules compare the sales data (copied by `erpval extract`) with the ERP. They use three more checks, `cross_reference` (a value must exist in the ERP), `cross_equal` (the same thing must carry the same value, money to the cent) and `cross_unique` (no company twice). They compare against the **source** ERP, not the migrated copy: this is two systems agreeing, not a migration. See [sales-api.md](sales-api.md).

## Typos are caught before anything runs

The file is checked first. A wrong check name, a table or column that does not exist, a missing or misspelled key or a
repeated `id` stops the run with a message that names the file and the rule, and often suggests the fix:

```text
erpval: rules/default.yaml, rule 2 (id 'invoice-has-ref-and-date'): table 'invoice' has no column 'dat'.
Did you mean 'invoice_date'? Columns: id, ref, third_party_id, invoice_date, ...
```

## What it finds today

Eight checks. Row-level ones report each bad row with the same key the manifest uses (table, row id, column). Table-level
ones say "this table is not the same on both sides".

| Check | What it means | Catches |
|---|---|---|
| `not_null` | A required column must not be empty. | null in a required field |
| `duplicates` | No two rows share the same business key (the later ones are reported). | duplicated customer |
| `references` | A key must point to a row that exists in the parent table. | orphan key |
| `iban_valid` | An IBAN must pass the check-digit test (mod 97). | invalid IBAN |
| `compare_values` | Values must arrive unchanged: compared with the source, row by row. | swapped unit |
| `row_count` | The target has as many rows as the source. | rows added or lost |
| `sum_equal` | The total of a numeric column is the same on both sides. | money that changed |
| `checksum` | A fingerprint of every migrated column matches. | any table that changed |

The default file has 22 rules: 8 link checks (`references`), the two unit comparisons, the not-null and duplicate
rules, the IBAN rule, the table-level checks and four rules between the two systems (sales against ERP). Each check is a small Python function registered under a name, so
adding one never changes the engine.

## The demo data is not clean, and that is expected

On a clean copy the validator already reports a few invalid IBANs: they come with Dolibarr's demo data (one is
literally `aaa`). That is the **baseline**. Whatever the injector plants shows up on top of it, and the comparison with
the manifest (next step) subtracts the baseline first.

## How it is checked

On a clean copy, only the baseline shows up. After `erpval inject`, the row-level findings minus the baseline are
exactly the 37 entries of the manifest, no more and no fewer. The table-level checks stay silent on a clean copy and
notice the damage afterwards (for example, 5 extra rows in `third_party` are the 5 duplicates). Other tests cover the
rules file (every kind of mistake), the runner (a broken rule is recorded and does not hide the others) and the command.

> **Resumen (ES):** `erpval validate` ejecuta las reglas de un archivo YAML contra PostgreSQL y escribe los hallazgos en `output/findings.json` y un informe legible (`report.html` y `report.md`). Solo lee, nunca modifica. El archivo de reglas se valida antes de ejecutar (con sugerencias ante errores de escritura). Hay once comprobaciones (ocho para la migración y tres entre sistemas) que cubren los nueve tipos de defecto. Sobre una copia limpia solo aparecen los IBAN inválidos que ya traían los datos de demostración (la línea base); tras la inyección, los hallazgos menos la línea base son exactamente los 37 del manifiesto.
