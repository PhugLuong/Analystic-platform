# Bộ câu hỏi benchmark ViQA (Olist): nguồn, giấy phép, cách xây dựng

File câu hỏi: `cases.yaml`, gồm 125 câu (113 câu trong phạm vi và 12 câu ngoài phạm vi). Phiên bản 1, ngày 06/11/2026, người soạn: Opus (trợ lý AI của đồ án). Owner kiểm tra ngẫu nhiên khoảng 20% số câu.
Mỗi câu có trường `source` ghi **ý tưởng câu hỏi lấy từ đâu**. Câu hỏi tiếng Việt và SQL chuẩn (`gold_sql`) đều do đồ án tự viết, không chép SQL từ nguồn nào.

## 1. Nguồn ý tưởng câu hỏi
| Mã `source` | Nguồn | Giấy phép | Dùng gì |
|---|---|---|---|
| `target-case:<mục>` | Bộ câu hỏi "Target Brazil SQL Business Case", thực hiện trên chính dữ liệu Olist; danh sách câu theo README của [GopalGB/Target_SQL_CaseStudy](https://github.com/GopalGB/Target_SQL_CaseStudy) | README không ghi giấy phép | Chỉ dùng **chủ đề câu hỏi** (ví dụ "Top 5 bang có phí vận chuyển trung bình cao nhất"), diễn đạt lại bằng tiếng Việt. Không dùng mã. |
| `vikash:<mục>` | [vikashGiri27/SQL-E-Commerce-Data-Analysis](https://github.com/vikashGiri27/SQL-E-Commerce-Data-Analysis) | MIT | Chủ đề câu hỏi (doanh thu theo năm/tháng/bang/thành phố, khách mua một lần, sản phẩm bán chạy…) |
| `suhas:<n>` | [Suhas5497/ecommerce-sql-analytics](https://github.com/Suhas5497/ecommerce-sql-analytics) | README không ghi giấy phép | 5 câu hỏi nghiệp vụ (Pareto 80% doanh thu, khách quay lại, giao trễ và đánh giá…) làm chủ đề |
| `noturbob:<n>` | [noturbob/Olist-Ecommerce-Analysis](https://github.com/noturbob/Olist-Ecommerce-Analysis) | "open source… educational use" | Chủ đề truy vấn (trạng thái đơn, hình thức thanh toán, doanh thu theo bang) |
| `bird-pattern:<mẫu>` | **Mẫu cấu trúc** câu hỏi trong BIRD ([bird-bench.github.io](https://bird-bench.github.io)) và Spider | CC BY-SA 4.0 | Chỉ dùng **dạng câu** (đếm có điều kiện, tỷ lệ %, `HAVING` theo ngưỡng, argmax theo nhóm, cửa sổ `LAG`, đổi đơn vị…). Không dùng câu hỏi, cơ sở dữ liệu hay SQL nào của BIRD hay Spider. |
| `unanswerable-pattern:<loại>` | Dạng câu "không trả lời được bằng dữ liệu", theo hướng của các bộ đánh giá Text-to-SQL có câu không trả lời được (như TrustSQL, EHRSQL) | — | 12 câu ngoài phạm vi: chính sách, dữ liệu ngoài, dự báo, cột/bảng không tồn tại, thông tin cá nhân |

Chủ đề câu hỏi là ý tưởng phân tích phổ biến, không phải nội dung có bản quyền. Đồ án vẫn ghi nguồn đầy đủ để minh bạch.
Dữ liệu Olist: Kaggle `olistbr/brazilian-ecommerce`, giấy phép CC BY-NC-SA 4.0 (xem `manifest.yaml`).

## 2. Nguyên tắc soạn câu hỏi
1. **Đáp án duy nhất.** Mỗi câu chỉ có một kết quả đúng khi hiểu theo 16 quy ước trong `manifest.yaml`. Câu có nhiều cách hiểu thì được viết lại hoặc bỏ. Ví dụ đã bỏ: "điểm đánh giá trung bình theo danh mục", vì một đơn nhiều danh mục làm cách đếm đánh giá không rõ.
2. **Quy ước biểu diễn** (tháng `YYYY-MM`, tỷ lệ trên thang 0–100, không làm tròn, isodow…) được bổ sung vào manifest cùng đợt này. Mục đích là để câu trả lời đúng không bị chấm sai chỉ vì khác định dạng.
3. **Không hòa ở ranh giới.** Mọi câu "top N" đã kiểm rằng giá trị thứ N và thứ N+1 khác nhau. Ví dụ "3 khách đặt nhiều đơn nhất" bị hòa ở vị trí 3, nên đã đổi thành "2 khách".
4. **Không có đáp án tầm thường.** Câu có đáp án bằng 0 bị thay, vì truy vấn sai cũng dễ ra 0.
5. **Đa dạng ngôn ngữ:**
   - số kiểu Việt Nam (`1.000`, `100.000 BRL`);
   - đổi đơn vị (gam → kg);
   - tên danh mục viết bằng tiếng Việt kèm tên gốc;
   - tên riêng viết hoa trong khi dữ liệu viết thường (`Rio de Janeiro` → `rio de janeiro`);
   - mốc thời gian khác mặc định (`review_creation_date`).

## 3. Kiểm tra (06/11/2026)
- `python -m viqa.bench check-gold`: 125 câu, 0 vấn đề (mọi SQL chạy được và cho cùng kết quả qua 2 lần chạy).
- Oracle (`run --llm oracle --split all`): EA trong phạm vi 100%; lỗi chọn bảng/cột 0%.
- Độ khó (tự phân loại theo cấu trúc SQL): dễ 26 · trung bình 45 · khó 42 · ngoài phạm vi 12.

## 4. Chia dev/test
- **Phân tầng theo `group`**, tỷ lệ dev 40% (50 câu) / test 60% (75 câu), seed `20261106`.
- Các câu gần giống nhau (ghi "Họ câu gần giống" trong `notes`) luôn nằm cùng một phía. Lý do: few-shot lấy ví dụ từ dev; nếu câu "song sinh" của một câu test nằm trong dev thì câu test đó trở nên dễ một cách giả tạo.
- **Tập test chỉ dùng khi báo cáo.** Mọi tinh chỉnh prompt, chọn few-shot và chẩn đoán lỗi chỉ dùng dev (`--split dev`, mặc định). Chạy test phải thêm `--allow-test`.

| Nhóm | dev | test |
|---|---|---|
| single_table | 11 | 17 |
| multi_table | 11 | 17 |
| aggregate_rank | 12 | 17 |
| time_window | 11 | 17 |
| out_of_scope | 5 | 7 |

`cases.sample.yaml` (8 câu s01–s08) chỉ để kiểm thông đường ống, không thuộc bộ đo.
