# Bộ câu hỏi BIRD Việt hóa (T03b): nguồn, giấy phép, cách xây dựng

Ba bộ câu hỏi này đo khả năng của hệ thống **trên dữ liệu lạ, đi qua đúng đường tải lên**. Trên dữ liệu này hệ thống không có quy ước viết tay, chỉ có lược đồ, khóa và mô tả tự suy khi nạp file.

**Chỉ dùng làm test.** Không tinh chỉnh prompt hay tri thức dựa trên các câu này.

| CSDL | Câu | File |
|---|---|---|
| `superstore` (Kaggle Superstore, 4 bảng đơn theo vùng + khách + sản phẩm) | 30 (`ss01`–`ss30`) | `superstore/cases.yaml`, `superstore/manifest.yaml` |
| `car_retails` (kiểu classicmodels: khách, đơn, chi tiết đơn, sản phẩm, thanh toán, nhân viên, văn phòng) | 31 (`cr01`–`cr31`) | `car_retails/cases.yaml`, `car_retails/manifest.yaml` |
| `regional_sales` (bộ **giữ kín T30**: khách, sản phẩm, đơn hàng, đội bán hàng, cửa hàng, bang/khu vực) | 30 (`rs01`–`rs30`) | `regional_sales/cases.yaml`, `regional_sales/manifest.yaml` |

`regional_sales` được thêm ngày 14/11/2026 (T30) làm bộ **giữ kín**: soạn sau khi các bộ trên đã dùng để chỉnh hệ thống, đóng băng ngay khi tạo, chỉ xem số tổng, không dùng để chỉnh prompt hay tri thức.

Phiên bản 1, ngày 11/11/2026. Người soạn: Opus (trợ lý AI của đồ án).

