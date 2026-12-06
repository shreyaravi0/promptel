-- PromptOpt sample database (TPC-H flavoured, self-contained, deterministic).
--
-- Run as a superuser against an empty database, e.g.:
--   psql -U promptopt_admin -d promptopt_sample -f database/init.sql
--
-- Data is generated with arithmetic on generate_series() (no random()), so every
-- load produces identical rows. This keeps experiments reproducible.
--
-- Deliberate properties used by the demo queries:
--   * NULLs        : customer.c_segment, customer.c_phone, lineitem.l_discount
--   * Duplicates   : many orders per customer, many lines per product
--   * Customers with no orders (c_custkey > 4800) for NOT IN / NOT EXISTS demos
--   * Missing secondary indexes on join/filter columns, so rewrites can matter

DROP TABLE IF EXISTS lineitem CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS product CASCADE;
DROP TABLE IF EXISTS customer CASCADE;
DROP TABLE IF EXISTS supplier CASCADE;

CREATE TABLE supplier (
    s_suppkey   integer PRIMARY KEY,
    s_name      text NOT NULL,
    s_nation    text,
    s_acctbal   numeric(12,2),
    s_phone     text
);

CREATE TABLE product (
    p_productkey  integer PRIMARY KEY,
    p_name        text NOT NULL,
    p_brand       text,
    p_type        text,
    p_size        integer,
    p_retailprice numeric(12,2),
    p_suppkey     integer REFERENCES supplier (s_suppkey)
);

CREATE TABLE customer (
    c_custkey  integer PRIMARY KEY,
    c_name     text NOT NULL,
    c_nation   text,
    c_segment  text,            -- NULL for some rows
    c_acctbal  numeric(12,2),
    c_phone    text             -- NULL for some rows
);

CREATE TABLE orders (
    o_orderkey   integer PRIMARY KEY,
    o_custkey    integer REFERENCES customer (c_custkey),
    o_status     char(1),
    o_totalprice numeric(12,2),
    o_orderdate  date,
    o_priority   text,
    o_comment    text
);

CREATE TABLE lineitem (
    l_orderkey      integer REFERENCES orders (o_orderkey),
    l_linenumber    integer,
    l_productkey    integer REFERENCES product (p_productkey),
    l_quantity      numeric(12,2),
    l_extendedprice numeric(12,2),
    l_discount      numeric(4,2),   -- NULL for some rows
    l_tax           numeric(4,2),
    l_returnflag    char(1),
    l_shipdate      date,
    PRIMARY KEY (l_orderkey, l_linenumber)
);

-- ---------------------------------------------------------------- data
INSERT INTO supplier
SELECT i,
       'Supplier#' || lpad(i::text, 5, '0'),
       (ARRAY['INDIA','FRANCE','BRAZIL','JAPAN','KENYA','CANADA','PERU','EGYPT'])[(i % 8) + 1],
       ((i * 131) % 1000000) / 100.0 - 500,
       '10-' || lpad(((i * 7919) % 1000)::text, 3, '0') || '-' || lpad(((i * 104729) % 10000)::text, 4, '0')
FROM generate_series(1, 200) AS i;

INSERT INTO product
SELECT i,
       'Product#' || lpad(i::text, 5, '0'),
       'Brand#' || ((i % 25) + 1),
       (ARRAY['STANDARD','SMALL','MEDIUM','LARGE','ECONOMY','PROMO'])[(i % 6) + 1],
       (i % 50) + 1,
       ((i * 37) % 200000) / 100.0 + 5,
       ((i * 7) % 200) + 1
FROM generate_series(1, 1000) AS i;

INSERT INTO customer
SELECT i,
       'Customer#' || lpad(i::text, 6, '0'),
       (ARRAY['INDIA','FRANCE','BRAZIL','JAPAN','KENYA','CANADA','PERU','EGYPT'])[(i % 8) + 1],
       CASE WHEN i % 23 = 0 THEN NULL
            ELSE (ARRAY['AUTOMOBILE','BUILDING','FURNITURE','MACHINERY','HOUSEHOLD'])[(i % 5) + 1] END,
       ((i * 173) % 1000000) / 100.0 - 999,
       CASE WHEN i % 17 = 0 THEN NULL
            ELSE '20-' || lpad(((i * 7907) % 1000)::text, 3, '0') || '-' || lpad(((i * 10007) % 10000)::text, 4, '0') END
FROM generate_series(1, 5000) AS i;

-- Customers 4801..5000 never place orders.
INSERT INTO orders
SELECT i,
       ((i * 37) % 4800) + 1,
       (ARRAY['O','F','P'])[(i % 3) + 1]::char(1),
       ((i * 97) % 10000000) / 100.0 + 10,
       DATE '2020-01-01' + ((i * 13) % 1500),
       (ARRAY['1-URGENT','2-HIGH','3-MEDIUM','4-NOT SPECIFIED','5-LOW'])[(i % 5) + 1],
       'order comment ' || (i % 100)
FROM generate_series(1, 50000) AS i;

INSERT INTO lineitem
SELECT o.i,
       l.n,
       ((o.i * l.n * 31) % 1000) + 1,
       (o.i % 50) + 1,
       (((o.i * 53 + l.n * 17) % 1000000) / 100.0) + 1,
       CASE WHEN o.i % 19 = 0 THEN NULL ELSE (o.i % 11) / 100.0 END,
       (o.i % 9) / 100.0,
       (ARRAY['R','A','N'])[((o.i + l.n) % 3) + 1]::char(1),
       DATE '2020-01-01' + ((o.i * 13) % 1500) + (l.n * 3)
FROM generate_series(1, 50000) AS o(i)
CROSS JOIN generate_series(1, 4) AS l(n)
WHERE (o.i + l.n) % 5 <> 0;

-- Only one secondary index on purpose; rewrites have room to matter.
CREATE INDEX idx_orders_orderdate ON orders (o_orderdate);

ANALYZE;

-- ------------------------------------------------- least-privilege account
-- The application connects as promptopt_ro. CHANGE THE PASSWORD outside a demo.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'promptopt_ro') THEN
        CREATE ROLE promptopt_ro LOGIN PASSWORD 'promptopt_ro'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$$;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO promptopt_ro', current_database());
    EXECUTE format('ALTER ROLE promptopt_ro IN DATABASE %I SET default_transaction_read_only = on', current_database());
    EXECUTE format('ALTER ROLE promptopt_ro IN DATABASE %I SET statement_timeout = ''30s''', current_database());
    EXECUTE format('ALTER ROLE promptopt_ro IN DATABASE %I SET idle_in_transaction_session_timeout = ''15min''', current_database());
    EXECUTE format('ALTER ROLE promptopt_ro IN DATABASE %I SET temp_file_limit = ''512MB''', current_database());
END
$$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM promptopt_ro;
GRANT USAGE ON SCHEMA public TO promptopt_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO promptopt_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO promptopt_ro;
