"""Business rules for the cross-campus canteen: ordering, stock, delivery and stats.

All state changes go through this module so that the database constraints and the
business rules stay in one place. Times are Beijing local strings, format
YYYY-MM-DD HH:MM:SS.
"""
from datetime import datetime, timedelta

DELIVERY_FEE_CENTS = 600
PACKAGING_FEE_CENTS = 200
ACCEPT_WINDOW_MIN = 10
UNPAID_WINDOW_MIN = 15
PROMISE_MINUTES = 15

STATUSES = ("CREATED", "PAID", "ACCEPTED", "PICKED_UP", "DELIVERED", "COMPLETED", "CANCELLED")
FMT = "%Y-%m-%d %H:%M:%S"


def now_str(now=None):
    if now is None:
        return datetime.now().strftime(FMT)
    if isinstance(now, datetime):
        return now.strftime(FMT)
    return str(now)


def _dt(s):
    return datetime.strptime(s, FMT)


def _next_order_id(conn, day):
    prefix = "O" + day.replace("-", "") + "-"
    row = conn.execute("SELECT order_id FROM orders WHERE order_id LIKE ? ORDER BY order_id DESC LIMIT 1",
                       (prefix + "%",)).fetchone()
    seq = int(row["order_id"].split("-")[-1]) + 1 if row else 1
    return f"{prefix}{seq:04d}"


def _fetch_order(conn, order_id):
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        raise ValueError(f"订单不存在: {order_id}")
    return row


def menu(conn, merchant_id, day):
    return conn.execute("""
        SELECT d.dish_id, d.name, d.price_cents, COALESCE(s.available, 0) AS available
        FROM dish d
        LEFT JOIN daily_stock s ON s.dish_id = d.dish_id AND s.stock_date = ?
        WHERE d.merchant_id = ? AND d.active = 1
        ORDER BY d.dish_id
    """, (day, merchant_id)).fetchall()


def place_order(conn, student_id, merchant_id, order_campus_id, address, cart, now=None):
    """Create a CREATED order, lock stock and write RESERVE events in one transaction."""
    ts = now_str(now)
    day = ts[:10]
    stu = conn.execute("SELECT * FROM app_user WHERE user_id = ? AND role = 'STUDENT'", (student_id,)).fetchone()
    if stu is None:
        raise ValueError("下单人必须是学生")
    mer = conn.execute("SELECT * FROM merchant WHERE merchant_id = ?", (merchant_id,)).fetchone()
    if mer is None:
        raise ValueError("商家不存在")
    if not cart:
        raise ValueError("购物车为空")

    lines = []
    for dish_id, qty in cart:
        if int(qty) <= 0:
            raise ValueError("数量必须为正整数")
        d = conn.execute("SELECT * FROM dish WHERE dish_id = ? AND merchant_id = ? AND active = 1",
                         (dish_id, merchant_id)).fetchone()
        if d is None:
            raise ValueError(f"菜品 {dish_id} 不属于该商家或已下架")
        st = conn.execute("SELECT available FROM daily_stock WHERE dish_id = ? AND stock_date = ?",
                          (dish_id, day)).fetchone()
        if st is None or st["available"] < int(qty):
            raise ValueError(f"{d['name']} 库存不足")
        lines.append((dish_id, int(qty), d["price_cents"], d["name"]))

    conn.execute("BEGIN IMMEDIATE")
    try:
        for dish_id, qty, _, name in lines:
            cur = conn.execute("""
                UPDATE daily_stock SET available = available - ?
                WHERE dish_id = ? AND stock_date = ? AND available >= ?
            """, (qty, dish_id, day, qty))
            if cur.rowcount != 1:
                raise ValueError(f"{name} 库存不足")
        order_id = _next_order_id(conn, day)
        conn.execute("""
            INSERT INTO orders(order_id, student_id, order_campus_id, merchant_id, address_snapshot,
                               status, created_at, delivery_fee_cents, packaging_fee_cents)
            VALUES(?,?,?,?,?, 'CREATED', ?, ?, ?)
        """, (order_id, student_id, order_campus_id, merchant_id, address, ts,
              DELIVERY_FEE_CENTS, PACKAGING_FEE_CENTS))
        for dish_id, qty, price, name in lines:
            conn.execute("INSERT INTO order_item VALUES(?,?,?,?,?,?)",
                         (order_id, dish_id, merchant_id, qty, price, name))
            conn.execute("""INSERT INTO inventory_event(order_id, dish_id, stock_date, event_type,
                                                        quantity_delta, occurred_at)
                            VALUES(?,?,?, 'RESERVE', ?, ?)""",
                         (order_id, dish_id, day, -qty, ts))
        conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                        VALUES(?, NULL, 'CREATED', ?)""", (order_id, ts))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return order_id


def pay_order(conn, order_id, student_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    if o["student_id"] != student_id:
        raise ValueError("只能支付自己的订单")
    if o["status"] != "CREATED":
        raise ValueError("只有 CREATED 订单可以支付")
    conn.execute("UPDATE orders SET status = 'PAID', paid_at = ? WHERE order_id = ?", (ts, order_id))
    conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                    VALUES(?, 'CREATED', 'PAID', ?)""", (order_id, ts))
    conn.commit()


