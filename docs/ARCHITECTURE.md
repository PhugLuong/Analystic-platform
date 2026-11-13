# Kiến trúc ViQA — hỏi đáp dữ liệu bán lẻ bằng tiếng Việt

ViQA (Vietnamese Query Answering) là hệ thống **tự xây dựng từ đầu** cho đồ án tốt nghiệp.
Data Formulator (Microsoft Research) chỉ được **tham khảo về tính năng** (hỏi bằng ngôn ngữ tự nhiên → bảng + biểu đồ Vega-Lite,
hiển thị từng bước của tác tử) và dùng làm **hệ thống đối chứng** trong thực nghiệm. Repo không chứa mã nào của Data Formulator
hay của dự án khác.

## 1. Nguyên tắc

1. **Lõi độc lập, giao diện mỏng.** Toàn bộ xử lý nằm trong gói `viqa` (`src/viqa/`); lớp API (`viqa.api`, FastAPI) chỉ chuyển
   sự kiện của pipeline ra HTTP/SSE; giao diện (`web/`, React) chỉ hiển thị. Benchmark, test và thực nghiệm chạy không cần giao diện.
2. **Đo trước, tối ưu sau.** Mọi thay đổi prompt/pipeline phải kèm số EA/VSR/SCR trên tập `dev`. Tập `test` chỉ dùng để báo cáo.
3. **Số liệu do chương trình tính.** LLM lập kế hoạch, sinh SQL và diễn giải; thống kê và phép tính do Python/DuckDB làm.
4. **An toàn nhiều lớp.** Kiểm SQL bằng parser, DuckDB mở chế độ chỉ đọc, tắt truy cập file/mạng, giới hạn thời gian và số dòng.
5. **Tái lập được.** `temperature=0`, cấu hình qua biến môi trường `VIQA_*`, không mô hình dự phòng khi đo,
   mỗi lượt đo ghi commit, hash prompt, token, độ trễ.

## 2. Luồng xử lý một câu hỏi

```
câu hỏi tiếng Việt
  │
  ├─(1) SchemaContext      catalog.py + manifest.py   bảng, cột, kiểu, giá trị mẫu, PK/FK, mô tả + quy ước tiếng Việt
  ├─(2) LinkingHints       linking.py     ánh xạ cụm từ tiếng Việt → bảng/cột/giá trị (từ điển miền)
  ├─(3) AnalysisPlan       planner.py     trong phạm vi?, ý định, bảng, chỉ số, chiều, bộ lọc        [LLM]
  │       └─ ngoài phạm vi dữ liệu bảng ──► rag/ (BM25 trên tài liệu đã nạp) ──► câu trả lời văn bản  [LLM]
  ├─(4) SQLCandidate       sqlgen.py      một câu SELECT theo AnalysisPlan                            [LLM]
  ├─(5) SafetyVerdict      safety.py      đúng 1 câu đọc, không DDL/DML, không hàm đọc file
  ├─(6) ExecutionResult    executor.py    DuckDB read-only, timeout, giới hạn dòng; kiểm answer_shape
  │       └─ lỗi thực thi / kết quả bất thường ──► repair.py (≤ 2 lần) ──► (5)                    [LLM]
  ├─(7) ResultStats        stats.py       trung bình, trung vị, min/max, ngoại lai, chênh lệch %
  ├─(8) Insight            insight.py     sự kiện / phép tính / nhận xét, chỉ dựa trên ResultStats   [LLM]
  └─(9) ChartSpec          chart.py       chọn loại biểu đồ theo luật, sinh Vega-Lite
```

`pipeline.py` điều phối và phát chuỗi `Event`; API stream chúng qua SSE để giao diện hiện từng bước.
Lỗi an toàn (bước 5) **không** đi vào vòng sửa lỗi.

## 3. Cấu trúc repo

```
viqa/                             repo đồ án (D:\DoAnTotNghiep\viqa)
├── src/viqa/
│   ├── config.py  contracts.py   cấu hình VIQA_*; mọi kiểu trao đổi giữa các bước (Pydantic)
│   ├── catalog.py  manifest.py   DuckDB chỉ đọc + SchemaContext; manifest tiếng Việt
│   ├── safety.py  executor.py    kiểm SQL chỉ đọc (sqlglot); thực thi có timeout/giới hạn dòng
│   ├── llm.py  prompts/          LLMClient (LiteLLM) + FakeLLM; prompt tiếng Việt mỗi bước một file
│   ├── linking.py planner.py sqlgen.py repair.py stats.py insight.py chart.py
│   ├── pipeline.py               điều phối, phát Event
│   ├── rag/                      nạp tài liệu, chia đoạn, BM25
│   ├── datasets/                 nạp bộ dữ liệu (Olist) vào DuckDB
│   ├── bench/                    benchmark: câu hỏi, so khớp, EA/VSR/SCR
│   └── api/                      FastAPI: /api/ask (SSE), schema, lịch sử, tài liệu, kết quả benchmark
├── web/                          giao diện React + TypeScript + Vite (tự viết)
├── tests/                        test (không gọi LLM thật, không dùng dữ liệu thật)
├── bench/retail/                 manifest, câu hỏi benchmark, SQL chuẩn, chia dev/test
└── docs/                         tài liệu kiến trúc
../data/                          CSV gốc và file .duckdb (không đưa vào git)
../planning/                      đặc tả task, báo cáo, quy trình (ngoài repo)
../ref/                           (tùy chọn) bản Data Formulator gốc — chỉ để đọc tính năng và chạy đối chứng
```

