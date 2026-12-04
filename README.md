# 校园跨校区餐饮与配送管理系统

DSC5003 Track 1 课程项目。一个围绕 SQLite 关系数据库的小型全栈应用：学生跨校区点餐、商家接单与库存、配送员取送、管理员按校区和餐段看统计。

A small full-stack demo built around a relational database (SQLite). Students order across campuses, merchants accept orders and keep stock, couriers pick up and deliver, and the admin page reports orders, dishes, delivery time and delay rate.

## 功能

- **学生**：按校区浏览商家与菜单，加入购物车，提交订单（锁库存），模拟支付，取消订单，查看订单时间线与配送承诺。
- **商家**：查看 PAID 订单并接单（10 分钟窗口），查看已接单列表，运行超时检查（未支付 15 分钟 / 未接单 10 分钟自动取消）。
- **配送员**：领取待分配任务，取餐（写入承诺送达时间），送达。
- **管理员**：按校区/日期统计完成订单、菜品份数、热门 Top 5、平均配送时长、延误率；SQL 控制台可执行查询并查看 `EXPLAIN QUERY PLAN`。

## 技术栈

- Python 3.10+，Streamlit（前端），SQLite 3（存储）
- 业务规则集中在 `core/service.py`，所有状态变更走同一层
- 数据库 schema 与样例数据来自组员 2 号的设计（`db/schema.sql`、`db/sample.sql`）
- 单元测试用标准库 `unittest`

## 目录结构

```
DSC5003-Project/
├── app.py                  # Streamlit 页面（四个角色）
├── core/
│   ├── db.py               # 连接与初始化
│   └── service.py          # 下单、库存、接单、配送、统计等业务规则
├── db/
│   ├── schema.sql          # 9 张表、约束、索引、视图
│   └── sample.sql          # 统一样例订单 O20261204-0001
├── scripts/
│   ├── init_db.py          # 建库 + 样例 + 演示数据
│   ├── seed_demo.py        # 生成 17 笔演示订单（完成/取消/在途）
│   └── benchmark.py        # 查询计时与 EXPLAIN QUERY PLAN
├── tests/
│   └── test_rules.py       # 库存、取消、承诺时间、统计的单元测试
├── requirements.txt
└── README.md
```

## 快速开始

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python scripts/init_db.py        # 建 data/canteen.db，写入样例与演示数据
streamlit run app.py             # 浏览器打开 http://localhost:8501
```

演示日期固定为 **2026-12-04**，左侧栏切换四种身份。每次重新运行 scripts/init_db.py 会把库存和订单重置到初始状态；桌面启动脚本会自动做这件事，并先停掉 8501 上的旧进程。演示时钟按倍速自动前进（默认 5x，可调 1/5/10/60），未支付 15 分钟、未接单 10 分钟的超时规则会在运行中自动触发，不需要手动操作。

## 演示账号

| 角色 | 账号 | 说明 |
|---|---|---|
| 学生 | S1001 / S1002 / S1003 / S1004 / S1005 | S1001 为样例学生（东校区） |
| 商家 | U2001（食堂·东苑）/ U2002（北苑面馆）/ U2003（川味小馆） | 各自管理一家店 |
| 配送员 | C3007 / C3008 / C3009 | 取餐、送达 |
| 管理员 | A0001 | 统计与 SQL 控制台 |

## 业务规则

- 订单状态只有 7 个：`CREATED → PAID → ACCEPTED → PICKED_UP → DELIVERED → COMPLETED`，以及 `CANCELLED`。
- 下单在 `BEGIN IMMEDIATE` 事务内扣减当日库存并写 `RESERVE` 流水；支付不重复扣减。
- 商家 10 分钟未接单（自 `paid_at`）自动取消；未支付 15 分钟自动取消；取消按原 `stock_date` 回补并写 `RELEASE`。
- 接单前学生可取消，接单后需商家同意，取餐后不可取消。
- 承诺送达时间 = 取餐时间 + 15 分钟，取餐时一次固化；`delivered_at > promised_delivery_at` 才算延误。
- 统计只算 `COMPLETED`；按 **下单校区** 与 **下单时间** 归属；餐段 06–10 / 10–14 / 17–21 / 其他；订单数与菜品份数分开展示；没有承诺时间的订单不进入延误率分母。

## 数据库设计

- 9 张表：`campus`、`app_user`、`merchant`、`dish`、`daily_stock`、`orders`、`order_item`、`inventory_event`、`delivery`、`delivery_assignment`、`order_status_event`。
- 关键约束：`status` 的 7 值 `CHECK`；`quantity > 0`；`available >= 0`；`delivered_at >= picked_up_at`；`(order_id, merchant_id)` 复合外键保证一单只含同一商家的菜品；`(order_id, dish_id, event_type)` 唯一约束防止重复回补。
- 索引：`idx_orders_stats(status, order_campus_id, created_at)`、`idx_orders_timeout(status, paid_at)`、`idx_status_order_time(time, order_id)`、`idx_assignment_order(order_id, assigned_at)`。
- 视图：`v_completed_order`，每单一行，供统计与延误查询。

## 查询评估

```bash
python scripts/benchmark.py
```

对三条统计查询输出 `EXPLAIN QUERY PLAN` 与实际耗时（毫秒，多次运行取均值）。演示数据只有十几笔订单，耗时只能说明查询路径，**不能**据此宣称大规模性能。

## 五号的统计查询

db/stats_queries.sql 是组员 5 号提交的三条只读查询：Q1 指标卡片、Q2 热门菜品、Q3 校区 × 日期 × 餐段汇总。参数写在各查询的 params CTE 里（默认东校区、2026-12-04、全部时段），可直接在 SQLite 中运行，与本应用管理页的口径一致。

## 测试

```bash
python -m unittest discover -s tests -v
```

覆盖：下单扣库存、取消回补、取餐后禁止取消、承诺时间与延误判定、统计只含完成订单。

## 常见问题

- **第一次运行提示 Email:** 直接回车跳过，不需要填邮箱。
- **端口 8501 被占用**：streamlit run app.py --server.port 8502。
- **python 命令打不开（Windows 应用商店）**：用 py -3 代替 python，或安装 python.org 版本时勾选 Add to PATH。
- **没有数据 / 页面空白**：先运行 python scripts/init_db.py 生成 data/canteen.db（该文件不在仓库里）。
- **重新开始演示**：再运行一次 python scripts/init_db.py 会重置为初始 17 笔订单。

## 已知限制

- 单机 SQLite，无并发压力测试；真实部署需换 PostgreSQL/MySQL 并加连接池。
- 无真实支付、评价、推荐、地图；支付为模拟状态。
- 演示数据为合成数据，不代表真实校园流量。
- 统计页面为演示级，未做大数据量下的索引调优。

## 团队分工

| 成员 | 负责 |
|---|---|
| 1 号 | 需求、状态机、口径裁决、整合与前端 |
| 2 号 | ER 图、schema、约束、样例数据 |
| 3 号 | 下单、库存、取消规则与测试 |
| 4 号 | 配送流程、状态更新、延误查询 |
| 5 号 | 统计指标、分组口径、索引评估 |

## 链接

- 代码仓库：https://github.com/Crownslayer7/DSC5003-Project
- 演示视频：https://1drv.ms/v/c/1f528ab3eee44d13/IQCqtnNvl2ZlR6Z9vfwvPpZwAfgM0K0TjXoOwT3eTXcElIs?e=Fx3egs
