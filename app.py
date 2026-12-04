"""Streamlit front-end for the cross-campus canteen demo.

Run:  streamlit run app.py
Four roles: student, merchant, courier, admin. All writes go through core.service,
so the business rules are the same as in the tests.
"""
import time
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from core import db, service

DEMO_DATE = "2026-12-04"
DEMO_START = f"{DEMO_DATE} 12:10:00"

st.set_page_config(page_title="校园跨校区餐饮与配送", page_icon="🍱", layout="wide")

if "conn" not in st.session_state:
    st.session_state.conn = db.connect()
conn = st.session_state.conn

if "cart" not in st.session_state:
    st.session_state.cart = {}

if "base_wall" not in st.session_state:
    st.session_state.base_wall = time.time()
    st.session_state.base_time = DEMO_START
    st.session_state.speed = 5


def current_demo_time():
    """Demo clock = start time + real elapsed seconds x speed."""
    elapsed = (time.time() - st.session_state.base_wall) * st.session_state.speed
    return (datetime.strptime(st.session_state.base_time, service.FMT)
            + timedelta(seconds=elapsed)).strftime(service.FMT)


def act_time(ref=None, minutes=1):
    """Action time: current demo time, but never earlier than the previous step + 1 minute."""
    base = datetime.strptime(current_demo_time(), service.FMT)
    if ref:
        base = max(base, datetime.strptime(ref, service.FMT) + timedelta(minutes=minutes))
    return base.strftime(service.FMT)


def q(sql, args=()):
    return conn.execute(sql, args).fetchall()


def as_df(rows, cols=None):
    if not rows:
        return pd.DataFrame(columns=cols or [])
    df = pd.DataFrame([dict(r) for r in rows])
    return df[cols] if cols else df


def campuses():
    return q("SELECT campus_id, name FROM campus ORDER BY campus_id")


def students():
    return q("SELECT user_id, name FROM app_user WHERE role='STUDENT' ORDER BY user_id")


def managers():
    return q("""SELECT u.user_id, u.name, m.merchant_id, m.name AS merchant_name, m.campus_id
                FROM app_user u JOIN merchant m ON m.manager_id = u.user_id
                WHERE u.role='MERCHANT' ORDER BY m.merchant_id""")


def couriers():
    return q("SELECT user_id, name FROM app_user WHERE role='COURIER' ORDER BY user_id")


st.sidebar.title("🍱 跨校区餐饮与配送")
speed = st.sidebar.select_slider("演示倍速", options=[1, 5, 10, 60], value=st.session_state.speed)
if speed != st.session_state.speed:
    st.session_state.base_time = current_demo_time()
    st.session_state.base_wall = time.time()
    st.session_state.speed = speed


@st.fragment(run_every=2)
def demo_ticker():
    n = service.auto_timeouts(conn, now=current_demo_time(), created_since=DEMO_START)
    st.sidebar.caption(f"演示时间 {current_demo_time()[11:19]} · {st.session_state.speed}x"
                       + (f" · 自动取消 {n} 单" if n else ""))
    if n:
        st.rerun(scope="app")


demo_ticker()
role = st.sidebar.radio("切换身份", ["学生", "商家", "配送员", "管理员"], horizontal=False)

st.sidebar.markdown("---")
st.sidebar.caption("业务规则：7 个状态；下单锁库存；接单 10 分钟；取餐后禁取消；承诺 = 取餐 + 15 分钟。")

