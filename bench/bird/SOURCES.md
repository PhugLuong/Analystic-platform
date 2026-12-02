# Bộ câu hỏi BIRD Việt hóa (T03b): nguồn, giấy phép, cách xây dựng

Bốn bộ câu hỏi này đo khả năng của hệ thống **trên dữ liệu lạ, đi qua đúng đường tải lên**. Trên dữ liệu này hệ thống không có quy ước viết tay, chỉ có lược đồ, khóa và mô tả tự suy khi nạp file.

**Chỉ dùng làm test.** Không tinh chỉnh prompt hay tri thức dựa trên các câu này.

| CSDL | Câu | File |
|---|---|---|
| `superstore` (Kaggle Superstore, 4 bảng đơn theo vùng + khách + sản phẩm) | 30 (`ss01`–`ss30`) | `superstore/cases.yaml`, `superstore/manifest.yaml` |
| `car_retails` (kiểu classicmodels: khách, đơn, chi tiết đơn, sản phẩm, thanh toán, nhân viên, văn phòng) | 31 (`cr01`–`cr31`) | `car_retails/cases.yaml`, `car_retails/manifest.yaml` |
| `regional_sales` (bộ **giữ kín T30**: khách, sản phẩm, đơn hàng, đội bán hàng, cửa hàng, bang/khu vực) | 30 (`rs01`–`rs30`) | `regional_sales/cases.yaml`, `regional_sales/manifest.yaml` |
| `retail_world` (bộ **giữ kín vòng 2 T33**: Northwind rút gọn, 8 bảng: danh mục, khách, nhân viên, chi tiết đơn, đơn, sản phẩm, hãng vận chuyển, nhà cung cấp) | 60 (`rw01`–`rw60`) | `retail_world/cases.yaml`, `retail_world/manifest.yaml` |

`regional_sales` được thêm ngày 14/11/2026 (T30) làm bộ **giữ kín**: soạn sau khi các bộ trên đã dùng để chỉnh hệ thống, đóng băng ngay khi tạo, chỉ xem số tổng, không dùng để chỉnh prompt hay tri thức.

`retail_world` được thêm ngày 15/11/2026 (T33) làm bộ giữ kín vòng 2, cùng quy tắc đóng băng như `regional_sales`; xem mục 6.

Phiên bản 1, ngày 11/11/2026. Người soạn: Opus (trợ lý AI của đồ án).

