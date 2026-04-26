#!/usr/bin/env python3
"""
PostgreSQL schema documentation export utility.

Usage:
    python pg_schema_export.py <conn_string> <format> <schema>

Formats:
    markdown    Export all tables as Markdown documentation
    dbml        Export as DBML (dbdiagram.io)
    plantuml    Export as PlantUML ER diagram
"""

import sys
import psycopg2
from psycopg2.extras import RealDictCursor


def get_conn(conn_string: str):
    return psycopg2.connect(conn_string)


def get_tables(cur, schema: str):
    cur.execute("""
        SELECT c.relname AS table_name, obj_description(c.oid, 'pg_class') AS comment
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind = 'r'
        ORDER BY c.relname
    """, (schema,))
    return cur.fetchall()


def get_columns(cur, schema: str, table: str):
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
    return cur.fetchall()


def get_foreign_keys(cur, schema: str):
    cur.execute("""
        SELECT
            tc.table_name,
            kcu.column_name,
            ccu.table_name AS foreign_table_name,
            ccu.column_name AS foreign_column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND tc.table_schema = %s
        ORDER BY tc.table_name, tc.constraint_name
    """, (schema,))
    return cur.fetchall()


def get_primary_keys(cur, schema: str):
    cur.execute("""
        SELECT tc.table_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        WHERE tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_schema = %s
        ORDER BY tc.table_name, kcu.ordinal_position
    """, (schema,))
    rows = cur.fetchall()
    pks = {}
    for r in rows:
        pks.setdefault(r["table_name"], []).append(r["column_name"])
    return pks


def format_markdown(cur, schema: str):
    tables = get_tables(cur, schema)
    pks = get_primary_keys(cur, schema)

    lines = [f"# Schema: {schema}\n"]

    for tbl in tables:
        tn = tbl["table_name"]
        lines.append(f"## {tn}")
        if tbl["comment"]:
            lines.append(f"*{tbl['comment']}*\n")
        lines.append("| Column | Type | Nullable | Default | Comment |")
        lines.append("|--------|------|----------|---------|---------|")

        cols = get_columns(cur, schema, tn)
        for col in cols:
            pk_mark = " 🔑" if tn in pks and col["column_name"] in pks[tn] else ""
            default = col["column_default"] or ""
            comment = col["comment"] or ""
            lines.append(
                f"| {col['column_name']}{pk_mark} | {col['data_type']} | {col['is_nullable']} | {default} | {comment} |"
            )
        lines.append("")

    # Foreign keys summary
    fks = get_foreign_keys(cur, schema)
    if fks:
        lines.append("## Relationships\n")
        lines.append("| From Table | From Column | To Table | To Column |")
        lines.append("|------------|-------------|----------|-----------|")
        for fk in fks:
            lines.append(f"| {fk['table_name']} | {fk['column_name']} | {fk['foreign_table_name']} | {fk['foreign_column_name']} |")
        lines.append("")

    return "\n".join(lines)


def format_dbml(cur, schema: str):
    tables = get_tables(cur, schema)
    pks = get_primary_keys(cur, schema)

    lines = []
    for tbl in tables:
        tn = tbl["table_name"]
        lines.append(f"Table {tn} {{")
        cols = get_columns(cur, schema, tn)
        for col in cols:
            pk = " [pk]" if tn in pks and col["column_name"] in pks[tn] else ""
            note = f' [note: "{col["comment"]}"]' if col["comment"] else ""
            lines.append(f"  {col['column_name']} {col['data_type']}{pk}{note}")
        lines.append("}\n")

    fks = get_foreign_keys(cur, schema)
    seen = set()
    for fk in fks:
        key = (fk["table_name"], fk["column_name"], fk["foreign_table_name"], fk["foreign_column_name"])
        if key not in seen:
            seen.add(key)
            lines.append(f"Ref: {fk['table_name']}.{fk['column_name']} > {fk['foreign_table_name']}.{fk['foreign_column_name']}")

    return "\n".join(lines)


def format_plantuml(cur, schema: str):
    tables = get_tables(cur, schema)
    pks = get_primary_keys(cur, schema)

    lines = [
        "@startuml",
        f"title ER Diagram - {schema}",
        "hide circle",
        "skinparam linetype ortho",
        ""
    ]

    for tbl in tables:
        tn = tbl["table_name"]
        lines.append(f'entity "{tn}" {{')
        cols = get_columns(cur, schema, tn)
        for col in cols:
            pk = "* " if tn in pks and col["column_name"] in pks[tn] else ""
            lines.append(f"  {pk}{col['column_name']} : {col['data_type']}")
        lines.append("}")
        lines.append("")

    fks = get_foreign_keys(cur, schema)
    seen = set()
    for fk in fks:
        key = (fk["table_name"], fk["foreign_table_name"])
        if key not in seen:
            seen.add(key)
            lines.append(f'"{fk["table_name"]}" ||--o{{ "{fk["foreign_table_name"]}"')

    lines.append("@enduml")
    return "\n".join(lines)


def main():
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)

    conn_string = sys.argv[1]
    fmt = sys.argv[2]
    schema = sys.argv[3]

    conn = get_conn(conn_string)
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        if fmt == "markdown":
            print(format_markdown(cur, schema))
        elif fmt == "dbml":
            print(format_dbml(cur, schema))
        elif fmt == "plantuml":
            print(format_plantuml(cur, schema))
        else:
            print(f"Unknown format: {fmt}")
            sys.exit(1)
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
