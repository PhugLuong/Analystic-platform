# Bộ đo "cửa hàng Việt" (T36): dữ liệu giả lập, câu hỏi, cách dựng

**Dữ liệu giả lập hoàn toàn, sinh bằng script, không phải dữ liệu thật của doanh nghiệp nào.** Tên chi nhánh, tên hàng, tên khách, số điện thoại đều do script tự đặt; không dùng thương hiệu hay người thật.

## 1. Mục đích
Đối tượng chính của hệ thống là doanh nghiệp bán lẻ vừa và nhỏ ở Việt Nam: dữ liệu xuất từ phần mềm bán hàng, tên cột tiếng Việt, số kiểu `1.250.000`, có dòng tiêu đề và dòng tổng, câu hỏi ngắn và đời thường. Các bộ đo trước (Olist, BIRD) là dữ liệu sạch, tên cột tiếng Anh. Bộ này là bộ đo đầu tiên đi đúng đường tải lên với dữ liệu kiểu Việt Nam.

Kịch bản: chuỗi 3 cửa hàng tạp hóa (Chi nhánh Cầu Giấy, Hà Đông, Long Biên), từ 01/01/2024 đến 31/10/2025, 4 tệp:

| Tệp | Nội dung | Dạng "xuất từ phần mềm" |
|---|---|---|
| `hang_hoa.xlsx` (trang "Hàng hóa") | 121 mặt hàng, 8 nhóm; giá vốn, giá bán, ngừng kinh doanh | 2 dòng tiêu đề, 1 dòng trống, giá là ô số Excel |
| `khach_hang.csv` | 800 khách (Thành viên/VIP), tỉnh/thành, ngày tạo dd/mm/yyyy | không dòng thừa |
| `hoa_don.csv` | 12.000 hóa đơn, chi nhánh, kênh bán, trạng thái (khoảng 4% hủy), giảm giá, khách cần trả; khoảng 40% là khách lẻ (không có mã KH) | 2 dòng tiêu đề, 1 dòng trống, dòng `Tổng cộng` cuối, tiền kiểu `1.250.000`, thời gian dd/mm/yyyy HH:MM |
| `chi_tiet_hoa_don.csv` | 41.206 dòng hàng: số lượng, đơn giá, thành tiền | tiền kiểu `1.250.000` |

Tính nhất quán: `Thành tiền = Số lượng × Đơn giá`; `Khách cần trả = tổng Thành tiền − Giảm giá` (kiểm trong `tests/test_t36.py`). Có mùa vụ (tháng 12 tăng mạnh, tuần trước Tết 2024 và Tết 2025 tăng, vài ngày sau Tết giảm, cuối tuần cao hơn), mặt hàng bán chạy, mặt hàng "ế" gần như không bán, mặt hàng ra mắt từ tháng 3/2025 (không bán gì năm 2024), 6 mặt hàng ngừng kinh doanh, vài mặt hàng giá năm 2024 thấp hơn 5% so với giá hiện tại (đơn giá trong chi tiết hóa đơn là giá lúc bán).

## 2. Cách sinh
- Script `bench/vnstore/build_data.py`, seed cố định `20251101`, chỉ dùng `csv`, `random`, `openpyxl`. Chạy lại cho ra **cùng từng byte** (tệp xlsx được ghi lại với giờ cố định trong gói zip và `docProps`).
- Lệnh: `python bench/vnstore/build_data.py --out ../data/vnstore/raw` (mặc định 12.000 hóa đơn, 800 khách; có tham số `--invoices`, `--customers`, `--seed`).
- SHA-256 từng tệp thô (cũng nằm trong `src/viqa/datasets/vnstore.py`):

| Tệp | SHA-256 |
|---|---|
| `hang_hoa.xlsx` | `d480fdf345da012b2f4cd51d6d31de2083d3b53a5bc83f9d3624bd205a62c82e` |
| `khach_hang.csv` | `9855fa2494a15c6a06f2c78b734350c714fa26c8a56a33ebc9f7d54cb6deb69f` |
| `hoa_don.csv` | `fdef5b01482f6c7d082322a304a9a11a1f68703102fd6047747515ba0d9423e2` |
| `chi_tiet_hoa_don.csv` | `b31e93c1405d5d9a40c8a6d55b0a6ffebf342eeb534cf779222de6a33eecdfbd` |

Ghi chú: SHA của `hang_hoa.xlsx` phụ thuộc phiên bản `openpyxl` và `zlib`; bốn tệp CSV không phụ thuộc.

## 3. Cách dựng cơ sở dữ liệu
1. `python -m viqa.datasets.vnstore --raw ../data/vnstore/raw --out ../data`
   - chạy `build_data.py` nếu thiếu tệp, kiểm SHA-256 từng tệp thô;
   - nạp bằng `import_workspace` (đúng đường tải lên), ghi `../data/vnstore.duckdb`;
   - so manifest suy ra với `bench/vnstore/manifest.yaml`; lần đầu chưa có thì ghi bản suy ra. **Manifest không được sửa tay**: người dùng doanh nghiệp nhỏ sẽ không tự sửa.
2. Sinh câu hỏi: `python bench/vnstore/build_cases.py` (biến `VIQA_VNSTORE_DB` trỏ tới `vnstore.duckdb` nếu để ở chỗ khác). Mọi SQL chuẩn được chạy; kết quả rỗng, NULL, bằng 0 (câu một số), hòa ở ranh giới top N đều báo lỗi.
3. Kiểm: `python -m viqa.bench check-gold --cases bench/vnstore/cases.yaml --db ../data/vnstore.duckdb --manifest bench/vnstore/manifest.yaml` báo 0 vấn đề.

