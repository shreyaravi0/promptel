-- Sample workload for PromptOpt experiments (TPC-H flavoured)
-- Use split_sql_file() from backend.utils.sql_utils to parse this.

-- name: simple_filter
SELECT s_name, s_address
FROM supplier
WHERE s_nationkey = 5
ORDER BY s_name;

-- name: simple_aggregation
SELECT COUNT(*), AVG(o_totalprice)
FROM orders
WHERE o_orderdate >= '1995-01-01'
  AND o_orderdate < '1996-01-01';

-- name: two_table_join
SELECT c.c_name, SUM(o.o_totalprice) AS total_spent
FROM customer c
JOIN orders o ON o.customer_id = c.c_custkey
WHERE c.c_segment = 'BUILDING'
GROUP BY c.c_name
ORDER BY total_spent DESC
LIMIT 20;

-- name: in_subquery
SELECT p_name, p_retailprice
FROM product
WHERE p_partkey IN (
    SELECT l_partkey
    FROM lineitem
    WHERE l_quantity > 40
)
ORDER BY p_retailprice DESC;

-- name: correlated_exists
SELECT c.c_name, c.c_phone
FROM customer c
WHERE EXISTS (
    SELECT 1 FROM orders o
    WHERE o.customer_id = c.c_custkey
      AND o.o_totalprice > 200000
)
ORDER BY c.c_name;

-- name: multi_join_aggregation
SELECT s.s_name,
       COUNT(DISTINCT o.o_orderkey) AS order_count,
       SUM(l.l_extendedprice * (1 - l.l_discount)) AS revenue
FROM supplier s
JOIN lineitem l ON l.l_suppkey = s.s_suppkey
JOIN orders o ON o.o_orderkey = l.l_orderkey
WHERE o.o_orderdate >= '1995-01-01'
  AND o.o_orderdate < '1996-01-01'
GROUP BY s.s_name
ORDER BY revenue DESC
LIMIT 10;

-- name: complex_window
SELECT c_segment,
       o_orderdate,
       o_totalprice,
       AVG(o_totalprice) OVER (PARTITION BY c_segment ORDER BY o_orderdate ROWS BETWEEN 30 PRECEDING AND CURRENT ROW) AS moving_avg
FROM customer c
JOIN orders o ON o.customer_id = c.c_custkey
WHERE c.c_segment IS NOT NULL
ORDER BY c_segment, o_orderdate;

-- name: complex_cte_having
WITH order_summary AS (
    SELECT customer_id,
           COUNT(*) AS order_count,
           SUM(o_totalprice) AS total_value
    FROM orders
    GROUP BY customer_id
    HAVING COUNT(*) > 5
)
SELECT c.c_name, c.c_segment, os.order_count, os.total_value,
       RANK() OVER (PARTITION BY c.c_segment ORDER BY os.total_value DESC) AS segment_rank
FROM order_summary os
JOIN customer c ON c.c_custkey = os.customer_id
WHERE c.c_segment IS NOT NULL
ORDER BY c.c_segment, segment_rank;



#CHOOOSE THIS
SELECT c.c_segment,
       o.o_orderdate,
       o.o_totalprice,
       AVG(o.o_totalprice) OVER (
           PARTITION BY c.c_segment
           ORDER BY o.o_orderdate, o.o_orderkey
           ROWS BETWEEN 30 PRECEDING AND CURRENT ROW
       ) AS moving_avg
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_segment IS NOT NULL
ORDER BY c.c_segment, o.o_orderdate, o.o_orderkey;