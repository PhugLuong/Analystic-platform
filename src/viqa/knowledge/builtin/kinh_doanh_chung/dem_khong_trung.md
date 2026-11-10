---
title: Đếm không trùng
tier: domain
tags:
- đếm
- số lượng
- bao nhiêu
- count
- distinct
- duy nhất
always_apply: false
---

Đếm thực thể (đơn hàng, khách hàng, sản phẩm) dùng `COUNT(DISTINCT mã_thực_thể)` khi bảng có thể lặp mã (bảng chi tiết, bảng sau khi nối). Câu hỏi cần MỘT con số thì không GROUP BY.
