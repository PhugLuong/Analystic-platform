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

## 5. Bộ giữ kín T30 (`cases_holdout.yaml`)
**Vì sao có.** Mọi bộ đo ở trên đã được dùng để chỉnh hệ thống: cả tập test của `cases.yaml` đã gián tiếp dùng để chỉnh từ khóa của bước kiểm SQL (T29b). Cần một bộ mới, soạn độc lập, để xem con số độ chính xác thật. Bộ này gồm 40 câu `ho01`–`ho40` (đơn bảng 8, nhiều bảng 12, theo thời gian 8, xếp hạng 8, ngoài phạm vi 4), tất cả `split: test`, `source: holdout-1411:<chủ đề>`.

**Cách soạn (14/11/2026).**
- Chỉ dựa vào lược đồ và 16 quy ước trong `manifest.yaml` cùng định nghĩa chỉ số trong `src/viqa/knowledge/builtin/`. Người soạn không xem kết quả đo, câu sai hay phân tích lỗi nào, và không đọc SQL vàng của `cases.yaml`.
- Chỉ đọc trường `question` của `cases.yaml` để tránh trùng chủ đề; chủ đề, ngưỡng và cách chia nhóm đều mới (ví dụ so sánh quý với quý, tỷ lệ cuối tuần, người bán bán cho nhiều bang, danh mục có phí vận chuyển/tiền hàng cao nhất).
- Giữ các nguyên tắc ở mục 2: đáp án duy nhất, từ đời thường ("bán chạy", "khách ruột", "ế") luôn được định nghĩa ngay trong câu, câu nêu ngưỡng ("trên 3", "từ 100", "ít nhất 500"), câu so sánh hai kỳ, câu tỷ lệ phần trăm.
- `build_holdout.py` chạy mọi `gold_sql` trên `data/olist.duckdb`; không chấp nhận kết quả rỗng, NULL, hay 0 ở câu một dòng; với câu top N thì kiểm giá trị thứ N khác giá trị thứ N+1 (không hòa ở ranh giới). `python -m viqa.bench check-gold --cases bench/retail/cases_holdout.yaml …` báo 0 vấn đề.

**Quy tắc đóng băng.**
1. Không sửa `question`, `gold_sql` hay `group` của bộ này sau khi đã chạy đo lần đầu. Nếu phát hiện SQL vàng sai thì ghi vào báo cáo và loại câu khỏi mẫu số, không thay bằng câu khác.
2. Chỉ xem số tổng (EA toàn bộ và theo nhóm). Không đọc từng câu sai, không dùng để chọn few-shot, chỉnh prompt, tri thức hay từ khóa.
3. Muốn kiểm tra thêm thì soạn một bộ giữ kín mới, không mở lại bộ này.
4. Chạy phải thêm `--allow-test`; chỉ chạy cho báo cáo cuối hoặc mốc phát hành.

## 6. Bộ giữ kín vòng 2 (T33) (`cases_holdout2.yaml`)
**Vì sao có.** Hai bộ giữ kín T30 (`cases_holdout.yaml` và BIRD `regional_sales`) đã được xem số tổng ba lần, và các bộ 30–50 câu có độ phân giải thấp: với Mistral Small, chỉ đổi câu chữ trong prompt cũng làm 2–3 câu trên 50 câu đổi kết quả dù hệ thống chạy tất định, nên không phân biệt được thay đổi cỡ 1–2 câu. Bộ này gồm 60 câu `hp01`–`hp60` (đơn bảng 10, nhiều bảng 18, theo thời gian 12, xếp hạng 14, ngoài phạm vi 6), tất cả `split: test`, `source: holdout-1511:<chủ đề>`. Cùng bộ BIRD `retail_world` (60 câu), tạo thành bộ giữ kín dành riêng cho **T12**.

