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
---

Thời gian giao (ngày) = `date_diff('day', ngày_đặt, ngày_khách_nhận)`, chỉ xét đơn đã giao và có ngày nhận. Đơn giao trễ: ngày khách nhận > ngày giao dự kiến. Số ngày đến sớm = `date_diff('day', ngày_nhận, ngày_dự_kiến)` (dương là sớm).
