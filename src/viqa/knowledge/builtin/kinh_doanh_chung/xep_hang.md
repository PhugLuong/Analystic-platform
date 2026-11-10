---
title: Xếp hạng và top N
tier: domain
tags:
- top
- cao nhất
- thấp nhất
- nhiều nhất
- ít nhất
- xếp hạng
- lớn nhất
- nhỏ nhất
- rank
always_apply: false
---

Top N: sắp xếp theo chỉ số giảm dần (thấp nhất thì tăng dần) rồi `LIMIT N`; câu hỏi 'cao nhất' không nêu N thì lấy 1. Xếp hạng trong từng nhóm dùng `ROW_NUMBER()`/`RANK() OVER (PARTITION BY nhóm ORDER BY chỉ_số DESC)`. Bỏ các nhóm có giá trị NULL.
