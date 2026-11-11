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

Số đơn hàng = `COUNT(DISTINCT mã_đơn)`. **Chỉ lọc theo trạng thái khi câu hỏi nói rõ** ('đơn thành công', 'đơn đã bán', 'đơn đã giao' thì chỉ đếm đơn hoàn tất; 'đơn bị hủy' thì chỉ đếm đơn hủy). Câu hỏi không nêu trạng thái thì đếm mọi đơn, kể cả khi đang đếm theo một chiều khác (phương thức thanh toán, số kỳ trả góp, khu vực…), trừ khi quy ước nghiệp vụ của dữ liệu yêu cầu khác.
