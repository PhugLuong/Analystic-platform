"""Load UCI Online Retail II (xlsx, two sheets) into one raw DuckDB table (T23b). Usage: load.py xlsx out.duckdb"""
import sys
import time

import duckdb

src, out = sys.argv[1], sys.argv[2]
start = time.time()
con = duckdb.connect(out)
con.execute("INSTALL excel; LOAD excel;")
sheets = ["Year 2009-2010", "Year 2010-2011"]
con.execute("DROP TABLE IF EXISTS raw")
for index, sheet in enumerate(sheets):
    select = f"SELECT *, '{sheet}' AS sheet FROM read_xlsx('{src}', sheet='{sheet}', all_varchar=true)"
    con.execute(("CREATE TABLE raw AS " if index == 0 else "INSERT INTO raw ") + select)
print(con.execute("SELECT sheet, COUNT(*) FROM raw GROUP BY 1 ORDER BY 1").fetchall())
print(con.execute("DESCRIBE raw").fetchall())
print(con.execute("SELECT * FROM raw LIMIT 3").fetchall())
print(f"{time.time() - start:.0f}s")
