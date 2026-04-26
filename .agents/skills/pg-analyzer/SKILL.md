---
name: pg-analyzer
description: >
  Analyze PostgreSQL database schemas and table data. Use this skill when Kimi needs to:
  (1) inspect PostgreSQL table structures, columns, indexes, constraints, or foreign keys,
  (2) sample or profile table data (null ratios, distinct counts, distributions, histograms),
  (3) export schema documentation as Markdown, DBML, or PlantUML ER diagrams,
  (4) explore an unknown PostgreSQL database to understand its structure and data characteristics.
  Requires psycopg2 and a valid PostgreSQL connection string.
---

# PostgreSQL Analyzer

Analyze PostgreSQL schemas and data using bundled Python scripts.

## Prerequisites

- Python 3 with `psycopg2` installed (`pip install psycopg2-binary`)
- A PostgreSQL connection string, e.g. `postgresql://user:pass@host:port/dbname`

## Workflow

### 1. Connect

Build or accept a connection string and validate it by listing schemas:

```bash
python scripts/pg_meta.py "<conn_string>" schemas
```

### 2. Explore Metadata

Use `scripts/pg_meta.py` with these commands:

| Command | Arguments | Purpose |
|---------|-----------|---------|
| `tables` | `<schema>` | List tables with row counts and sizes |
| `structure` | `<schema> <table>` | Column names, types, nullability, defaults, comments |
| `indexes` | `<schema> <table>` | Index names, types, uniqueness, definitions |
| `constraints` | `<schema> <table>` | PK, FK, unique, check constraints |
| `foreign_keys` | `<schema> <table>` | Outgoing and incoming foreign keys |
| `stats` | `<schema> <table>` | Live/dead rows, vacuum/analyze times, sizes |

Output is JSON. Pipe through `python -m json.tool` for readability.

### 3. Sample and Profile Data

Use `scripts/pg_sample.py`:

| Command | Arguments | Purpose |
|---------|-----------|---------|
| `sample` | `<schema> <table> [limit]` | Random row sample (default 100) |
| `column_stats` | `<schema> <table>` | Per-column null ratio, distinct count, top 5 values |
| `numeric_stats` | `<schema> <table> <column>` | Min, max, avg, stddev, percentiles |
| `text_stats` | `<schema> <table> <column>` | Length stats, empty-string ratio |
| `datetime_stats` | `<schema> <table> <column>` | Date range, yearly/monthly distribution |
| `histogram` | `<schema> <table> <column> [bins]` | Text-based histogram |

### 4. Export Documentation

Use `scripts/pg_schema_export.py`:

```bash
python scripts/pg_schema_export.py "<conn_string>" markdown <schema>
python scripts/pg_schema_export.py "<conn_string>" dbml <schema>
python scripts/pg_schema_export.py "<conn_string>" plantuml <schema>
```

Formats:
- `markdown` — Human-readable tables with PK markers and relationship summary
- `dbml` — For [dbdiagram.io](https://dbdiagram.io)
- `plantuml` — ER diagram code for PlantUML renderers

## Design Notes

- Scripts use `RealDictCursor` so output fields are named.
- Identifiers are quoted with `psycopg2.extensions.quote_ident` to prevent injection.
- Sampling uses `TABLESAMPLE SYSTEM` for large tables (>100k rows) and `ORDER BY random()` for small ones.
- For deep catalog details and performance tips, see `references/pg_system_catalog.md`.