## 4. Hợp đồng dữ liệu (`contracts.py`)

| Kiểu | Do bước nào tạo | Nội dung chính |
|---|---|---|
| `SchemaContext` | catalog | `tables[]` (tên, cột, kiểu, mẫu, mô tả), `foreign_keys[]`, `to_prompt()` |
| `AnalysisPlan` | planner | `in_scope`, `intent`, `tables`, `metrics`, `dimensions`, `filters`, `answer_shape` |
| `SQLCandidate` | sqlgen / repair | `sql`, `rationale` |
| `SafetyVerdict` | safety | `ok`, `reason` |
| `ExecutionResult` | executor | `columns`, `rows`, `row_count`, `truncated`, `error`, `elapsed_ms` |
| `Attempt` | pipeline | mỗi lần thử SQL: `sql`, `stage` (`initial`/`repair`), `error`, `safety_rejected` |
| `Answer` | pipeline | toàn bộ kết quả + `attempts[]` + `usage` + `timings_ms` |
| `Event` | pipeline | `type` ∈ {`schema`,`plan`,`sql`,`repair`,`result`,`stats`,`insight`,`chart`,`rag`,`error`,`done`}, `payload` |

Thêm trường mới phải có giá trị mặc định; đổi tên/xóa trường phải ghi trong đặc tả task.

## 5. An toàn truy vấn

- `safety.check_read_only(sql, allowed_tables)`: parse bằng sqlglot (dialect `duckdb`); đúng **một** câu lệnh; gốc là truy vấn đọc;
  cấm DDL/DML/`PRAGMA`/`COPY`/`ATTACH`/`INSTALL`/`LOAD`/`SET`/…; cấm hàm đọc file/mạng; chỉ cho bảng có trong catalog.
- `catalog`: `duckdb.connect(db_path, read_only=True)`, `enable_external_access=false`, tắt tự cài/tải extension, khóa cấu hình.
- `executor`: ngắt truy vấn khi quá `query_timeout_s`, lấy tối đa `row_limit` dòng.
- Lỗi do mô hình viết sai (không phân tích được, bảng không có, nhiều câu lệnh, SQL rỗng) có `repairable = True`: đi vào vòng
  tự sửa như lỗi thực thi, dùng chung `max_repairs`. Câu lệnh ghi, hàm bị cấm, schema khác vẫn bị chặn ngay, không sửa.

## 6. Benchmark và độ đo

- Mỗi câu: `id`, `question`, `gold_sql`, `group` (`single_table`, `multi_table`, `aggregate_rank`, `time_window`, `out_of_scope`),
  `split` (`dev`/`test`), `ordered`.
- **EA**: kết quả thực thi khớp kết quả `gold_sql` theo quy tắc cố định trong `viqa/bench/compare.py`.
- **VSR**: SQL cuối thực thi không lỗi / số câu trong phạm vi.
- **SCR**: câu lỗi thực thi ở lần đầu nhưng sửa thành công / số câu lỗi ở lần đầu.
- Ghi thêm độ trễ, token, số lời gọi LLM; báo cáo theo nhóm, độ khó, mô hình.

## 7. API

FastAPI trong `viqa.api` cung cấp `/api/health`, `/api/schema`, xem trước bảng tại
`/api/tables/{name}/preview`, danh sách `/api/models`, cùng API phiên và kết quả dưới
`/api/sessions`. Endpoint `/api/sessions/{sid}/ask` phát tiến trình hỏi đáp qua SSE.

**Đăng nhập** (T14a, `viqa.auth`):
- **Bật:** `VIQA_AUTH=1`. Có hai vai trò: `user` (người dùng nghiệp vụ) và `admin` (quản trị viên).
- **Mật khẩu và token:** mật khẩu băm bằng scrypt. Token đăng nhập nằm trong cookie `viqa_auth`
  (`HttpOnly`, `SameSite=Lax`); cơ sở dữ liệu chỉ lưu SHA-256 của token.
