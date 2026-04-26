#!/usr/bin/env python3
"""
PostgreSQL table data sampling and profiling utility.

Usage:
    python pg_sample.py <conn_string> <command> [options]

Commands:
    sample <schema> <table> [limit]
        Random sample of rows (default limit 100)

    column_stats <schema> <table>
        Per-column null ratio, distinct count, top 5 frequent values

    numeric_stats <schema> <table> <column>
        Min, max, avg, stddev, percentiles for a numeric column

    text_stats <schema> <table> <column>
        Length statistics and empty-string ratio for a text column

    datetime_stats <schema> <table> <column>
        Date range and yearly/monthly distribution

    histogram <schema> <table> <column> [bins]
        Text-based histogram for numeric or categorical column
"""

import sys
import json
import psycopg2
from psycopg2.extras import RealDictCursor


def get_conn(conn_string: str):
    return psycopg2.connect(conn_string)


def quote_ident(cur, name: str) -> str:
    """Safely quote SQL identifiers."""
    with cur.connection.cursor() as c:
        # psycopg2.extensions.quote_ident requires a connection
        from psycopg2.extensions import quote_ident
        return quote_ident(name, cur.connection)


def cmd_sample(cur, schema: str, table: str, limit: int = 100):
    # Prefer TABLESAMPLE for large tables, fall back to random() for small ones
    cur.execute("""
        SELECT reltuples::bigint AS est_rows
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relname = %s
    """, (schema, table))
    row = cur.fetchone()
    est_rows = row["est_rows"] if row else 0

    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)

    if est_rows > 100000:
        sql = f"""
            SELECT * FROM {s}.{t}
            TABLESAMPLE SYSTEM (LEAST(100, GREATEST(1, {limit} * 100 / NULLIF({est_rows}, 0)::float)))
            LIMIT %s
        """
    else:
        sql = f"""
            SELECT * FROM {s}.{t}
            ORDER BY random()
            LIMIT %s
        """

    cur.execute(sql, (limit,))
    rows = cur.fetchall()
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


def cmd_column_stats(cur, schema: str, table: str):
    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)

    # Get column names
    cur.execute("""
        SELECT a.attname AS column_name,
               pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid
        WHERE n.nspname = %s
          AND c.relname = %s
          AND a.attnum > 0
          AND NOT a.attisdropped
        ORDER BY a.attnum
    """, (schema, table))
    columns = cur.fetchall()

    total_sql = f"SELECT count(*) AS total FROM {s}.{t}"
    cur.execute(total_sql)
    total = cur.fetchone()["total"]

    results = []
    for col in columns:
        col_name = col["column_name"]
        c = quote_ident(cur, col_name)

        cur.execute(f"""
            SELECT
                count(*) FILTER (WHERE {c} IS NULL) AS null_count,
                count(DISTINCT {c}) AS distinct_count,
                count(*) AS row_count
            FROM {s}.{t}
        """)
        stats = cur.fetchone()

        # Top 5 frequent values
        cur.execute(f"""
            SELECT {c} AS value, count(*) AS freq
            FROM {s}.{t}
            WHERE {c} IS NOT NULL
            GROUP BY {c}
            ORDER BY count(*) DESC
            LIMIT 5
        """)
        top5 = cur.fetchall()

        results.append({
            "column": col_name,
            "data_type": col["data_type"],
            "total_rows": total,
            "null_count": stats["null_count"],
            "null_ratio": round(stats["null_count"] / total, 4) if total else None,
            "distinct_count": stats["distinct_count"],
            "distinct_ratio": round(stats["distinct_count"] / total, 4) if total else None,
            "top_values": [{"value": r["value"], "freq": r["freq"]} for r in top5]
        })

    print(json.dumps(results, indent=2, ensure_ascii=False, default=str))


def cmd_numeric_stats(cur, schema: str, table: str, column: str):
    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)
    c = quote_ident(cur, column)

    cur.execute(f"""
        SELECT
            min({c}) AS min,
            max({c}) AS max,
            avg({c})::numeric(20,4) AS avg,
            stddev({c})::numeric(20,4) AS stddev,
            percentile_cont(0.25) WITHIN GROUP (ORDER BY {c}) AS p25,
            percentile_cont(0.50) WITHIN GROUP (ORDER BY {c}) AS p50,
            percentile_cont(0.75) WITHIN GROUP (ORDER BY {c}) AS p75,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY {c}) AS p95,
            count(*) AS total,
            count({c}) AS non_null
        FROM {s}.{t}
    """)
    row = cur.fetchone()
    print(json.dumps(row, indent=2, ensure_ascii=False, default=str))


def cmd_text_stats(cur, schema: str, table: str, column: str):
    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)
    c = quote_ident(cur, column)

    cur.execute(f"""
        SELECT
            min(length({c})) AS min_length,
            max(length({c})) AS max_length,
            round(avg(length({c})), 2) AS avg_length,
            count(*) FILTER (WHERE {c} = '') AS empty_count,
            count(*) FILTER (WHERE {c} IS NULL) AS null_count,
            count(*) AS total
        FROM {s}.{t}
    """)
    row = cur.fetchone()
    print(json.dumps(row, indent=2, ensure_ascii=False, default=str))


