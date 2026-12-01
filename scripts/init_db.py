"""Rebuild data/canteen.db from schema + sample + demo seed."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402
from scripts.seed_demo import seed  # noqa: E402


def main():
    conn = db.init_db(with_sample=True)
    seed(conn)
    n_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    n_completed = conn.execute("SELECT COUNT(*) FROM orders WHERE status='COMPLETED'").fetchone()[0]
    print(f"database ready at {db.DB_PATH}")
    print(f"orders: {n_orders} (completed {n_completed})")


if __name__ == "__main__":
    main()
