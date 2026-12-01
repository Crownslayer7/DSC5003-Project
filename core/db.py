"""Database helpers: connect and initialise the SQLite file."""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "canteen.db"


def connect(path=None):
    p = Path(path) if path else DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path=None, with_sample=True):
    """Drop and rebuild the database from db/schema.sql (+ db/sample.sql)."""
    p = Path(path) if path else DB_PATH
    if p.exists():
        p.unlink()
    conn = connect(p)
    conn.executescript((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
    if with_sample:
        conn.executescript((ROOT / "db" / "sample.sql").read_text(encoding="utf-8"))
    conn.commit()
    return conn
