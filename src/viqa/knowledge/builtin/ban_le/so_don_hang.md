---
title: Số đơn hàng
tier: domain
tags:
- số đơn
- đơn hàng
- lượng đơn
- orders
- đơn
always_apply: false
---

Số đơn hàng = `COUNT(DISTINCT mã_đơn)`. Nếu câu hỏi không nêu trạng thái thì đếm mọi đơn; 'đơn thành công', 'đơn đã bán', 'đơn đã giao' thì chỉ đếm đơn hoàn tất.
