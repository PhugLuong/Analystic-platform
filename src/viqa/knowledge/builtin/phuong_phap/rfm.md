---
title: Phân khúc khách hàng RFM
tier: method
tags:
- RFM
- phân khúc
- khách hàng
- chi tiêu
- khách giá trị cao
- mua gần đây
- tần suất mua
always_apply: false
kinds:
- analyze
- report
references:
- title: 'TechTarget: RFM analysis (recency, frequency, monetary)'
  url: https://www.techtarget.com/data-technologies/definition/RFM-analysis-recency-frequency-monetary
  accessed: '2026-11-11'
---

Recency = số ngày từ đơn gần nhất đến ngày cuối của dữ liệu; Frequency = số đơn; Monetary = tổng chi tiêu. Chia mỗi chỉ số thành 3–5 mức bằng `ntile`; nhóm 'giá trị cao' là R tốt, F và M cao; nhóm 'có nguy cơ rời bỏ' là R kém nhưng F, M từng cao.
