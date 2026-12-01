# Query evaluation

| query | avg ms |
|---|---:|
| completed_by_campus_day | 0.036 |

## completed_by_campus_day

```sql
        SELECT o.order_campus_id, COUNT(*) AS orders
        FROM orders o
        WHERE o.status='COMPLETED' AND substr(o.created_at,1,10)='2026-12-04'
        GROUP BY o.order_campus_id```

```
{'id': 6, 'parent': 0, 'notused': 54, 'detail': 'SEARCH o USING COVERING INDEX idx_orders_stats (status=?)'}
```

| top_dishes | 0.039 |

## top_dishes

```sql
        SELECT i.dish_id, i.dish_name_snapshot, SUM(i.quantity) AS qty
        FROM orders o JOIN order_item i ON i.order_id=o.order_id
        WHERE o.status='COMPLETED'
        GROUP BY i.dish_id, i.dish_name_snapshot
        ORDER BY qty DESC LIMIT 5```

```
{'id': 11, 'parent': 0, 'notused': 62, 'detail': 'SEARCH o USING INDEX idx_orders_timeout (status=?)'}
{'id': 16, 'parent': 0, 'notused': 62, 'detail': 'SEARCH i USING INDEX sqlite_autoindex_order_item_1 (order_id=?)'}
{'id': 22, 'parent': 0, 'notused': 0, 'detail': 'USE TEMP B-TREE FOR GROUP BY'}
{'id': 68, 'parent': 0, 'notused': 0, 'detail': 'USE TEMP B-TREE FOR ORDER BY'}
```

| late_orders | 0.031 |

## late_orders

```sql
        SELECT o.order_id, o.order_campus_id, d.delivered_at, d.promised_delivery_at
        FROM orders o JOIN delivery d ON d.order_id=o.order_id
        WHERE o.status='COMPLETED' AND d.delivered_at > d.promised_delivery_at```

```
{'id': 5, 'parent': 0, 'notused': 62, 'detail': 'SEARCH o USING INDEX idx_orders_timeout (status=?)'}
{'id': 10, 'parent': 0, 'notused': 46, 'detail': 'SEARCH d USING INDEX sqlite_autoindex_delivery_1 (order_id=?)'}
```