# ---------------------------------------------------------------- student
if role == "学生":
    users = students()
    pick = st.sidebar.selectbox("选择学生", [f"{u['user_id']} {u['name']}" for u in users])
    sid = pick.split()[0]
    st.header("学生端：浏览、下单、追踪")

    c1, c2 = st.columns([1, 2])
    with c1:
        camp = st.selectbox("取餐校区", [f"{c['campus_id']} {c['name']}" for c in campuses()])
        campus_id = camp.split()[0]
    with c2:
        ms = q("""SELECT m.merchant_id, m.name, m.campus_id, c.name AS campus_name
                  FROM merchant m JOIN campus c ON c.campus_id=m.campus_id ORDER BY m.merchant_id""")
        m_pick = st.selectbox("选择商家（可跨校区）",
                              [f"{m['merchant_id']} {m['name']} · {m['campus_name']}" for m in ms])
        mid = m_pick.split()[0]

    dishes = service.menu(conn, mid, DEMO_DATE)
    st.subheader("今日菜单")
    st.dataframe(pd.DataFrame([dict(d) for d in dishes]).rename(
        columns={"dish_id": "菜品号", "name": "名称", "price_cents": "单价(分)", "available": "余量"}),
        use_container_width=True, hide_index=True)

    st.subheader("加入购物车")
    add_cols = st.columns(min(4, len(dishes)) or 1)
    for i, d in enumerate(dishes):
        with add_cols[i % len(add_cols)]:
            qty = st.number_input(f"{d['name']} ×", min_value=0, max_value=int(d["available"]),
                                  value=0, key=f"qty_{mid}_{d['dish_id']}")
            if st.button("加入", key=f"add_{mid}_{d['dish_id']}"):
                if qty > 0:
                    st.session_state.cart[d["dish_id"]] = st.session_state.cart.get(d["dish_id"], 0) + int(qty)
                    st.success(f"已加入 {d['name']} ×{qty}")
    if st.session_state.cart:
        cart_rows = []
        total = 0
        for dish_id, n in st.session_state.cart.items():
            d = q("SELECT name, price_cents FROM dish WHERE dish_id=?", (dish_id,))[0]
            total += d["price_cents"] * n
            cart_rows.append({"菜品": d["name"], "数量": n, "小计(分)": d["price_cents"] * n})
        st.table(pd.DataFrame(cart_rows))
        st.write(f"菜品合计 {total/100:.2f} 元；加配送 6 元 + 打包 2 元 = **{(total+800)/100:.2f} 元**")
        addr = st.text_input("取餐点", value=f"{campus_id}校区取餐点")
        if st.button("提交订单（锁库存）", type="primary"):
            try:
                oid = service.place_order(conn, sid, mid, campus_id, addr,
                                          [(k, v) for k, v in st.session_state.cart.items()], now=current_demo_time())
                st.session_state.cart = {}
                st.session_state.last_order = oid
                st.rerun()
            except ValueError as e:
                st.error(str(e))
    else:
        st.caption("购物车为空。")

    st.markdown("---")
    st.subheader("我的订单")
    mine = q("""SELECT o.order_id, o.status, o.created_at, o.merchant_id, o.order_campus_id,
                       o.delivery_fee_cents + o.packaging_fee_cents AS fees
                FROM orders o WHERE o.student_id=? ORDER BY o.created_at DESC, o.order_id DESC LIMIT 12""", (sid,))
    if not mine:
        st.caption("还没有订单。")
    else:
        last = st.session_state.get("last_order")
        if last:
            lo = q("SELECT status, created_at FROM orders WHERE order_id=?", (last,))
            if lo:
                st.info(f"最近下单 {last} · 当前状态 {lo[0]['status']}")
                if lo[0]["status"] == "CREATED":
                    if st.button("立即支付这笔订单", type="primary", key="pay_last"):
                        try:
                            service.pay_order(conn, last, sid, now=act_time(lo[0]["created_at"]))
                            st.rerun()
                        except ValueError as e:
                            st.error(str(e))
        opts = [f"{o['order_id']} · {o['status']}" for o in mine]
        default_idx = 0
        if last:
            for i, opt in enumerate(opts):
                if opt.startswith(last + " · "):
                    default_idx = i
                    break
        sel = st.selectbox("选择订单", opts, index=default_idx)
        oid = sel.split(" · ")[0]
        o = q("SELECT * FROM orders WHERE order_id=?", (oid,))[0]
        d = q("SELECT * FROM delivery WHERE order_id=?", (oid,))
        cols = st.columns(3)
        cols[0].metric("状态", o["status"])
        cols[1].metric("下单校区", o["order_campus_id"])
        cols[2].metric("承诺送达", d[0]["promised_delivery_at"] if d else "—")
        items = q("SELECT dish_name_snapshot, quantity, unit_price_cents FROM order_item WHERE order_id=?", (oid,))
        st.table(pd.DataFrame([dict(i) for i in items]).rename(
            columns={"dish_name_snapshot": "菜品", "quantity": "数量", "unit_price_cents": "单价(分)"}))
        st.markdown("**订单时间线**")
        st.dataframe(as_df(service.timeline(conn, oid), ["occurred_at", "from_status", "to_status", "actor_id"]),
                     use_container_width=True, hide_index=True)
        b1, b2, b3 = st.columns(3)
        if o["status"] == "CREATED" and b1.button("模拟支付", key="pay"):
            try:
                now = act_time(o["created_at"])
                service.pay_order(conn, oid, sid, now=now)
                st.rerun()
            except ValueError as e:
                st.error(str(e))
        if o["status"] in ("CREATED", "PAID") and b2.button("取消订单", key="cancel"):
            try:
                service.cancel_order(conn, oid, "STUDENT", actor_id=sid, now=current_demo_time())
                st.rerun()
            except ValueError as e:
                st.error(str(e))
        if o["status"] == "DELIVERED" and b3.button("确认收货", key="done"):
            try:
                now = act_time(d[0]["delivered_at"])
                service.complete_order(conn, oid, now=now)
                st.rerun()
            except ValueError as e:
                st.error(str(e))