def cancel_order(conn, order_id, actor_role, actor_id=None, merchant_approved=False, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    status = o["status"]
    if status in ("CREATED", "PAID"):
        if actor_role not in ("STUDENT", "SYSTEM"):
            raise ValueError("只有学生或系统可以取消未接单订单")
        if actor_role == "STUDENT" and o["student_id"] != actor_id:
            raise ValueError("只能取消自己的订单")
    elif status == "ACCEPTED":
        if actor_role != "MERCHANT" or not merchant_approved:
            raise ValueError("接单后取消需要商家同意")
    else:
        raise ValueError(f"{status} 状态不可取消")

    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute("""SELECT dish_id, stock_date, quantity_delta FROM inventory_event
                               WHERE order_id = ? AND event_type = 'RESERVE'""", (order_id,)).fetchall()
        for r in rows:
            qty = -int(r["quantity_delta"])
            if qty <= 0:
                continue
            conn.execute("""UPDATE daily_stock SET available = available + ?
                            WHERE dish_id = ? AND stock_date = ?""",
                         (qty, r["dish_id"], r["stock_date"]))
            conn.execute("""INSERT INTO inventory_event(order_id, dish_id, stock_date, event_type,
                                                        quantity_delta, occurred_at)
                            VALUES(?,?,?, 'RELEASE', ?, ?)""",
                         (order_id, r["dish_id"], r["stock_date"], qty, ts))
        conn.execute("UPDATE orders SET status = 'CANCELLED', cancelled_at = ? WHERE order_id = ?", (ts, order_id))
        conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                        VALUES(?, ?, 'CANCELLED', ?)""", (order_id, status, ts))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def accept_order(conn, order_id, manager_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    mer = conn.execute("SELECT * FROM merchant WHERE merchant_id = ?", (o["merchant_id"],)).fetchone()
    if mer["manager_id"] != manager_id:
        raise ValueError("只有该商家的负责人可以接单")
    if o["status"] != "PAID":
        raise ValueError("只有 PAID 订单可以接单")
    if not o["paid_at"]:
        raise ValueError("订单缺少支付时间")
    used = _dt(ts) - _dt(o["paid_at"])
    if used > timedelta(minutes=ACCEPT_WINDOW_MIN):
        raise ValueError("已超过 10 分钟接单窗口，订单应自动取消")
    conn.execute("UPDATE orders SET status = 'ACCEPTED', accepted_at = ? WHERE order_id = ?", (ts, order_id))
    conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                    VALUES(?, 'PAID', 'ACCEPTED', ?)""", (order_id, ts))
    conn.execute("INSERT OR IGNORE INTO delivery(order_id) VALUES(?)", (order_id,))
    conn.commit()


