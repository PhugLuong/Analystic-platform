"""Build the exemplar database from UCI Online Retail II (CC BY 4.0) — task T23b.

Input: raw.duckdb from load.py (both sheets, all VARCHAR). Output: three tables.
- Sheets overlap on 2010-12-01..2010-12-09 with identical rows: keep that week from the second sheet only.
- An invoice's lines can differ by one minute or miss the customer: take the earliest time, any customer id,
  the most frequent country.
- invoice_type: 'C' prefix = cancellation, 'A' prefix = bad-debt adjustment, else sale.
- Non-merchandise stock codes (postage, fees, manual, discount, samples, tests, vouchers) are flagged, not removed.
Run: python -I build.py raw.duckdb online_retail.duckdb
"""
import sys

import duckdb

NON_MERCH = ["POST", "DOT", "M", "m", "C2", "C3", "D", "S", "BANK CHARGES", "ADJUST", "ADJUST2", "AMAZONFEE",
             "CRUK", "TEST001", "TEST002", "B", "GIFT"]

raw_path, out_path = sys.argv[1], sys.argv[2]
con = duckdb.connect(out_path)
con.execute(f"ATTACH '{raw_path}' AS src (READ_ONLY)")
con.execute("""
CREATE OR REPLACE TEMP TABLE lines AS
SELECT trim(Invoice) AS invoice_no, trim(StockCode) AS stock_code, nullif(trim(Description), '') AS description,
       CAST(Quantity AS INTEGER) AS quantity, CAST(Price AS DECIMAL(12, 2)) AS unit_price,
       nullif(trim("Customer ID"), '') AS customer_id, trim(Country) AS country,
       TIMESTAMP '1899-12-30' + to_microseconds(CAST(round(CAST(InvoiceDate AS DOUBLE) * 86400) * 1e6 AS BIGINT)) AS ts,
       sheet
FROM src.raw
""")
con.execute("DELETE FROM lines WHERE sheet = 'Year 2009-2010' AND ts >= TIMESTAMP '2010-12-01'")
con.execute("""
CREATE OR REPLACE TABLE invoices AS
SELECT invoice_no, min(ts) AS invoice_date, any_value(customer_id) AS customer_id, mode(country) AS country,
       CASE WHEN invoice_no LIKE 'C%' THEN 'cancellation' WHEN invoice_no LIKE 'A%' THEN 'adjustment'
            ELSE 'sale' END AS invoice_type
FROM lines GROUP BY invoice_no ORDER BY invoice_date, invoice_no
""")
con.execute("""
CREATE OR REPLACE TABLE invoice_lines AS
SELECT invoice_no, stock_code, quantity, unit_price FROM lines ORDER BY ts, invoice_no
""")
non_merch = ", ".join(f"'{code}'" for code in NON_MERCH)
con.execute(f"""
CREATE OR REPLACE TABLE products AS
WITH named AS (
  SELECT stock_code, description, count(*) AS n, max(unit_price > 0)::INT AS priced
  FROM lines WHERE description IS NOT NULL GROUP BY 1, 2)
SELECT codes.stock_code,
       (SELECT description FROM named WHERE named.stock_code = codes.stock_code
        ORDER BY priced DESC, n DESC, description LIMIT 1) AS description,
       codes.stock_code NOT IN ({non_merch}) AND codes.stock_code NOT LIKE 'gift%' AS is_merchandise
FROM (SELECT DISTINCT stock_code FROM lines) codes ORDER BY 1
""")
for table in ["invoices", "invoice_lines", "products"]:
    print(table, con.execute(f"SELECT count(*) FROM {table}").fetchone())
print(con.execute("SELECT invoice_type, count(*) FROM invoices GROUP BY 1 ORDER BY 1").fetchall())
print(con.execute("SELECT is_merchandise, count(*) FROM products GROUP BY 1").fetchall())
print(con.execute("SELECT count(*) FROM products WHERE description IS NULL").fetchall())
print(con.execute("SELECT min(invoice_date), max(invoice_date), count(DISTINCT customer_id), count(DISTINCT country)"
                  " FROM invoices").fetchall())
con.execute("DETACH src")
con.close()
