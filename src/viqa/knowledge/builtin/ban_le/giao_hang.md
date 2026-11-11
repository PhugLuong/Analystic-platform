---
title: Thời gian và chất lượng giao hàng
tier: domain
tags:
- giao hàng
- thời gian giao
- giao trễ
- giao chậm
- đúng hẹn
- delivery
- late
- vận chuyển
always_apply: false
references:
- title: 'DuckDB documentation: Date Functions (date_diff, date_trunc)'
  url: https://duckdb.org/docs/current/sql/functions/date
  accessed: '2026-11-11'
---

Thời gian giao (ngày) = `date_diff('day', ngày_đặt, ngày_khách_nhận)`, chỉ xét đơn đã giao và có ngày nhận. Đơn giao trễ: ngày khách nhận > ngày giao dự kiến. Số ngày đến sớm = `date_diff('day', ngày_nhận, ngày_dự_kiến)` (dương là sớm).