**Cách soạn (15/11/2026).**
- Như T30: chỉ dựa vào lược đồ và 16 quy ước trong `manifest.yaml` cùng định nghĩa chỉ số trong `src/viqa/knowledge/builtin/`. Người soạn không xem kết quả đo, câu sai hay phân tích lỗi nào, và không đọc SQL vàng của `cases.yaml` hay `cases_holdout.yaml`.
- Chỉ đọc trường `question` của `cases.yaml` và `cases_holdout.yaml` để tránh trùng; không câu nào trùng chuỗi `question` (test kiểm). Chủ đề mới ví dụ: voucher, thẻ ghi nợ, khách mua của từ 3 người bán, đơn có người bán cùng bang với khách, tỷ lệ đơn thứ Hai, tăng trưởng số đơn tháng 11 so với tháng 10, tỷ lệ hủy theo quý, danh mục có thời gian giao dài nhất.
- Ngôn ngữ đa dạng: câu ngắn và dài, từ đời thường có định nghĩa ngay trong câu, câu nêu ngưỡng, so hai kỳ, tỷ lệ, theo từng nhóm, tháng và quý trong năm; 6 câu ngoài phạm vi (dữ liệu ngoài, thiếu cột, thiếu dữ liệu hoàn tiền, giả định, chi phí nội bộ, khảo sát NPS).
- `build_holdout2.py` chạy mọi `gold_sql` trên `data/olist.duckdb`; không chấp nhận kết quả rỗng, NULL, hay 0 ở câu một dòng; với câu top N thì kiểm giá trị thứ N khác giá trị thứ N+1. `python -m viqa.bench check-gold --cases bench/retail/cases_holdout2.yaml …` báo 0 vấn đề.

**Quy tắc đóng băng (giống mục 5, thêm các điểm sau).**
1. Không sửa `question`, `gold_sql` hay `group` sau khi đã chạy đo lần đầu. SQL vàng sai thì ghi vào báo cáo và loại câu khỏi mẫu số, không thay bằng câu khác.
2. Chỉ xem số tổng (EA toàn bộ và theo nhóm). Không đọc từng câu sai, không dùng để chọn few-shot, chỉnh prompt, tri thức hay từ khóa.
3. Chỉ dùng cho T12 (báo cáo cuối hoặc mốc phát hành); chạy phải thêm `--allow-test`. Cần kiểm tra thêm thì soạn bộ mới, không mở lại bộ này.

## 7. Bộ phát triển Olist 2 (T38) (`cases_dev2.yaml`)
**Vì sao có.** Bộ giữ kín vòng 2 (mục 6) cho thấy nhóm ngoài phạm vi chỉ đúng 3/6 (bộ dev cũ đúng 5/5) và nhóm xếp hạng 9/14. Cần một bộ **được xem từng câu** để chẩn đoán cả hai chiều: hệ thống trả lời câu lẽ ra phải từ chối, và từ chối câu trả lời được. Bộ gồm 30 câu `d2_01`–`d2_30`, tất cả `split: dev`, `source: olist-dev2-1611:<chủ đề>`. **Không dùng làm số liệu báo cáo.**

**Thành phần.** Ngoài phạm vi 10 (5 dạng × 2: thiếu cột như lợi nhuận và tồn kho, dữ liệu bên ngoài, dự báo hoặc thời điểm ngoài dữ liệu, thuộc tính cá nhân, câu "gần phạm vi" như hủy vì giao chậm và kênh quảng cáo; `notes` ghi `dạng N: <dữ liệu còn thiếu>`); 10 câu giống ngoài phạm vi nhưng trả lời được (nhiều bảng 6, đơn bảng 4; phí vận chuyển, số kỳ trả góp, ngày bàn giao cho vận chuyển, điểm đánh giá của đơn giao trễ, khối lượng sản phẩm, bang của người bán, loại thanh toán; `notes` ghi `giống ngoài phạm vi: …`); xếp hạng 8 (top N theo doanh thu, số lượng, số đơn; danh mục có ít nhất 500 đơn đã giao xếp theo tỷ lệ đơn nhiều món; đáy bảng; hạng thứ hai; tỷ lệ); theo thời gian 2.

