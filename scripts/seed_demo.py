"""Seed a small demo dataset on top of db/sample.sql.

Run:  python scripts/init_db.py
It rebuilds data/canteen.db from schema + sample, then adds campuses, users,
dishes, stock and a set of historical / active orders so that the statistics
page and the demo video have something to show.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import db, service  # noqa: E402

DEMO_DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]

USERS = [
    ("S1001", "样例学生", "STUDENT", "E"),
    ("S1002", "李同学", "STUDENT", "E"),
    ("S1003", "王同学", "STUDENT", "W"),
    ("S1004", "赵同学", "STUDENT", "N"),
    ("S1005", "陈同学", "STUDENT", "E"),
    ("U2001", "东苑负责人", "MERCHANT", "E"),
    ("U2002", "北苑负责人", "MERCHANT", "N"),
    ("U2003", "样例商家负责人", "MERCHANT", "W"),
    ("C3007", "样例配送员", "COURIER", "W"),
    ("C3008", "林骑手", "COURIER", "E"),
    ("C3009", "周骑手", "COURIER", "N"),
    ("A0001", "管理员", "ADMIN", None),
]

MERCHANTS = [
    ("M2001", "食堂·东苑", "E", "U2001"),
    ("M2002", "北苑面馆", "N", "U2002"),
    ("M2003", "川味小馆", "W", "U2003"),
]

DISHES = [
    ("D11", "M2001", "两荤一素", 1500),
    ("D12", "M2001", "例汤", 300),
    ("D21", "M2002", "牛肉面", 1800),
    ("D22", "M2002", "凉拌小菜", 400),
    ("D01", "M2003", "宫保鸡丁", 2800),
    ("D02", "M2003", "米饭", 200),
    ("D03", "M2003", "可乐", 600),
]

MANAGER = {"M2001": "U2001", "M2002": "U2002", "M2003": "U2003"}


def ensure_base(conn):
    conn.execute("INSERT OR IGNORE INTO campus VALUES('N','北校区')")
    conn.executemany("""INSERT OR IGNORE INTO app_user(user_id, name, role, campus_id)
                        VALUES(?,?,?,?)""", USERS)
    conn.executemany("""INSERT OR IGNORE INTO merchant(merchant_id, name, campus_id, manager_id)
                        VALUES(?,?,?,?)""", MERCHANTS)
    conn.executemany("""INSERT OR IGNORE INTO dish(dish_id, merchant_id, name, price_cents, active)
                        VALUES(?,?,?,?,1)""", DISHES)
    rows = [(dish_id, day, 100) for day in DEMO_DAYS for dish_id, _, _, _ in DISHES]
    conn.executemany("""INSERT OR IGNORE INTO daily_stock(dish_id, stock_date, available)
                        VALUES(?,?,?)""", rows)
    conn.commit()


def make_order(conn, day, student, campus, merchant, cart, start="11:30",
               stop_at="COMPLETED", cancel=None, deliver_min=13, courier="C3007"):
    """Create one order through the service layer, stopping at a requested state."""
    hh, mm = map(int, start.split(":"))
    t = datetime(2026, 12, int(day[-2:]), hh, mm)
    fmt = service.FMT

    oid = service.place_order(conn, student, merchant, campus, f"{campus}校区取餐点", cart,
                              now=t.strftime(fmt))
    service.pay_order(conn, oid, student, now=(t + timedelta(minutes=1)).strftime(fmt))
    if cancel == "PAID":
        service.cancel_order(conn, oid, "STUDENT", actor_id=student,
                             now=(t + timedelta(minutes=2)).strftime(fmt))
        return oid
    if stop_at == "PAID":
        return oid

    service.accept_order(conn, oid, MANAGER[merchant], now=(t + timedelta(minutes=2)).strftime(fmt))
    service.assign_courier(conn, oid, courier, now=(t + timedelta(minutes=3)).strftime(fmt))
    if cancel == "ACCEPTED":
        service.cancel_order(conn, oid, "MERCHANT", merchant_approved=True,
                             now=(t + timedelta(minutes=4)).strftime(fmt))
        return oid
    if stop_at == "ACCEPTED":
        return oid

    service.pickup_order(conn, oid, courier, now=(t + timedelta(minutes=15)).strftime(fmt))
    if stop_at == "PICKED_UP":
        return oid

    service.deliver_order(conn, oid, courier,
                          now=(t + timedelta(minutes=15 + deliver_min)).strftime(fmt))
    service.complete_order(conn, oid,
                           now=(t + timedelta(minutes=16 + deliver_min)).strftime(fmt))
    return oid


def seed(conn):
    ensure_base(conn)
    # 12-01: three completed, one late
    make_order(conn, "2026-12-01", "S1002", "E", "M2001", [("D11", 1), ("D12", 1)], "11:20")
    make_order(conn, "2026-12-01", "S1003", "W", "M2003", [("D01", 1), ("D02", 1)], "11:40", deliver_min=18)
    make_order(conn, "2026-12-01", "S1004", "N", "M2002", [("D21", 1)], "12:05", courier="C3009")
    # 12-02: four completed, one late, one cancelled after payment
    make_order(conn, "2026-12-02", "S1005", "E", "M2001", [("D11", 2)], "11:10")
    make_order(conn, "2026-12-02", "S1002", "E", "M2003", [("D03", 2)], "12:30", deliver_min=20, courier="C3008")
    make_order(conn, "2026-12-02", "S1004", "N", "M2002", [("D21", 1), ("D22", 1)], "13:00", courier="C3009")
    make_order(conn, "2026-12-02", "S1003", "W", "M2003", [("D01", 1)], "17:30", cancel="PAID")
    # 12-03: three completed, one late, one cancelled after acceptance
    make_order(conn, "2026-12-03", "S1002", "E", "M2001", [("D12", 2)], "11:15")
    make_order(conn, "2026-12-03", "S1005", "E", "M2003", [("D02", 3)], "12:00", deliver_min=25, courier="C3008")
    make_order(conn, "2026-12-03", "S1004", "N", "M2002", [("D21", 2)], "18:10", courier="C3009")
    make_order(conn, "2026-12-03", "S1003", "W", "M2003", [("D03", 1)], "18:40", cancel="ACCEPTED")
    # 12-04: two completed plus three live states for the demo
    make_order(conn, "2026-12-04", "S1002", "E", "M2001", [("D11", 1), ("D12", 1)], "10:50")
    make_order(conn, "2026-12-04", "S1004", "N", "M2002", [("D21", 1)], "11:00", courier="C3009")
    make_order(conn, "2026-12-04", "S1005", "E", "M2003", [("D01", 1)], "12:07", stop_at="PAID")
    make_order(conn, "2026-12-04", "S1003", "W", "M2003", [("D02", 2), ("D03", 1)], "12:05", stop_at="ACCEPTED")
    make_order(conn, "2026-12-04", "S1002", "E", "M2003", [("D03", 1)], "11:55", stop_at="PICKED_UP")
    return conn


if __name__ == "__main__":
    conn = db.init_db(with_sample=True)
    seed(conn)
    print("seeded:", conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], "orders")
