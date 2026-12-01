"""Query evaluation: EXPLAIN QUERY PLAN + timings for the three reporting queries.

Run: python scripts/benchmark.py
Writes results/benchmark.md (git-ignored is not set; commit if useful for the report).
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402

QUERIES = {
    "completed_by_campus_day": """
        SELECT o.order_campus_id, COUNT(*) AS orders
        FROM orders o
        WHERE o.status='COMPLETED' AND substr(o.created_at,1,10)='2026-12-04'
        GROUP BY o.order_campus_id
    """,
    "top_dishes": """
        SELECT i.dish_id, i.dish_name_snapshot, SUM(i.quantity) AS qty
        FROM orders o JOIN order_item i ON i.order_id=o.order_id
        WHERE o.status='COMPLETED'
        GROUP BY i.dish_id, i.dish_name_snapshot
        ORDER BY qty DESC LIMIT 5
    """,
    "late_orders": """
        SELECT o.order_id, o.order_campus_id, d.delivered_at, d.promised_delivery_at
        FROM orders o JOIN delivery d ON d.order_id=o.order_id
        WHERE o.status='COMPLETED' AND d.delivered_at > d.promised_delivery_at
    """,
}


def bench(conn, sql, reps=50):
    start = time.perf_counter()
    for _ in range(reps):
        conn.execute(sql).fetchall()
    return (time.perf_counter() - start) / reps * 1000


def main():
    conn = db.connect()
    out = ["# Query evaluation", "", "| query | avg ms |", "|---|---:|"]
    for name, sql in QUERIES.items():
        ms = bench(conn, sql)
        plan = conn.execute("EXPLAIN QUERY PLAN " + sql.strip()).fetchall()
        out.append(f"| {name} | {ms:.3f} |")
        out += ["", f"## {name}", "", "```sql" + sql.rstrip() + "```", "", "```"]
        out += [f"{dict(r)}" for r in plan]
        out += ["```", ""]
        print(f"{name}: {ms:.3f} ms")
        for r in plan:
            print("   ", dict(r))
    outfile = ROOT / "results" / "benchmark.md"
    outfile.parent.mkdir(exist_ok=True)
    outfile.write_text("\n".join(out), encoding="utf-8")
    print("written", outfile)


if __name__ == "__main__":
    main()
