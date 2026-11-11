---
title: Tăng trưởng so với kỳ trước
tier: domain
tags:
- tăng trưởng
- tăng
- giảm
- so với
- cùng kỳ
- tháng trước
- năm trước
- MoM
- YoY
- growth
always_apply: false
---

Tốc độ tăng trưởng (%) = (giá trị kỳ này − giá trị kỳ trước) / giá trị kỳ trước × 100. MoM so với tháng liền trước; YoY so với cùng kỳ năm trước.

- So sánh **hai khoảng cố định** (ví dụ tháng 5 với tháng 4, năm 2018 với năm 2017): gom riêng từng khoảng bằng `SUM(CASE WHEN … THEN … END)` trong cùng một truy vấn rồi chia; **không** dùng `LAG`.
- Tăng trưởng **theo từng kỳ của một chuỗi** (mỗi tháng so với tháng trước): gom theo kỳ trước, rồi mới dùng `LAG` trên kết quả đã gom; không lọc bỏ kỳ đầu trước khi `LAG`.
- Kỳ trước bằng 0 hoặc không có thì để NULL (`NULLIF(kỳ_trước, 0)`), không chia cho 0.
