# Benchmark bán lẻ

File câu hỏi YAML có `version: 1` và danh sách `cases`. Mỗi câu gồm `id`, `question`, `group`, `split`, `ordered`, `gold_sql`, cùng `source` và `notes` tùy chọn. `id` chỉ gồm chữ thường, số và dấu gạch dưới. Nhóm `out_of_scope` không có SQL chuẩn; các nhóm khác bắt buộc có. `ordered: true` yêu cầu `ORDER BY` ở truy vấn ngoài cùng.

## So khớp

Giá trị số được đổi sang số thực và làm tròn hai chữ số; chuỗi được bỏ khoảng trắng hai đầu nhưng vẫn phân biệt hoa thường; ngày giờ được chuẩn hóa ISO. Tên và thứ tự cột không ảnh hưởng. Mỗi cột chuẩn được ghép đơn ánh với một cột dự đoán bằng quay lui; dự đoán được có cột thừa, còn khớp nghiêm ngặt yêu cầu số cột bằng nhau. Dòng được so như multiset có đếm trùng, hoặc đúng thứ tự khi `ordered: true`. Kết quả lỗi hay bị cắt không khớp.

Lỗi chọn lược đồ được tính khi thiếu SQL dự đoán, SQL không parse được, tập bảng khác SQL chuẩn, hoặc thiếu cột chuẩn. Cột dự đoán thừa không phải lỗi. Hiện phép đo chỉ so tên cột, chưa phân giải theo `bảng.cột`.

Các khác biệt đã biết và chấp nhận trong T02: biểu diễn tháng `date_trunc` với `strftime('%Y-%m')`, tỷ lệ với phần trăm, và cách làm tròn khác hai chữ số. Các trường hợp này sẽ được đánh giá lại sau baseline T04.

## Lệnh

```powershell
python -m viqa.bench check-gold --cases bench/retail/cases.sample.yaml --db D:\DoAnTotNghiep\data\olist.duckdb --manifest bench/retail/manifest.yaml
python -m viqa.bench run --cases bench/retail/cases.sample.yaml --db D:\DoAnTotNghiep\data\olist.duckdb --manifest bench/retail/manifest.yaml --split dev --llm oracle
python -m viqa.bench summarize bench/runs/<run_id>
python -m viqa.bench diff bench/runs/<run_a> bench/runs/<run_b>
```

Tập `test` và lựa chọn `all` chỉ chạy khi thêm `--allow-test` để dành tập test cho báo cáo cuối.