# ---------------------------------------------------------------- merchant
elif role == "商家":
    ms = managers()
    pick = st.sidebar.selectbox("选择商家账号", [f"{m['user_id']} {m['name']}（{m['merchant_name']}）" for m in ms])
    mgr_id = pick.split()[0]
    row = [m for m in ms if m["user_id"] == mgr_id][0]
    mid = row["merchant_id"]
    st.header(f"商家端：{row['merchant_name']}（{row['campus_id']} 校区）")

    if st.button("运行超时检查（未支付 15 分钟 / 未接单 10 分钟）"):
        n = service.auto_timeouts(conn, now=current_demo_time(), created_since=DEMO_START)
        st.info(f"本轮自动取消 {n} 单。")

    paid = q("""SELECT order_id, student_id, created_at, paid_at FROM orders
                WHERE merchant_id=? AND status='PAID' ORDER BY paid_at""", (mid,))
    st.subheader("待接单（PAID）")
    if not paid:
        st.caption("暂无待接单。")
    for o in paid:
        c1, c2 = st.columns([3, 1])
        c1.write(f"{o['order_id']} · 学生 {o['student_id']} · 支付于 {o['paid_at']}")
        if c2.button("接单", key=f"acc_{o['order_id']}"):
            try:
                now = act_time(o["paid_at"])
                service.accept_order(conn, o["order_id"], mgr_id, now=now)
                st.rerun()
            except ValueError as e:
                st.error(str(e))

    acc = q("""SELECT o.order_id, o.accepted_at, d.courier_id FROM orders o
               LEFT JOIN delivery d ON d.order_id=o.order_id
               WHERE o.merchant_id=? AND o.status='ACCEPTED' ORDER BY o.accepted_at""", (mid,))
    st.subheader("已接单（ACCEPTED）")
    st.dataframe(as_df(acc), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------- courier
elif role == "配送员":
    cs = couriers()
    pick = st.sidebar.selectbox("选择配送员", [f"{c['user_id']} {c['name']}" for c in cs])
    cid = pick.split()[0]
    st.header(f"配送端：{cid}")

    pool = q("""SELECT o.order_id, o.merchant_id, o.order_campus_id, o.accepted_at,
                       d.courier_id, d.assigned_at AS assigned_ref
                FROM orders o JOIN delivery d ON d.order_id=o.order_id
                WHERE o.status='ACCEPTED' ORDER BY o.order_id""")
    st.subheader("待分配 / 待取餐")
    for t in pool:
        owner = t["courier_id"] or "未分配"
        c1, c2 = st.columns([3, 1])
        c1.write(f"{t['order_id']} · {t['merchant_id']} → {t['order_campus_id']} · 当前 {owner}")
        if t["courier_id"] == cid:
            if c2.button("取餐", key=f"pick_{t['order_id']}"):
                try:
                    now = act_time(t["accepted_at"])
                    service.pickup_order(conn, t["order_id"], cid, now=now)
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))
        else:
            if c2.button("分配给我", key=f"assign_{t['order_id']}"):
                try:
                    now = act_time(t["assigned_ref"])
                    service.assign_courier(conn, t["order_id"], cid, now=now)
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

    moving = q("""SELECT o.order_id, o.order_campus_id, d.picked_up_at, d.promised_delivery_at
                  FROM orders o JOIN delivery d ON d.order_id=o.order_id
                  WHERE o.status='PICKED_UP' AND d.courier_id=? ORDER BY d.picked_up_at""", (cid,))
    st.subheader("配送中（PICKED_UP）")
    for o in moving:
        c1, c2 = st.columns([3, 1])
        c1.write(f"{o['order_id']} → {o['order_campus_id']} · 承诺 {o['promised_delivery_at']}")
        if c2.button("送达", key=f"del_{o['order_id']}"):
            try:
                now = act_time(o["picked_up_at"])
                service.deliver_order(conn, o["order_id"], cid, now=now)
                st.rerun()
            except ValueError as e:
                st.error(str(e))

