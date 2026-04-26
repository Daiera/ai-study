# PostgreSQL System Catalog Reference

## Table of Contents
- [System Catalog vs Information Schema](#system-catalog-vs-information-schema)
- [Common Catalog Tables](#common-catalog-tables)
- [Useful Metadata Queries](#useful-metadata-queries)
- [Performance Tips](#performance-tips)

---

## System Catalog vs Information Schema

PostgreSQL provides two ways to query metadata:

| Layer | Schema | Style | Notes |
|-------|--------|-------|-------|
| SQL Standard | `information_schema` | Portable | Slower, omits PostgreSQL-specific features |
| PostgreSQL Native | `pg_catalog` | Rich | Faster, exposes all internals |

Prefer `pg_catalog` for performance-critical or deep-inspection tasks. Prefer `information_schema` when writing portable SQL.

---

## Common Catalog Tables

### pg_class — Tables, Indexes, Sequences

| Column | Meaning |
|--------|---------|
| `oid` | Internal object ID |
| `relname` | Name of table/index/sequence |
| `relnamespace` | Schema OID (`pg_namespace.oid`) |
| `relkind` | `r`=table, `i`=index, `S`=sequence, `v`=view, `m`=matview |
| `reltuples` | Estimated row count (from `ANALYZE`) |
| `relpages` | Estimated page count |

```sql
-- List all tables in a schema
SELECT relname, reltuples::bigint AS est_rows
FROM pg_class
JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
WHERE nspname = 'public' AND relkind = 'r';
```

### pg_attribute — Table Columns

| Column | Meaning |
|--------|---------|
| `attrelid` | Table OID |
| `attname` | Column name |
| `atttypid` / `atttypmod` | Type OID and modifier |
| `attnum` | Column position (1-based; negative for system columns) |
| `attnotnull` | Has NOT NULL constraint |
| `attisdropped` | True if column was dropped |

### pg_index — Index Details

| Column | Meaning |
|--------|---------|
| `indrelid` | Table OID |
| `indexrelid` | Index OID |
| `indisunique` | Unique index |
| `indisprimary` | Primary key index |
| `indkey` | Array of column positions |

### pg_constraint — Constraints

| Column | Meaning |
|--------|---------|
| `conrelid` | Table OID |
| `conname` | Constraint name |
| `contype` | `p`=PK, `f`=FK, `u`=unique, `c`=check |
| `conkey` | Array of column positions |
| `confrelid` | Referenced table OID (for FK) |

### pg_stat_user_tables — Table Statistics

| Column | Meaning |
|--------|---------|
| `relid` | Table OID |
| `n_live_tup` | Live rows estimate |
| `n_dead_tup` | Dead rows (need vacuum) |
| `last_vacuum` / `last_autovacuum` | Last vacuum times |
| `last_analyze` / `last_autoanalyze` | Last analyze times |

---

## Useful Metadata Queries

### Column comments
```sql
SELECT col_description('schema.table'::regclass, attnum)
FROM pg_attribute
WHERE attrelid = 'schema.table'::regclass AND attname = 'column_name';
```

### Index usage
```sql
SELECT
    schemaname, tablename, indexname,
    idx_scan, idx_tup_read, idx_tup_fetch
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
ORDER BY idx_scan DESC;
```

### Table bloat estimate (simplified)
```sql
SELECT
    schemaname, relname,
    n_live_tup, n_dead_tup,
    round(n_dead_tup * 100.0 / nullif(n_live_tup + n_dead_tup, 0), 2) AS dead_ratio
FROM pg_stat_user_tables
WHERE n_dead_tup > 1000
ORDER BY n_dead_tup DESC;
```

---

## Performance Tips

1. **Avoid `count(*)` on huge tables** — it always performs a sequential scan. Use `pg_class.reltuples` for an estimate.

2. **Avoid `ORDER BY random() LIMIT n` on huge tables** — use `TABLESAMPLE SYSTEM` instead for approximate random samples.

3. **`information_schema` uses views** — querying it often involves many joins. For simple lookups, `pg_catalog` is faster.

4. **`pg_stats` vs `pg_statistic`** — `pg_stats` is a human-readable view. `pg_statistic` is the raw catalog; read it only if you need planner-level detail.
