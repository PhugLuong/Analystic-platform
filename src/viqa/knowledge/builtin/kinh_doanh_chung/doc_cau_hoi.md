---
title: Đọc đúng ngưỡng, nhóm và phạm vi trong câu hỏi
tier: domain
tags:
- ngưỡng
- trên
- dưới
- ít nhất
- tối đa
- khác nhau
- theo từng
- mỗi
- toàn bộ
- mang lại
- đóng góp
- năm
always_apply: true
---

Đọc kỹ từng cụm từ trong câu hỏi trước khi viết điều kiện:

- Ngưỡng chỉ áp dụng khi câu hỏi nêu một con số N cụ thể: "trên", "hơn", "nhiều hơn", "quá" N là `> N`, không gồm chính N; chỉ "từ N trở lên", "ít nhất N", "tối thiểu N" mới là `>= N`; "dưới", "ít hơn" N là `< N`; "tối đa", "không quá" N là `<= N`. Phép so sánh không có con số ("sớm hơn dự kiến", "cao hơn tháng trước") là chỉ số cần tính hoặc tiêu chí xếp hạng, không phải điều kiện lọc thêm.
- "N loại, hình thức hay sản phẩm khác nhau" là đếm không trùng giá trị của chính cột phân loại đó (`COUNT(DISTINCT cột)`). Không dùng cột số thứ tự hay số lần.
- "theo từng", "của từng", "mỗi" X: kết quả có một dòng cho mỗi giá trị X (`GROUP BY X`). "trên toàn bộ", "tất cả", "chung": không chia theo X.
- Nhóm "mang lại" hay "đóng góp" chỉ số cao nhất thì xếp theo tổng chỉ số. Chỉ dùng trung bình khi câu hỏi nói "trung bình" hoặc "bình quân".
- Giá trị được nêu rõ (trong ngoặc, trong nháy, hoặc tên riêng) thì so sánh bằng `=` với giá trị đúng như trong dữ liệu (xem ví dụ giá trị của cột; chữ hoa, chữ thường theo dữ liệu), không dùng `LIKE '%…%'`, vì LIKE khớp cả những giá trị khác.