## 4. Câu hỏi
30 câu `vs01`–`vs30`, `split: test`, `source: vnstore-1611:<chủ đề>`: `single_table` 7, `multi_table` 9, `time_window` 7, `aggregate_rank` 5, `out_of_scope` 2 (lợi nhuận ròng sau chi phí mặt bằng và lương không có trong dữ liệu; dự báo tháng sau).

Quy ước trong SQL chuẩn (theo `src/viqa/knowledge/builtin/ban_le/doanh_thu.md`): "doanh thu" theo thẻ doanh thu, tức cộng `Thành tiền` các dòng hàng thuộc hóa đơn `Hoàn thành`, chưa trừ giảm giá hóa đơn; "khách trả" là cột `Khách cần trả` (đã trừ giảm giá); tiền hàng cũng là tổng `Thành tiền`; "bán chạy" xếp theo số lượng bán ra. Thẻ doanh thu dặn chỉ lọc trạng thái khi câu hỏi nói rõ, nên **mọi câu phụ thuộc trạng thái hóa đơn đều tự ghi "không tính đơn hủy"** bằng lời đời thường. Câu so sánh Tết nêu rõ "tháng 1 và tháng 2".

## 5. Quy tắc đóng băng
Giống `regional_sales` (T30) và `retail_world` (T33): bộ này **đóng băng ngay khi tạo**. Chỉ xem số tổng, không xem từng câu sai, không dùng để chỉnh prompt, tri thức hay importer. Giấy phép: dữ liệu và câu hỏi do đồ án tự tạo, phát hành cùng giấy phép của đồ án.

## 6. Bộ phát triển (T37)
25 câu `vd01`–`vd25` trong `bench/vnstore/cases_dev.yaml`, `split: dev`, `source: vnstore-dev-1611:<chủ đề>`, cùng dữ liệu với bộ T36 nhưng câu hỏi hoàn toàn khác: `time_window` 13, `single_table` 3, `multi_table` 4, `aggregate_rank` 3, `out_of_scope` 2 (tồn kho hiện tại; đánh giá hài lòng của khách). Mỗi dạng thời gian ở mục dưới có ít nhất một câu (trường `notes` ghi số dạng): một tháng, một quý, cả năm, khoảng ngày tự do, một ngày, so sánh hai tháng liên tiếp, so sánh cùng kỳ hai năm, trung bình mỗi ngày, tháng cao nhất trong năm, theo giờ, cuối tuần và ngày thường, lũy kế từ đầu năm, số khách khác nhau.

**Khác bộ T36:** bộ này **được xem từng câu, kể cả câu sai**, để chẩn đoán nguyên nhân (nhất là câu theo thời gian); không dùng làm số liệu báo cáo. Mọi mốc thời gian nêu rõ năm, chưa có mốc tương đối ("tháng trước", "năm nay"). Quy ước SQL chuẩn như mục 4.

Sinh và kiểm: `python bench/vnstore/build_cases_dev.py` (chạy mọi SQL chuẩn; rỗng, NULL, bằng 0 hoặc hòa ở ranh giới top N đều báo lỗi), rồi `python -m viqa.bench check-gold --cases bench/vnstore/cases_dev.yaml --db ../data/vnstore.duckdb --manifest bench/vnstore/manifest.yaml`. Bộ T36 vẫn đóng băng; `tests/test_t37.py` kiểm không câu nào trùng câu của bộ khác.

## 7. Bộ giữ kín vòng 4 (T59d)
15 câu `v4_01`–`v4_15` trong `bench/vnstore/cases_holdout4.yaml`, `split: test`, `source: vnstore-2111:<chủ đề>`: `single_table` 3, `multi_table` 5, `time_window` 3, `aggregate_rank` 3, `out_of_scope` 1 (nhân viên thu ngân không có trong dữ liệu). Cùng dữ liệu và quy ước SQL chuẩn như mục 4; mọi câu phụ thuộc trạng thái hóa đơn tự ghi "không tính đơn hủy".

**Đóng băng.** Soạn ngày 21/11/2026 từ lược đồ và manifest, không xem kết quả đo hay SQL vàng của bộ nào; chỉ đọc trường `question` của `cases.yaml` và `cases_dev.yaml` để tránh trùng (`tests/test_t59d.py` kiểm). Chỉ xem số tổng, không xem từng câu sai, không dùng để chỉnh; dành cho phép đo cuối của đồ án. Sinh và kiểm: `python bench/vnstore/build_holdout4.py` (rỗng, NULL, bằng 0, quá 50 dòng hoặc hòa ở ranh giới top N đều báo lỗi), rồi `python -m viqa.bench check-gold --cases bench/vnstore/cases_holdout4.yaml --db ../data/vnstore.duckdb --manifest bench/vnstore/manifest.yaml`.

## 8. Rà soát T63 (26/11)
Rà soát làm **trước** lượt đo cuối, không xem kết quả mô hình. Chỉ đổi cách nói câu hỏi; đáp án chuẩn không đổi, kể cả ở bộ giữ kín.
- `vs17`, `vs22`, `v4_10`: "bán được bao nhiêu tiền" đổi thành "tiền hàng", nói rõ là cộng thành tiền các dòng hàng, chưa trừ giảm giá, không tính đơn hủy (`vs22` chia 31 ngày).