- **Kiểm quyền:** một dependency chung kiểm đăng nhập, rồi kiểm quyền theo `{wid}` và `{sid}`. Workspace mẫu dùng
  chung; workspace tải lên chỉ chủ và quản trị viên thấy; phiên thuộc về người tạo. Không có quyền thì trả 404.
- **Chỉ quản trị viên:** sửa tri thức chung và `/api/users`.
- **Page View:** tách theo người dùng.
- **Quản trị viên đầu tiên:** tạo bằng `python -m viqa.users add <tên> --role admin`.

**Báo cáo storytelling** (T18a, `viqa.report`):
- **Chạy:** khi planner xếp câu hỏi vào loại `report`, pipeline dừng sau bước lập kế hoạch. Tác tử lập tối đa
  `VIQA_REPORT_STEPS` câu phân tích (mặc định 5) và chạy từng câu qua pipeline với nhận xét tắt. Mỗi câu được lưu thành
  một kết quả có `origin: "report"`. Cuối cùng một lần gọi LLM viết báo cáo từ các dữ kiện đã tính.
- **Kiểm số:** mọi con số trong báo cáo được kiểm như ở phần nhận xét. Mục không đạt thì thay bằng dữ kiện, gạch đầu
  dòng không đạt thì bị bỏ.
- **Từ Page View:** `POST /api/sessions/{sid}/report` viết báo cáo từ các kết quả đã chọn, cho tác tử chạy thêm
  tối đa 3 phân tích.
- **Sửa:** `PUT /api/sessions/{sid}/results/{rid}/report` sửa lời văn, thứ tự và xóa mục, nhưng không thêm tham chiếu
  mới.

## 8. Không gian làm việc

`viqa.workspaces` nhập CSV, TSV, JSON, XLSX hoặc dữ liệu dán vào một DuckDB riêng và tự tạo manifest tiếng Việt.
Kết nối ghi chỉ tồn tại trong lúc nhập và được phép đọc file nguồn; mọi thao tác hỏi đáp, xem lược đồ và xem trước sau đó
đều đi qua `Catalog` chỉ đọc với truy cập file/mạng bị khóa.

Không gian mới được dựng trong thư mục `.tmp-*` rồi công bố bằng đổi tên nguyên tử. Khi sửa, hệ thống sao chép không
gian sang `.tmp-*`, kiểm lại bằng `Catalog`, đổi thư mục hiện tại thành `.old-*`, đưa bản mới vào vị trí chính thức rồi
xóa bản cũ. Khi khởi động, registry dọn bản tạm và phục hồi bản `.old-*` mới nhất nếu lần đổi tên trước bị gián đoạn.

## 9. Tri thức 3 tầng (D12, task T09)

| Tầng | Nội dung | Nơi lưu | Dùng ở |
|---|---|---|---|
| A. Tri thức miền | Định nghĩa chỉ số, quy tắc chung, từ đồng nghĩa; theo gói (`ban_le`, `kinh_doanh_chung`) | `viqa/knowledge/builtin/<gói>/*.md` (chỉ đọc) + `VIQA_KNOWLEDGE_ROOT/<gói>/*.md` (tùy chỉnh qua API) | Lược đồ trong prompt planner, sinh SQL, sửa lỗi |
| B. Tri thức workspace | Mô tả bảng/cột, quy ước nghiệp vụ (`conventions_vi`) | `manifest.yaml` của workspace | Như trên; ưu tiên hơn A khi mâu thuẫn |
| C. Phương pháp phân tích | Quy trình, khung phân tích, chọn biểu đồ, nhận xét, báo cáo; mỗi mục có `kinds` (`describe`/`analyze`/`report`) | `viqa/knowledge/builtin/phuong_phap/` | Nhận xét, tài liệu mô tả dữ liệu, báo cáo (T17, T21, T18) |

Mỗi mục là Markdown có phần đầu YAML (`title`, `tier`, `tags`, `always_apply`, `kinds`). Mỗi câu hỏi:
mục tầng A có `always_apply` luôn được đưa vào; các mục khác được tìm bằng BM25 trên văn bản đã bỏ dấu
(âm tiết + cặp âm tiết liền nhau; tiêu đề nặng ×3, thẻ ×2), lấy tối đa `VIQA_KNOWLEDGE_TOP_K` mục, bỏ mục dưới 35% điểm
của mục tốt nhất. Kết quả nằm trong `SchemaContext.knowledge`, được in sau quy ước nghiệp vụ, kèm sự kiện SSE `knowledge`
(tiêu đề các mục đã dùng). `VIQA_KNOWLEDGE=0`, hoặc không truyền kho vào `Pipeline`, cho prompt giống hệt trước T09
(dùng cho ablation); `meta.json` của benchmark ghi `knowledge` và `knowledge_sha256`.

