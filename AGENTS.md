# AGENTS.md — quy tắc cho coding agent (Sol / Codex)

Repo này là đồ án tốt nghiệp **ViQA**: hỏi đáp dữ liệu bán lẻ bằng tiếng Việt (Text-to-SQL + LLM), **tự xây dựng từ đầu**.
Đọc `docs/ARCHITECTURE.md` trước khi làm bất kỳ task nào.

## Nguồn gốc mã — bắt buộc
- **Không sao chép** mã, tài nguyên giao diện hay cấu hình từ Data Formulator hoặc bất kỳ dự án nào khác
  (kể cả mọi thư mục ngoài `D:\DoAnTotNghiep\viqa`). Chỉ dùng thư viện công khai qua trình quản lý gói (pip/npm).
- Ví dụ trong tài liệu chính thức của thư viện (FastAPI, React, Vega-Lite, …) được dùng làm mẫu ở mức cách gọi API.

## Nhận việc
- Mỗi lần chỉ làm **một task**, theo file đặc tả `D:\DoAnTotNghiep\planning\tasks\<TASK>.md` (ngoài repo, dùng đường dẫn tuyệt đối).
- Kiểm SHA-256 của file đặc tả (sau khi đổi `\r\n` → `\n`) khớp dòng `SHA-256 đã duyệt` trong `D:\DoAnTotNghiep\planning\ROADMAP.md`. Không khớp thì dừng và báo.
- Đặc tả mơ hồ hoặc mâu thuẫn với code: dừng, ghi câu hỏi vào báo cáo, không tự đoán.

## Phạm vi được sửa
- Chỉ các file đặc tả liệt kê. Không đưa dữ liệu (`*.csv`, `*.parquet`, `*.duckdb`), khóa API, `.env` vào git.

## Quy tắc code
- Python ≥ 3.11, type hint đầy đủ, hàm nhỏ; tên biến/hàm tiếng Anh, chuỗi hiển thị và prompt tiếng Việt.
- Lõi `viqa` **không** import `fastapi` (trừ `viqa/api/`).
- Mọi kiểu trao đổi giữa các bước nằm trong `viqa/contracts.py`; thêm trường phải có giá trị mặc định.
- Gọi LLM chỉ qua `viqa.llm.LLMClient`. Test dùng `FakeLLM`; **test không bao giờ gọi mạng hay LLM thật**.
- Không nới lỏng `viqa/safety.py` hay cấu hình read-only trong `viqa/catalog.py` nếu đặc tả không yêu cầu.
- Không dùng `monkeypatch.setattr(..., raising=False)`; không tắt test để cho xanh.

## Kiểm tra bắt buộc trước khi báo xong
```powershell
cd D:\DoAnTotNghiep\viqa
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python.exe -m pytest -q --basetemp=..\scratch\pytest-sol
```
- Gói được cài dạng editable (`pip install -e ".[dev]"`), không cần `PYTHONPATH`. Xóa `..\scratch\pytest-sol` sau khi chạy.
- Với mỗi hành vi mới: chứng minh test đỏ trước khi sửa (RED) và xanh sau khi sửa (GREEN); làm mutation như đặc tả yêu cầu.

Với phần web:
```powershell
cd web
npm ci
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

## Git
- Làm trên nhánh `task/<TASK>-<mô-tả-ngắn>` tạo từ `main`. Commit chỉ các file của task, stage từng file tường minh.
- Cấm: `git add .`/`-A`/`-f`, `push`, `fetch`, `rebase`, `reset`, `stash`, `checkout` file, `commit --amend`, `--no-verify`.
- Message commit tiếng Anh, dạng `feat(viqa): ...`/`fix(viqa): ...`, dòng cuối `Refs: <TASK>`.

## Báo cáo
Ghi `D:\DoAnTotNghiep\planning\reports\<TASK>.md` theo mẫu `D:\DoAnTotNghiep\planning\reports\TEMPLATE.md`:
file đã sửa, lệnh đã chạy và kết quả nguyên văn, RED/GREEN, mutation, sai khác so với đặc tả (kể cả nhỏ), câu hỏi mở.
