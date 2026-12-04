"""Unit tests for the ordering / stock / delivery rules. Run: python -m unittest discover -s tests"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import db, service  # noqa: E402


class CanteenRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.conn = db.init_db(self.tmp.name, with_sample=True)
        self.conn.execute("INSERT INTO daily_stock VALUES('D01','2026-12-05', 5)")
        self.conn.execute("INSERT INTO daily_stock VALUES('D02','2026-12-05', 5)")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        Path(self.tmp.name).unlink(missing_ok=True)

    def test_place_order_locks_stock(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1), ("D02", 2)], now="2026-12-05 11:00:00")
        before = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        self.assertEqual(before, 4)
        row = self.conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()
        self.assertEqual(row["status"], "CREATED")
        events = self.conn.execute("SELECT COUNT(*) FROM inventory_event WHERE order_id=? AND event_type='RESERVE'", (oid,)).fetchone()[0]
        self.assertEqual(events, 2)

    def test_cancel_restores_stock(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        service.cancel_order(self.conn, oid, "STUDENT", actor_id="S1001", now="2026-12-05 11:02:00")
        after = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        self.assertEqual(after, 5)
        status = self.conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()[0]
        self.assertEqual(status, "CANCELLED")

    def test_cannot_cancel_after_pickup(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        service.accept_order(self.conn, oid, "U2003", now="2026-12-05 11:02:00")
        service.assign_courier(self.conn, oid, "C3007", now="2026-12-05 11:03:00")
        service.pickup_order(self.conn, oid, "C3007", now="2026-12-05 11:15:00")
        with self.assertRaises(ValueError):
            service.cancel_order(self.conn, oid, "STUDENT", actor_id="S1001", now="2026-12-05 11:16:00")

    def test_promised_time_and_delay(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        service.accept_order(self.conn, oid, "U2003", now="2026-12-05 11:02:00")
        service.assign_courier(self.conn, oid, "C3007", now="2026-12-05 11:03:00")
        service.pickup_order(self.conn, oid, "C3007", now="2026-12-05 11:15:00")
        promised = self.conn.execute("SELECT promised_delivery_at FROM delivery WHERE order_id=?", (oid,)).fetchone()[0]
        self.assertEqual(promised, "2026-12-05 11:30:00")
        service.deliver_order(self.conn, oid, "C3007", now="2026-12-05 11:30:00")
        late = self.conn.execute("""SELECT delivered_at > promised_delivery_at AS late
                                    FROM delivery WHERE order_id=?""", (oid,)).fetchone()[0]
        self.assertEqual(late, 0)
        service.complete_order(self.conn, oid, now="2026-12-05 11:31:00")
        self.assertEqual(self.conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()[0],
                         "COMPLETED")

    def test_stats_only_completed(self):
        s0 = service.stats(self.conn)
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        self.assertEqual(service.stats(self.conn)["orders"], s0["orders"])
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        service.accept_order(self.conn, oid, "U2003", now="2026-12-05 11:02:00")
        service.assign_courier(self.conn, oid, "C3007", now="2026-12-05 11:03:00")
        service.pickup_order(self.conn, oid, "C3007", now="2026-12-05 11:15:00")
        service.deliver_order(self.conn, oid, "C3007", now="2026-12-05 11:35:00")
        service.complete_order(self.conn, oid, now="2026-12-05 11:36:00")
        self.assertEqual(service.stats(self.conn)["orders"], s0["orders"] + 1)

    def test_unpaid_timeout_cancels(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        service.auto_timeouts(self.conn, now="2026-12-05 11:16:00")
        self.assertEqual(self.conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()[0],
                         "CANCELLED")
        avail = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        self.assertEqual(avail, 5)

    def test_unaccepted_timeout_cancels(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                 [("D01", 1)], now="2026-12-05 11:00:00")
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        service.auto_timeouts(self.conn, now="2026-12-05 11:12:00")
        self.assertEqual(self.conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()[0],
                         "CANCELLED")
        avail = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        self.assertEqual(avail, 5)

    def test_pay_does_not_change_stock(self):
        oid = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                  [("D01", 1)], now="2026-12-05 11:00:00")
        before = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        service.pay_order(self.conn, oid, "S1001", now="2026-12-05 11:01:00")
        after = self.conn.execute("SELECT available FROM daily_stock WHERE dish_id='D01' AND stock_date='2026-12-05'").fetchone()[0]
        self.assertEqual(before, after)

    def test_timeout_scope_skips_older_orders(self):
        old = service.place_order(self.conn, "S1001", "M2003", "E", "东校区",
                                  [("D01", 1)], now="2026-12-05 10:00:00")
        service.pay_order(self.conn, old, "S1001", now="2026-12-05 10:01:00")
        service.auto_timeouts(self.conn, now="2026-12-05 12:00:00",
                              created_since="2026-12-05 11:00:00")
        self.assertEqual(self.conn.execute("SELECT status FROM orders WHERE order_id=?", (old,)).fetchone()[0],
                         "PAID")



if __name__ == "__main__":
    unittest.main()