# ---------------------------------------------------------------- admin
else:
    st.header("管理端：统计与查询")
    c1, c2, c3 = st.columns(3)
    camp = c1.selectbox("校区", ["全部"] + [f"{c['campus_id']} {c['name']}" for c in campuses()])
    meal = c2.selectbox("餐段", ["全部", "早餐", "午餐", "晚餐", "其他"])
    dates = [r[0] for r in q("SELECT DISTINCT substr(created_at,1,10) d FROM orders ORDER BY d DESC")]
    day = c3.selectbox("日期", ["全部日期"] + dates)
    campus_id = None if camp == "全部" else camp.split()[0]
    s = service.stats(conn, campus_id=campus_id, day=None if day == "全部日期" else day, meal=meal)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("完成订单", s["orders"])
    c2.metric("菜品份数", s["items"])
    c3.metric("平均配送", "—" if s["avg_delivery"] is None else f"{s['avg_delivery']:.1f} 分钟")
    c4.metric("延误率", "—" if s["delay_rate"] is None else f"{s['delay_rate']:.1f}%")
    st.subheader("热门菜品 Top 5")
    st.dataframe(as_df(s["top"], ["dish_id", "name", "qty"]), use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("SQL 控制台（展示查询执行与执行计划）")
    sql = st.text_area("SQL", value="""SELECT o.order_id, o.status, o.order_campus_id,
       ROUND((julianday(d.delivered_at)-julianday(d.picked_up_at))*1440,1) AS minutes,
       CASE WHEN d.delivered_at > d.promised_delivery_at THEN 1 ELSE 0 END AS late
FROM orders o JOIN delivery d ON d.order_id=o.order_id
WHERE o.status='COMPLETED'
ORDER BY o.order_id;""", height=170)
    b1, b2 = st.columns(2)
    if b1.button("执行查询", type="primary"):
        try:
            st.dataframe(as_df(conn.execute(sql).fetchall()), use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(str(e))
    if b2.button("查看执行计划"):
        try:
            plan = conn.execute("EXPLAIN QUERY PLAN " + sql.strip().rstrip(";")).fetchall()
            st.dataframe(as_df(plan), use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(str(e))
