#!/usr/bin/env python3
"""
PostgreSQL metadata query utility.

Usage:
    python pg_meta.py <conn_string> <command> [options]

Commands:
    schemas                     List all non-system schemas
    tables <schema>             List tables in schema with row counts and sizes
    structure <schema> <table>  Show column definitions
    indexes <schema> <table>    Show indexes
    constraints <schema> <table>Show constraints (PK, FK, UNIQUE, CHECK)
    foreign_keys <schema> <table> Show foreign keys (outgoing and incoming)
    stats <schema> <table>      Show table statistics
"""

import sys
import json
import psycopg2
from psycopg2.extras import RealDictCursor


def get_conn(conn_string: str):
    return psycopg2.connect(conn_string)


def cmd_schemas(cur):
    cur.execute("""
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
          AND schema_name NOT LIKE 'pg_temp%'
          AND schema_name NOT LIKE 'pg_toast_temp%'
        ORDER BY schema_name
    """)
    rows = cur.fetchall()
    print(json.dumps([r["schema_name"] for r in rows], indent=2, ensure_ascii=False))


def cmd_tables(cur, schema: str):
    cur.execute("""
        SELECT
            c.relname AS table_name,
            pg_stat_user_tables.n_live_tup AS row_count,
            pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size,
            pg_size_pretty(pg_table_size(c.oid)) AS table_size,
            pg_size_pretty(pg_indexes_size(c.oid)) AS index_size,
            obj_description(c.oid, 'pg_class') AS comment
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables ON pg_stat_user_tables.relid = c.oid
        WHERE n.nspname = %s
          AND c.relkind = 'r'
        ORDER BY c.relname
    """, (schema,))
    rows = cur.fetchall()
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_structure(cur, schema: str, table: str):
    cur.execute("""
        SELECT
            a.attname AS column_name,
            pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type,
            CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END AS is_nullable,
            pg_get_expr(d.adbin, d.adrelid) AS column_default,
            col_description(c.oid, a.attnum) AS comment
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid
        LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE n.nspname = %s
          AND c.relname = %s
          AND a.attnum > 0
          AND NOT a.attisdropped
        ORDER BY a.attnum
    """, (schema, table))
    rows = cur.fetchall()
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_indexes(cur, schema: str, table: str):
    cur.execute("""
        SELECT
            i.relname AS index_name,
            am.amname AS index_type,
            ix.indisunique AS is_unique,
            ix.indisprimary AS is_primary,
            pg_get_indexdef(ix.indexrelid) AS index_definition
        FROM pg_index ix
        JOIN pg_class i ON i.oid = ix.indexrelid
        JOIN pg_class t ON t.oid = ix.indrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_am am ON am.oid = i.relam
        WHERE n.nspname = %s
          AND t.relname = %s
        ORDER BY i.relname
    """, (schema, table))
    rows = cur.fetchall()
    # Convert boolean-like values for JSON serialization
    for r in rows:
        r["is_unique"] = bool(r["is_unique"])
        r["is_primary"] = bool(r["is_primary"])
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_constraints(cur, schema: str, table: str):
    cur.execute("""
        SELECT
            tc.constraint_name,
            tc.constraint_type,
            kcu.column_name,
            ccu.table_schema AS foreign_table_schema,
            ccu.table_name AS foreign_table_name,
            ccu.column_name AS foreign_column_name,
            pg_get_constraintdef(pgc.oid) AS definition
        FROM information_schema.table_constraints tc
        LEFT JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        LEFT JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
        LEFT JOIN pg_constraint pgc
            ON pgc.conname = tc.constraint_name
        WHERE tc.table_schema = %s
          AND tc.table_name = %s
        ORDER BY tc.constraint_type, tc.constraint_name
    """, (schema, table))
    rows = cur.fetchall()
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_foreign_keys(cur, schema: str, table: str):
    cur.execute("""
        -- Outgoing FKs
        SELECT
            tc.constraint_name,
            kcu.column_name,
            ccu.table_schema AS foreign_schema,
            ccu.table_name AS foreign_table,
            ccu.column_name AS foreign_column,
            'outgoing' AS direction
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND tc.table_schema = %s
          AND tc.table_name = %s
        UNION ALL
        -- Incoming FKs
        SELECT
            tc.constraint_name,
            kcu.column_name AS column_name,
            tc.table_schema AS foreign_schema,
            tc.table_name AS foreign_table,
            kcu.column_name AS foreign_column,
            'incoming' AS direction
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND ccu.table_schema = %s
          AND ccu.table_name = %s
        ORDER BY direction, constraint_name
    """, (schema, table, schema, table))
    rows = cur.fetchall()
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_stats(cur, schema: str, table: str):
    cur.execute("""
        SELECT
            c.relname AS table_name,
            pg_stat_user_tables.n_live_tup AS live_rows,
            pg_stat_user_tables.n_dead_tup AS dead_rows,
            pg_stat_user_tables.last_vacuum,
            pg_stat_user_tables.last_autovacuum,
            pg_stat_user_tables.last_analyze,
            pg_stat_user_tables.last_autoanalyze,
            pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size,
            pg_size_pretty(pg_table_size(c.oid)) AS table_size,
            pg_size_pretty(pg_indexes_size(c.oid)) AS index_size
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables ON pg_stat_user_tables.relid = c.oid
        WHERE n.nspname = %s
          AND c.relname = %s
          AND c.relkind = 'r'
    """, (schema, table))
    row = cur.fetchone()
    print(json.dumps(row, indent=2, ensure_ascii=False, default=str))


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)

    conn_string = sys.argv[1]
    command = sys.argv[2]

    conn = get_conn(conn_string)
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        if command == "schemas":
            cmd_schemas(cur)
        elif command == "tables":
            if len(sys.argv) < 4:
                print("Usage: pg_meta.py <conn> tables <schema>")
                sys.exit(1)
            cmd_tables(cur, sys.argv[3])
        elif command == "structure":
            if len(sys.argv) < 5:
                print("Usage: pg_meta.py <conn> structure <schema> <table>")
                sys.exit(1)
            cmd_structure(cur, sys.argv[3], sys.argv[4])
        elif command == "indexes":
            if len(sys.argv) < 5:
                print("Usage: pg_meta.py <conn> indexes <schema> <table>")
                sys.exit(1)
            cmd_indexes(cur, sys.argv[3], sys.argv[4])
        elif command == "constraints":
            if len(sys.argv) < 5:
                print("Usage: pg_meta.py <conn> constraints <schema> <table>")
                sys.exit(1)
            cmd_constraints(cur, sys.argv[3], sys.argv[4])
        elif command == "foreign_keys":
            if len(sys.argv) < 5:
                print("Usage: pg_meta.py <conn> foreign_keys <schema> <table>")
                sys.exit(1)
            cmd_foreign_keys(cur, sys.argv[3], sys.argv[4])
        elif command == "stats":
            if len(sys.argv) < 5:
                print("Usage: pg_meta.py <conn> stats <schema> <table>")
                sys.exit(1)
            cmd_stats(cur, sys.argv[3], sys.argv[4])
        else:
            print(f"Unknown command: {command}")
            print(__doc__)
            sys.exit(1)
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