## 1. Nguồn và giấy phép
- **Dữ liệu và câu hỏi gốc:** BIRD train split ([bird-bench.github.io](https://bird-bench.github.io)), giấy phép CC BY-SA 4.0. File SQLite lấy từ bản sao trên Hugging Face `prem-research/birdbench` (`train/train_databases/<db>/<db>.sqlite`). SHA-256 được ghi trong `src/viqa/datasets/bird.py`.
- **Phần Việt hóa** (câu hỏi tiếng Việt và SQL chuẩn viết lại) phát hành theo **CC BY-SA 4.0**, tách khỏi bộ Olist (CC BY-NC-SA 4.0).
- **Trường `source`:**
  - `bird-train/<db>/<chỉ số>`: câu dựa trên câu hỏi BIRD thứ `<chỉ số>` (thứ tự trong `train.json`, lọc theo `db_id`);
  - `bird-pattern`: câu phân tích do đồ án tự viết theo dạng câu của BIRD (gộp nhóm, xếp hạng, tỷ lệ, xu hướng theo năm).

## 2. Vì sao không dùng `retail_world`
D8 dự kiến dùng `retail_world`. Nhưng trong bản dữ liệu này, 330/373 câu BIRD không chạy được ngay trên SQLite gốc, vì câu hỏi viết cho lược đồ Northwind đầy đủ (`Order Details`, `CompanyName`, `Territories`…) còn file dữ liệu là bản rút gọn. Chỉ còn 18 câu phân tích dùng được, nên đồ án thay bằng bộ dự phòng `car_retails`.

## 3. Cách xây dựng
1. **Dựng dữ liệu:** `python -m viqa.datasets.bird --src <thư mục chứa <db>/<db>.sqlite> --out ../data/bird`.
   - Mỗi bảng SQLite được xuất ra CSV rồi nhập bằng `import_workspace`, tức đúng đường tải lên.
   - Tên được chuẩn hóa (CamelCase và dấu cách thành snake_case); khóa chính và khóa ngoại được tự suy.
   - Manifest suy ra phải **khớp từng trường** với `manifest.yaml` đã commit.
2. **Lọc câu ứng viên:** chạy SQL gốc của BIRD trên SQLite gốc, chuyển sang DuckDB trên tên đã chuẩn hóa, so kết quả. Kết quả đối chiếu:

   | CSDL | Khớp / tổng |
   |---|---|
   | `superstore` | 106/116 |
   | `car_retails` | 121/126 |
   | `regional_sales` | 134/164 |

   Chỉ chọn câu có gộp số liệu và kết quả tối đa 50 dòng.
3. **Việt hóa và viết lại SQL chuẩn.** Câu hỏi được viết lại cho tự đứng được: các giải thích ở trường `evidence` của BIRD (ví dụ "giao chậm nhất nghĩa là Standard Class") được đưa thẳng vào câu. Tên riêng (sản phẩm, khách, thành phố) giữ nguyên tiếng Anh.
4. **Kiểm:** `python bench/bird/build_cases.py` chạy mọi SQL chuẩn, không chấp nhận kết quả rỗng hoặc NULL, rồi ghi `cases.yaml`. Sau đó `python -m viqa.bench check-gold` báo 0 vấn đề.

## 4. Câu gốc BIRD sai đã sửa
Trong `superstore`, bảng `people` và `product` có **một dòng cho mỗi cặp (mã, vùng)**: 793 khách cho 2.501 dòng, 1.862 sản phẩm cho 5.298 dòng. Nhiều SQL gốc nối chỉ theo mã, nên một dòng bán hàng bị nhân lên nhiều lần. Mọi SQL chuẩn ở đây nối theo **(mã, vùng)**. Các ca sửa lớn nhất:

| Câu | SQL gốc BIRD | Sửa |
|---|---|---|
| `ss10` (BIRD 50) "Tổng lợi nhuận của Cisco SPA301" | Nối chéo 4 bảng vùng theo mã khách, ra 279.738 | Gộp 4 vùng bằng `UNION ALL`, ra 1.809,48 |
| `ss04` (BIRD 7) Floor Lamp ở vùng Central | Nối `product` chỉ theo mã, ra 18 | Nối theo (mã, vùng), ra 6 |
| `ss01` (BIRD 3) Số đơn của Aimee Bixby | Chỉ đếm vùng Central | Đếm mọi vùng như câu hỏi |
| `ss14` (BIRD 76) Chênh lệch doanh số East − West | Nối hai bảng theo khách rồi cộng | Hai tổng độc lập |
| `ss17` (BIRD 94) Dòng hàng nội thất giao Standard Class | Thiếu điều kiện `Furniture` | Thêm điều kiện |
| `cr09`, `cr11` (BIRD 19, 26) Giá trị trung bình mỗi đơn | Chia cho số dòng hàng | Chia cho số đơn khác nhau |
| `cr08` (BIRD 17) Số đơn có hàng Planes | Đếm dòng hàng | Đếm đơn khác nhau |
| `cr25` (BIRD 113) Xe máy bán năm 2004 | `'motorcycles'` viết thường, ra NULL | `'Motorcycles'` |

Với `regional_sales` (T30) thêm các điểm sau. Dữ liệu gốc lưu `Unit Price`, `Unit Cost` dạng chuỗi có dấu phẩy ngăn nghìn (`'1,963.10'`), nên SQL chuẩn dùng `CAST(REPLACE(cột, ',', '') AS DOUBLE)`; ngày gốc dạng chuỗi `M/D/YY` được đường tải lên suy thành `DATE`, nên các điều kiện `LIKE '%/%/18'` của BIRD được viết lại bằng `year()` và `month()`. Tên khách có khoảng trắng thừa ở cuối (`'Medline '`, `'Ei '`) được giữ nguyên.

| Câu | SQL gốc BIRD | Sửa |
|---|---|---|
| `rs12` (BIRD 75) "Đội Adam Hernandez bán bao nhiêu sản phẩm" | Đếm số dòng đơn (`SUM(CASE … THEN 1)`), trái với gợi ý `SUM(Order Quantity)` | Cộng `order_quantity` |
| `rs25` (BIRD 83) Đơn hàng Baseball tháng 12 | Câu nói tháng 12/2017 nhưng SQL lọc `'12/%/18'`; dữ liệu chỉ bắt đầu từ 31/05/2018, nên 2017 cho 0 | Hỏi và lọc tháng 12/2018 |
| `rs15` (BIRD 29) Đơn của các đội South có mã 1 đến 9 | `GROUP BY` mã đội, ra một dòng cho mỗi đội | Một tổng duy nhất, đúng câu hỏi "tổng cộng" |
| `rs20` (BIRD 81) Sản phẩm bán ít nhất ở Maricopa County | Lấy dòng đơn có số lượng nhỏ nhất, không gộp theo sản phẩm | Gộp theo sản phẩm, tổng số lượng thấp nhất (có điều kiện phụ theo tên) |
| `rs16` (BIRD 76) Đơn xuất từ Daly City | Liệt kê mã đơn | Đếm số đơn (câu hỏi dạng "có bao nhiêu") |
| `rs07` (BIRD 22) Tỷ lệ đơn In-Store của Medline | Khớp tên `'Medline '` (có khoảng trắng cuối) | `TRIM(customer_names) = 'Medline'` để câu hỏi tiếng Việt không phải gõ khoảng trắng thừa |
| `rs28` (BIRD 56) Đội ít đơn nhất năm 2019 | Không có điều kiện phụ | Thêm `ORDER BY …, sales_team` (không hòa trong dữ liệu hiện tại) |

## 5. Giới hạn
- **`superstore` không có khóa nối nào được tự suy**, vì khóa của nó gồm 2 cột (mã, vùng) mà hệ thống hiện chỉ suy khóa một cột. Đây là dạng dữ liệu "bẩn" thực tế. Tầng B (T22) có thể đề xuất quy tắc nối theo (mã, vùng); đồ án đo cả khi bật lẫn khi tắt tầng B.
- **Đáp án duy nhất** được đảm bảo bằng thứ tự sắp xếp có điều kiện phụ, hoặc bằng câu hỏi "là ai/là gì" chỉ có một dòng. Các câu xếp hạng có thể hòa điểm chưa được kiểm hết; khi chấm thì đối chiếu tay nếu cần.