**Cách soạn (16/11/2026).** Chỉ dựa vào lược đồ, 16 quy ước trong `manifest.yaml` và các thẻ trong `src/viqa/knowledge/builtin/`; không đọc các bộ câu khác, SQL vàng hay build script của chúng. `build_dev2.py` chạy mọi `gold_sql`, không chấp nhận kết quả rỗng, NULL, hay 0 ở câu một dòng, kiểm không hòa từ hạng 1 đến hạng N+1 ở câu xếp hạng, và so từng đáp án với một truy vấn viết khác cách (cửa sổ `RANK`, truy vấn con, `EXISTS`…). `check-gold` báo 0 vấn đề. `tests/test_t38.py` kiểm số câu, phân bố, `split`, mỗi dạng ngoài phạm vi có đúng 2 câu, và không câu nào trùng chuỗi `question` (hạ chữ thường, bỏ khoảng trắng hai đầu) với bất kỳ bộ nào khác trong `bench/` (chỉ đọc trường `question`).

**Quy tắc.** Bộ dev: được xem từng câu sai, dùng để chẩn đoán và chọn hướng sửa; không đưa vào số liệu báo cáo hay bộ giữ kín.

## 8. Bộ giữ kín vòng 4 (T59d) (`cases_holdout4.yaml`)
**Vì sao có.** Các bộ giữ kín trước đã được xem số tổng nhiều lần. Bộ này là bộ mới, **đóng băng ngay khi tạo**, dành cho phép đo cuối của đồ án. Gồm 30 câu `h4_01`–`h4_30` (đơn bảng 5, nhiều bảng 9, theo thời gian 7, xếp hạng 7, ngoài phạm vi 2), tất cả `split: test`, `source: holdout-2111:<chủ đề>`.

**Cách soạn (21/11/2026).** Chỉ dựa vào lược đồ, 16 quy ước trong `manifest.yaml` và định nghĩa chỉ số trong `src/viqa/knowledge/builtin/`; không xem kết quả đo, câu sai hay SQL vàng của bộ nào. Chỉ đọc trường `question` của `cases.yaml`, `cases_dev2.yaml`, `cases_holdout.yaml`, `cases_holdout2.yaml` để tránh trùng (test kiểm). Câu hỏi không nhắm vào một loại lỗi nào: câu ngắn và dài, có hoặc không có định nghĩa trong câu, ngưỡng, so hai kỳ, tỷ lệ, theo từng nhóm, xu hướng theo tháng, top N. `build_holdout4.py` chạy mọi `gold_sql` trên `data/olist.duckdb`, không chấp nhận kết quả rỗng, NULL, hay 0 ở câu một dòng, và kiểm giá trị thứ N khác thứ N+1 ở câu top N. `check-gold` báo 0 vấn đề.

**Quy tắc đóng băng.** Không sửa `question`, `gold_sql` hay `group` sau khi đã chạy đo lần đầu (SQL vàng sai thì ghi báo cáo và loại câu khỏi mẫu số); chỉ xem số tổng, không đọc từng câu sai, không dùng để chỉnh prompt, tri thức hay từ khóa; chạy phải thêm `--allow-test`, chỉ cho phép đo cuối.

## 9. Rà soát T63 (26/11)
Rà soát làm **trước** lượt đo cuối, không xem kết quả mô hình. Chỉ đổi cách nói câu hỏi; đáp án chuẩn (`gold_sql`) không đổi, kể cả ở các bộ giữ kín.
- `st26`: nói rõ "bao nhiêu khách hàng" mỗi bang (đáp án đếm `customer_unique_id`).
- `mt03`: nói rõ chỉ tính khách có đơn đã giao.
- `ar21`: nói rõ phần trăm trên tổng doanh thu của các danh mục.
- `ho03`: nói rõ tính trên mọi đơn hàng.
- `ho22`: nói rõ có đủ quý 1 đến 4.
- `h4_17`, `h4_18`, `h4_19`: nói rõ phạm vi tháng hoặc quý (tháng 1 đến 12, quý 1 đến 3, tháng 1 đến 6).
- `hp06`: chỉ tính các bang có người bán.
- `hp17`: nói rõ tổng tiền của những lần thanh toán trả góp từ 6 kỳ trở lên trong các đơn đã giao.
- `hp40`: nói rõ tính trên mọi đơn hàng có đánh giá.
