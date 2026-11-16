---
title: Trung bình, trung vị, phân phối
tier: domain
tags:
- trung bình
- trung vị
- bình quân
- phân phối
- average
- median
- mỗi ngày
- mỗi tháng
- bình quân ngày
always_apply: false
---

Trung bình của một đại lượng theo đơn vị (ví dụ mỗi đơn) phải gom về đơn vị đó trước rồi mới lấy AVG, tránh lấy AVG trên dòng chi tiết. Trung vị dùng `median(cột)`; khi dữ liệu lệch (tiền, thời gian) nên báo cả trung vị.

Trung bình mỗi ngày, mỗi tuần hay mỗi tháng của một khoảng thời gian = tổng của khoảng đó chia cho số ngày, số tuần hay số tháng của khoảng; không chia cho số đơn hay số dòng. Câu hỏi nói rõ cách chia (ví dụ "chia cho 30", "chia cho số ngày thứ bảy và chủ nhật") thì làm đúng như vậy. Đếm số ngày có bán bằng `COUNT(DISTINCT CAST(cột_thời_gian AS DATE))` chỉ khi câu hỏi nói "ngày có bán".
