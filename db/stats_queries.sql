-- SQLite 3；只读统计查询，不修改2号表结构或业务数据。
-- 先在新库运行2号schema.sql和sample.sql，再逐条执行本文件Q1至Q3。
-- 每条查询各有params：校区NULL表示全部；时段可选全部/早餐/午餐/晚餐/其他。
-- 三条查询须使用相同参数。时间为北京时间，下限包含、上限不包含。

-- Q1 指标卡片
WITH params AS (
 SELECT '2026-12-04 00:00:00' AS start_at,
        '2026-12-05 00:00:00' AS end_at,
        'E' AS campus_filter, '全部' AS meal_filter
), classified AS (
 SELECT v.*, CASE
  WHEN time(created_at)>='06:00:00' AND time(created_at)<'10:00:00' THEN '早餐'
  WHEN time(created_at)>='10:00:00' AND time(created_at)<'14:00:00' THEN '午餐'
  WHEN time(created_at)>='17:00:00' AND time(created_at)<'21:00:00' THEN '晚餐'
  ELSE '其他' END AS meal
 FROM v_completed_order v
), filtered AS (
 SELECT c.* FROM classified c CROSS JOIN params p
 WHERE c.created_at>=p.start_at AND c.created_at<p.end_at
   AND (p.campus_filter IS NULL OR c.order_campus_id=p.campus_filter)
   AND (p.meal_filter='全部' OR c.meal=p.meal_filter)
)
SELECT COUNT(*) AS completed_orders,
 (SELECT COALESCE(SUM(i.quantity),0) FROM order_item i JOIN filtered f USING(order_id)) AS portions,
 ROUND(AVG(delivery_minutes),1) AS avg_delivery_minutes,
 COUNT(delivery_minutes) AS valid_delivery_orders,
 COUNT(*)-COUNT(delivery_minutes) AS invalid_delivery_orders,
 COUNT(is_late) AS determinable_orders,
 COALESCE(SUM(is_late),0) AS late_orders,
 COUNT(*)-COUNT(is_late) AS undeterminable_orders,
 ROUND(AVG(is_late)*100.0,1) AS late_percent
FROM filtered;

-- Q2 热门菜品前五
WITH params AS (
 SELECT '2026-12-04 00:00:00' AS start_at,
        '2026-12-05 00:00:00' AS end_at,
        'E' AS campus_filter, '全部' AS meal_filter
), classified AS (
 SELECT v.*, CASE
  WHEN time(created_at)>='06:00:00' AND time(created_at)<'10:00:00' THEN '早餐'
  WHEN time(created_at)>='10:00:00' AND time(created_at)<'14:00:00' THEN '午餐'
  WHEN time(created_at)>='17:00:00' AND time(created_at)<'21:00:00' THEN '晚餐'
  ELSE '其他' END AS meal
 FROM v_completed_order v
), filtered AS (
 SELECT c.* FROM classified c CROSS JOIN params p
 WHERE c.created_at>=p.start_at AND c.created_at<p.end_at
   AND (p.campus_filter IS NULL OR c.order_campus_id=p.campus_filter)
   AND (p.meal_filter='全部' OR c.meal=p.meal_filter)
)
SELECT i.dish_id,d.name AS dish_name,m.name AS merchant_name,SUM(i.quantity) AS portions
FROM filtered f JOIN order_item i USING(order_id)
JOIN dish d ON d.dish_id=i.dish_id JOIN merchant m ON m.merchant_id=d.merchant_id
GROUP BY i.dish_id,d.name,m.name ORDER BY portions DESC,i.dish_id ASC LIMIT 5;

-- Q3 校区日期时段汇总
WITH params AS (
 SELECT '2026-12-04 00:00:00' AS start_at,
        '2026-12-05 00:00:00' AS end_at,
        'E' AS campus_filter, '全部' AS meal_filter
), classified AS (
 SELECT v.*, CASE
  WHEN time(created_at)>='06:00:00' AND time(created_at)<'10:00:00' THEN '早餐'
  WHEN time(created_at)>='10:00:00' AND time(created_at)<'14:00:00' THEN '午餐'
  WHEN time(created_at)>='17:00:00' AND time(created_at)<'21:00:00' THEN '晚餐'
  ELSE '其他' END AS meal
 FROM v_completed_order v
), filtered AS (
 SELECT c.* FROM classified c CROSS JOIN params p
 WHERE c.created_at>=p.start_at AND c.created_at<p.end_at
   AND (p.campus_filter IS NULL OR c.order_campus_id=p.campus_filter)
   AND (p.meal_filter='全部' OR c.meal=p.meal_filter)
)
, per_order AS (
 SELECT order_id,SUM(quantity) AS portions FROM order_item GROUP BY order_id
)
SELECT f.order_campus_id,f.campus_name,date(f.created_at) AS order_date,f.meal,
 COUNT(*) AS completed_orders,COALESCE(SUM(i.portions),0) AS portions,
 ROUND(AVG(f.delivery_minutes),1) AS avg_delivery_minutes,
 COUNT(f.is_late) AS determinable_orders,COUNT(*)-COUNT(f.is_late) AS undeterminable_orders,
 ROUND(AVG(f.is_late)*100.0,1) AS late_percent
FROM filtered f LEFT JOIN per_order i USING(order_id)
GROUP BY f.order_campus_id,f.campus_name,date(f.created_at),f.meal
ORDER BY order_date,f.order_campus_id,CASE f.meal WHEN '早餐' THEN 1 WHEN '午餐' THEN 2 WHEN '晚餐' THEN 3 ELSE 4 END;