def cmd_datetime_stats(cur, schema: str, table: str, column: str):
    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)
    c = quote_ident(cur, column)

    cur.execute(f"""
        SELECT
            min({c}) AS min_date,
            max({c}) AS max_date,
            count(*) AS total,
            count({c}) AS non_null
        FROM {s}.{t}
    """)
    row = cur.fetchone()

    # Yearly distribution
    cur.execute(f"""
        SELECT extract(year from {c})::int AS year, count(*) AS cnt
        FROM {s}.{t}
        WHERE {c} IS NOT NULL
        GROUP BY 1
        ORDER BY 1
    """)
    by_year = cur.fetchall()

    # Monthly distribution (recent 24 months)
    cur.execute(f"""
        SELECT to_char({c}, 'YYYY-MM') AS month, count(*) AS cnt
        FROM {s}.{t}
        WHERE {c} IS NOT NULL
          AND {c} >= date_trunc('month', now()) - interval '24 months'
        GROUP BY 1
        ORDER BY 1
    """)
    by_month = cur.fetchall()

    result = dict(row)
    result["by_year"] = [{"year": r["year"], "count": r["cnt"]} for r in by_year]
    result["by_month"] = [{"month": r["month"], "count": r["cnt"]} for r in by_month]
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))


def cmd_histogram(cur, schema: str, table: str, column: str, bins: int = 10):
    s = quote_ident(cur, schema)
    t = quote_ident(cur, table)
    c = quote_ident(cur, column)

    # Detect if numeric-ish
    cur.execute(f"""
        SELECT pg_typeof({c})::text AS col_type
        FROM {s}.{t}
        WHERE {c} IS NOT NULL
        LIMIT 1
    """)
    type_row = cur.fetchone()
    col_type = type_row["col_type"] if type_row else ""
    is_numeric = any(t in col_type for t in ("int", "float", "double", "numeric", "decimal", "real", "serial"))

    if is_numeric:
        cur.execute(f"""
            SELECT
                width_bucket({c}, min({c}) OVER (), max({c}) OVER (), %s) AS bucket,
                min({c}) AS bucket_min,
                max({c}) AS bucket_max,
                count(*) AS cnt
            FROM {s}.{t}
            WHERE {c} IS NOT NULL
            GROUP BY 1, 2, 3
            ORDER BY 1
        """, (bins,))
    else:
        cur.execute(f"""
            SELECT {c} AS value, count(*) AS cnt
            FROM {s}.{t}
            WHERE {c} IS NOT NULL
            GROUP BY {c}
            ORDER BY cnt DESC
            LIMIT %s
        """, (bins,))

    rows = cur.fetchall()
    max_cnt = max(r["cnt"] for r in rows) if rows else 0
    bar_width = 40

    lines = []
    for r in rows:
        if is_numeric:
            label = f"[{r['bucket_min']} - {r['bucket_max']}]"
        else:
            label = str(r["value"])[:30]
        bar_len = int(r["cnt"] / max_cnt * bar_width) if max_cnt else 0
        bar = "█" * bar_len
        lines.append(f"{label:32s} | {bar} {r['cnt']}")

    print("\n".join(lines))


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)

    conn_string = sys.argv[1]
    command = sys.argv[2]

    conn = get_conn(conn_string)
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        if command == "sample":
            limit = int(sys.argv[5]) if len(sys.argv) > 5 else 100
            cmd_sample(cur, sys.argv[3], sys.argv[4], limit)
        elif command == "column_stats":
            cmd_column_stats(cur, sys.argv[3], sys.argv[4])
        elif command == "numeric_stats":
            if len(sys.argv) < 6:
                print("Usage: pg_sample.py <conn> numeric_stats <schema> <table> <column>")
                sys.exit(1)
            cmd_numeric_stats(cur, sys.argv[3], sys.argv[4], sys.argv[5])
        elif command == "text_stats":
            if len(sys.argv) < 6:
                print("Usage: pg_sample.py <conn> text_stats <schema> <table> <column>")
                sys.exit(1)
            cmd_text_stats(cur, sys.argv[3], sys.argv[4], sys.argv[5])
        elif command == "datetime_stats":
            if len(sys.argv) < 6:
                print("Usage: pg_sample.py <conn> datetime_stats <schema> <table> <column>")
                sys.exit(1)
            cmd_datetime_stats(cur, sys.argv[3], sys.argv[4], sys.argv[5])
        elif command == "histogram":
            bins = int(sys.argv[6]) if len(sys.argv) > 6 else 10
            cmd_histogram(cur, sys.argv[3], sys.argv[4], sys.argv[5], bins)
        else:
            print(f"Unknown command: {command}")
            print(__doc__)
            sys.exit(1)
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
