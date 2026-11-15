---
title: Lọc theo khoảng thời gian
tier: domain
tags:
- thời gian
- ngày
- tháng
- quý
- năm
- tuần
- khoảng
- từ đến
- date
- period
always_apply: true
references:
- title: 'DuckDB documentation: Date Functions (date_diff, date_trunc)'
  url: https://duckdb.org/docs/current/sql/functions/date
  accessed: '2026-11-11'
---

Lọc khoảng ngày bằng `cột >= ngày_đầu AND cột < ngày_sau_ngày_cuối` (không dùng BETWEEN với cột có giờ, vì bỏ sót các bản ghi trong ngày cuối). So sánh một ngày cụ thể với cột có giờ thì ép về ngày: `CAST(cột AS DATE) = DATE 'yyyy-mm-dd'`. Quý 1 = tháng 1–3, quý 2 = tháng 4–6, quý 3 = tháng 7–9, quý 4 = tháng 10–12. Năm là số nguyên `year(cột)`, không dùng `date_trunc`. Từng tháng của từng năm (chuỗi thời gian theo tháng): theo quy ước nghiệp vụ của dữ liệu nếu có, nếu không có thì dùng `date_trunc('month', cột)`. Tháng trong năm (1–12, gộp mọi năm: "tháng 1 đến tháng 12", "mỗi tháng trong năm", "gộp các năm") là `month(cột)`; tương tự quý trong năm là `quarter(cột)`. Số ngày giữa hai mốc dùng `date_diff('day', mốc_đầu, mốc_sau)`.