def assign_courier(conn, order_id, courier_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    if o["status"] != "ACCEPTED":
        raise ValueError("只有 ACCEPTED 订单可以分配配送员")
    c = conn.execute("SELECT * FROM app_user WHERE user_id = ? AND role = 'COURIER'", (courier_id,)).fetchone()
    if c is None:
        raise ValueError("配送员不存在")
    d = conn.execute("SELECT * FROM delivery WHERE order_id = ?", (order_id,)).fetchone()
    if d is None:
        raise ValueError("订单缺少配送记录")
    if d["courier_id"]:
        conn.execute("UPDATE delivery_assignment SET ended_at = ? WHERE order_id = ? AND ended_at IS NULL",
                     (ts, order_id))
    conn.execute("UPDATE delivery SET courier_id = ?, assigned_at = ? WHERE order_id = ?",
                 (courier_id, ts, order_id))
    conn.execute("INSERT INTO delivery_assignment(order_id, courier_id, assigned_at) VALUES(?,?,?)",
                 (order_id, courier_id, ts))
    conn.commit()


def pickup_order(conn, order_id, courier_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    d = conn.execute("SELECT * FROM delivery WHERE order_id = ?", (order_id,)).fetchone()
    if o["status"] != "ACCEPTED":
        raise ValueError("只有 ACCEPTED 订单可以取餐")
    if d is None or d["courier_id"] != courier_id:
        raise ValueError("只能由已分配的配送员取餐")
    promised = ( _dt(ts) + timedelta(minutes=PROMISE_MINUTES) ).strftime(FMT)
    conn.execute("UPDATE orders SET status = 'PICKED_UP' WHERE order_id = ?", (order_id,))
    conn.execute("UPDATE delivery SET picked_up_at = ?, promised_delivery_at = ? WHERE order_id = ?",
                 (ts, promised, order_id))
    conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                    VALUES(?, 'ACCEPTED', 'PICKED_UP', ?)""", (order_id, ts))
    conn.commit()


def deliver_order(conn, order_id, courier_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    d = conn.execute("SELECT * FROM delivery WHERE order_id = ?", (order_id,)).fetchone()
    if o["status"] != "PICKED_UP":
        raise ValueError("只有 PICKED_UP 订单可以送达")
    if d is None or d["courier_id"] != courier_id:
        raise ValueError("只能由已分配的配送员送达")
    if d["picked_up_at"] and _dt(ts) < _dt(d["picked_up_at"]):
        raise ValueError("送达时间不能早于取餐时间")
    conn.execute("UPDATE orders SET status = 'DELIVERED' WHERE order_id = ?", (order_id,))
    conn.execute("UPDATE delivery SET delivered_at = ? WHERE order_id = ?", (ts, order_id))
    conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                    VALUES(?, 'PICKED_UP', 'DELIVERED', ?)""", (order_id, ts))
    conn.commit()


def complete_order(conn, order_id, now=None):
    ts = now_str(now)
    o = _fetch_order(conn, order_id)
    if o["status"] != "DELIVERED":
        raise ValueError("只有 DELIVERED 订单可以完成")
    conn.execute("UPDATE orders SET status = 'COMPLETED', completed_at = ? WHERE order_id = ?", (ts, order_id))
    conn.execute("""INSERT INTO order_status_event(order_id, from_status, to_status, occurred_at)
                    VALUES(?, 'DELIVERED', 'COMPLETED', ?)""", (order_id, ts))
    conn.commit()


def auto_timeouts(conn, now=None, created_since=None):
    """Cancel unpaid orders older than 15 min and PAID orders not accepted within 10 min."""
    ts = now_str(now)
    cur = _dt(ts)
    cancelled = 0
    cond = " AND created_at >= ?" if created_since else ""
    args = (created_since,) if created_since else ()
    rows = conn.execute("SELECT * FROM orders WHERE status = 'CREATED'" + cond, args).fetchall()
    for o in rows:
        if cur - _dt(o["created_at"]) > timedelta(minutes=UNPAID_WINDOW_MIN):
            try:
                cancel_order(conn, o["order_id"], "SYSTEM", now=ts)
                cancelled += 1
            except ValueError:
                pass
    rows = conn.execute("SELECT * FROM orders WHERE status = 'PAID'" + cond, args).fetchall()
    for o in rows:
        if o["paid_at"] and cur - _dt(o["paid_at"]) > timedelta(minutes=ACCEPT_WINDOW_MIN):
            try:
                cancel_order(conn, o["order_id"], "SYSTEM", now=ts)
                cancelled += 1
            except ValueError:
                pass
    return cancelled


def stats(conn, campus_id=None, day=None, meal=None):
    base = "FROM orders o LEFT JOIN delivery d ON d.order_id = o.order_id"
    where = ["o.status = 'COMPLETED'"]
    args = []
    if campus_id:
        where.append("o.order_campus_id = ?")
        args.append(campus_id)
    if day:
        where.append("substr(o.created_at, 1, 10) = ?")
        args.append(day)
    if meal and meal != "全部":
        meal_expr = ("CASE WHEN time(o.created_at)>='06:00:00' AND time(o.created_at)<'10:00:00' THEN '早餐' "
                     "WHEN time(o.created_at)>='10:00:00' AND time(o.created_at)<'14:00:00' THEN '午餐' "
                     "WHEN time(o.created_at)>='17:00:00' AND time(o.created_at)<'21:00:00' THEN '晚餐' "
                     "ELSE '其他' END")
        where.append(f"({meal_expr}) = ?")
        args.append(meal)
    w = " AND ".join(where)
    orders = conn.execute(f"SELECT COUNT(*) AS n {base} WHERE {w}", args).fetchone()["n"]
    items = conn.execute(
        f"SELECT COALESCE(SUM(i.quantity), 0) AS n {base} "
        f"JOIN order_item i ON i.order_id = o.order_id WHERE {w}", args).fetchone()["n"]
    top = conn.execute(
        f"SELECT i.dish_id, i.dish_name_snapshot AS name, SUM(i.quantity) AS qty {base} "
        f"JOIN order_item i ON i.order_id = o.order_id WHERE {w} "
        f"GROUP BY i.dish_id, i.dish_name_snapshot ORDER BY qty DESC, i.dish_id LIMIT 5", args).fetchall()
    avg_row = conn.execute(
        f"SELECT AVG((julianday(d.delivered_at) - julianday(d.picked_up_at)) * 1440.0) AS m {base} "
        f"WHERE {w} AND d.picked_up_at IS NOT NULL AND d.delivered_at IS NOT NULL", args).fetchone()
    delay = conn.execute(
        f"SELECT SUM(CASE WHEN d.delivered_at > d.promised_delivery_at THEN 1 ELSE 0 END) AS late, "
        f"SUM(CASE WHEN d.promised_delivery_at IS NOT NULL AND d.delivered_at IS NOT NULL THEN 1 ELSE 0 END) AS denom "
        f"{base} WHERE {w}", args).fetchone()
    denom = delay["denom"] or 0
    return {
        "orders": orders,
        "items": items,
        "top": top,
        "avg_delivery": avg_row["m"],
        "late": delay["late"] or 0,
        "delay_denom": denom,
        "delay_rate": (delay["late"] / denom * 100) if denom else None,
    }


def timeline(conn, order_id):
    return conn.execute("""
        SELECT e.occurred_at, e.from_status, e.to_status, e.actor_id, e.reason
        FROM order_status_event e WHERE e.order_id = ?
        UNION ALL
        SELECT da.assigned_at, NULL, 'ASSIGNED', da.courier_id, NULL
        FROM delivery_assignment da WHERE da.order_id = ?
        ORDER BY 1
    """, (order_id, order_id)).fetchall()