## 1. Nguồn và giấy phép
- **Dữ liệu và câu hỏi gốc:** BIRD train split ([bird-bench.github.io](https://bird-bench.github.io)), giấy phép CC BY-SA 4.0. File SQLite lấy từ bản sao trên Hugging Face `prem-research/birdbench` (`train/train_databases/<db>/<db>.sqlite`). SHA-256 được ghi trong `src/viqa/datasets/bird.py`.
- **Phần Việt hóa** (câu hỏi tiếng Việt và SQL chuẩn viết lại) phát hành theo **CC BY-SA 4.0**, tách khỏi bộ Olist (CC BY-NC-SA 4.0).
- **Trường `source`:**
  - `bird-train/<db>/<chỉ số>`: câu dựa trên câu hỏi BIRD thứ `<chỉ số>` (thứ tự trong `train.json`, lọc theo `db_id`);
  - `bird-pattern`: câu phân tích do đồ án tự viết theo dạng câu của BIRD (gộp nhóm, xếp hạng, tỷ lệ, xu hướng theo năm).

## 2. Vì sao `retail_world` không được dùng ở T03b (và được dùng ở T33)
D8 dự kiến dùng `retail_world`. Nhưng trong bản dữ liệu này, 330/373 câu BIRD không chạy được ngay trên SQLite gốc, vì câu hỏi viết cho lược đồ Northwind đầy đủ (`Order Details`, `CompanyName`, `Territories`…) còn file dữ liệu là bản rút gọn. Chỉ còn 18 câu phân tích dùng được, nên đồ án thay bằng bộ dự phòng `car_retails`. Ở T33 cần thêm bộ giữ kín nên quay lại `retail_world`, sửa lại các câu BIRD viết cho lược đồ đầy đủ (mục 6).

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
   | `retail_world` (T33) | 39/43 câu chạy được trên SQLite gốc (sau khi đổi sang tên đã chuẩn hóa); 330/373 câu không chạy được trên SQLite gốc, xem mục 6 |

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
| `ss29` Ở vùng West, nhóm hàng có mức giảm giá trung bình cao nhất | `LIMIT 5` nhưng Phones, Chairs và Tables cùng 0,2 ở hạng 4–6, nên 5 nhóm chọn tùy ý | Đổi 5 → 6 (hạng 7 là Copiers 0,144) vì hòa ở biên |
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

## 6. `retail_world` (T33, bộ giữ kín vòng 2)
**Nguồn dữ liệu.** File `data/bird/retail_world/retail_world.sqlite` (65.536 byte, ngày 11/11/2026) đã có sẵn từ T03b, số dòng từng bảng khớp các CSV cạnh nó (8 danh mục, 91 khách, 10 nhân viên, 3 hãng vận chuyển, 29 nhà cung cấp, 77 sản phẩm, 196 đơn, 518 dòng chi tiết đơn). Không dựng lại từ CSV mà dùng thẳng file này, SHA-256 `90ac33a038f95e9f2fae7ed4782b3bbe5e65ee94b7df5422915a745419f77d33` (ghi trong `SOURCE_SHA256`). Dựng CSDL: `python -m viqa.datasets.bird --src <data/bird> --out <data/bird> --db retail_world`; `manifest.yaml` là bản suy ra của lệnh này, không sửa tay, `conventions_vi` rỗng. Đơn hàng chỉ từ 04/07/1996 đến 12/02/1997.

**Lọc ứng viên.** Train có 373 câu `retail_world`. Chỉ 43 câu chạy được trên SQLite gốc, vì câu viết cho Northwind đầy đủ (bảng `Order Details`, `EmployeeTerritories`, cột `CompanyName`, `Freight`, `Salary`, `UnitPrice` trong chi tiết đơn…). Trong 43 câu đó, 39 khớp kết quả sau khi đổi tên sang DuckDB; 4 câu lệch (BIRD 74 hòa điểm nên đáp án gốc tùy ý; BIRD 205 gốc trả NULL; BIRD 219 dùng `LIKE` trên cột ngày; BIRD 358 gốc so chuỗi ngày giờ).

**Chọn 60 câu.** 50 câu `bird-train/retail_world/<chỉ số>` và 10 câu `bird-pattern`; phân bố `multi_table` 24, `aggregate_rank` 16, `time_window` 12, `single_table` 8. Khoảng 23 câu train là câu gốc chạy được; khoảng 27 câu là câu gốc không chạy được, được sửa bằng cách ánh xạ sang lược đồ rút gọn (`Order Details` thành `order_details`, `CompanyName` thành tên khách/nhà cung cấp/hãng vận chuyển, `ShipVia` thành `shipper_id`). Dữ liệu không có đơn giá trên dòng chi tiết đơn, nên các câu về tiền dùng giá niêm yết `products.price` nhân `order_details.quantity`, và câu hỏi nói rõ định nghĩa đó.

**Câu BIRD đã sửa hoặc viết lại (nối tiếp mục 4).**

| Câu | SQL/câu gốc BIRD | Sửa |
|---|---|---|
| `rw36` (BIRD 98) 10 sản phẩm được đặt nhiều nhất | Sắp theo số dòng đơn, hòa điểm ở ranh giới | Sắp theo tổng số lượng đặt (hạng 10 là 316, hạng 11 là 280) |
| `rw22` (BIRD 372) SĐT hãng giao đơn 10296 | SQL lọc nhầm đơn 10260 | Lọc đơn 10296 (cùng hãng, kết quả không đổi) |
| `rw23` (BIRD 153) Số đơn của một khách | Khách Laughing Bacchus Wine Cellars không có đơn nào trong dữ liệu rút gọn (ra 0) | Đổi sang khách Ernst Handel (10 đơn) |
| `rw52` (BIRD 205) Phần trăm đơn của khách ở Madrid năm 1996 | `STRFTIME(...) = 1996` so chuỗi với số, ra NULL | `year(order_date) = 1996` |
| `rw07` (BIRD 358) Nhân viên sinh ngày 4/3/1955 | So với chuỗi `'1955-03-04 00:00:00'`, ra rỗng | So với ngày `DATE '1955-03-04'` |
| `rw50` (BIRD 211) Số đơn năm 1996 của từng nước | Chỉ trả số đếm, không có tên nước | Trả cả nước, sắp theo tên nước |
| `rw41` (BIRD 67) Hãng vận chuyển dùng nhiều nhất ở Mỹ | Lọc theo `ShipCountry` (không có cột) | Lọc theo nước của khách hàng |
| `rw34`, `rw39`, `rw40` (BIRD 217, 229, 200) | Cần `CompanyName` (không có) | Dùng `supplier_name`; câu 217 chỉ trả nước, câu 200 trả cả sản phẩm và nhà cung cấp |
| `rw38`, `rw42`, `rw43`, `rw44` (BIRD 339, 330, 338, 116) | Dùng `UnitPrice` trên dòng đơn, `COUNT` sai ý, hoặc không gộp theo sản phẩm/danh mục | Viết lại: gộp theo sản phẩm hoặc danh mục, doanh thu = số lượng × giá niêm yết; BIRD 338 trả khách có nhiều đơn nhất kèm danh mục mua nhiều nhất |
| `rw53` (BIRD 210) Khách có nhiều đơn nhất năm 1996 | Hỏi năm 1998 (dữ liệu không có), và sau khi dời sang 1996 thì ba khách hòa 6 đơn | Xếp theo tổng số lượng đặt năm 1996 |
| `rw54` (BIRD 215) Năm khách đặt nhiều đơn nhất | Khách Around the Horn chỉ có đơn ở một năm | Đổi sang Ernst Handel (6 đơn năm 1996, 4 đơn năm 1997) |
| `rw57` (BIRD 102) Giá trung bình hàng giao bởi United Package năm 1997 | Dùng `UnitPrice` của dòng chi tiết đơn (không có) | Dùng giá niêm yết của sản phẩm, trung bình trên từng dòng đơn |
| `rw19` (BIRD 20), `rw25` (BIRD 184), `rw26` (BIRD 185) | `UnitPrice` trên dòng đơn; đếm dòng thay vì cộng số lượng | Giá trị = số lượng × giá niêm yết; cộng số lượng đặt; đếm dòng đơn |
| `rw27` (BIRD 301) Chênh giá hai sản phẩm Chef Anton's | Kết quả số thực 0,6499999… | `ROUND(…, 2)` = 0,65 |
| `rw55` (BIRD 224) Số sản phẩm Condiments bán năm 1997 (cộng số lượng đặt) | Gốc BIRD đếm 10 dòng | SQL chuẩn cộng số lượng ra 421, vì câu tiếng Việt nói "cộng số lượng đặt" |
| Bỏ | BIRD 74 (hai nhà cung cấp cùng 5 sản phẩm), BIRD 225 (nhiều đơn cùng 5 sản phẩm khác nhau) | Không có đáp án duy nhất, không dùng |

Cũng áp dụng quy tắc đóng băng như `regional_sales`: không sửa câu hỏi hay SQL sau khi đo lần đầu; chỉ xem số tổng; chạy phải thêm `--allow-test`; dành cho T12.

## 7. Rà soát T63 (26/11)
Rà soát làm **trước** lượt đo cuối, không xem kết quả mô hình. Với các bộ giữ kín chỉ nói lại câu hỏi; đáp án chuẩn không đổi, trừ `ss29`.
- `cr07`: nói rõ tính cả đơn đã hủy, giá trị = số lượng nhân đơn giá.
- `cr09`: nói rõ chỉ tính phần hàng của nhà cung cấp, trung bình mỗi đơn có hàng của họ.
- `cr16`: nói rõ giá bình quân = tổng tiền bán chia tổng số chiếc.
- `cr28`: nói rõ doanh thu = số lượng nhân đơn giá, tính mọi đơn kể cả đơn đã hủy.
- `ss14`: nói rõ là hiệu hai tổng doanh số (East trừ West).
- `ss29`: đổi 5 → 6 nhóm (câu hỏi và `LIMIT`) vì hòa ở biên; đáp án chuẩn đổi theo.
- `rw55`: không đổi câu; ghi lý do ở mục 4 (cộng số lượng ra 421, gốc BIRD đếm 10 dòng).
