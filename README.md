# ViSight (mã nguồn `viqa`): hỏi đáp dữ liệu bán lẻ bằng tiếng Việt

Đồ án tốt nghiệp: hệ thống hỏi đáp dữ liệu bán lẻ bằng tiếng Việt sử dụng Text-to-SQL và mô hình ngôn ngữ lớn.
Người dùng đặt câu hỏi tiếng Việt. Hệ thống lập kế hoạch, sinh một câu SQL chỉ đọc, kiểm an toàn rồi thực thi trên DuckDB.
Nếu câu SQL lỗi, hệ thống tự sửa. Thống kê được tính bằng code. Kết quả trả về gồm bảng, biểu đồ Vega-Lite và nhận xét định lượng.

Toàn bộ mã nguồn trong repo này do đồ án tự xây dựng. Data Formulator (Microsoft Research) chỉ được tham khảo về tính năng
và dùng làm hệ thống đối chứng trong thực nghiệm. Repo không chứa mã nào của Data Formulator.

- Kiến trúc: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Dữ liệu: Brazilian E-Commerce Public Dataset by Olist (CC BY-NC-SA 4.0). Dữ liệu không đưa vào git.

Hệ thống có hai phần, chạy ở hai cửa sổ terminal riêng:

| Phần | Công nghệ | Thư mục | Địa chỉ |
|---|---|---|---|
| Backend (API) | Python, FastAPI, DuckDB, LiteLLM | `.` (gốc repo) | `http://127.0.0.1:8000` |
| Frontend (web) | React, TypeScript, Vite | `web/` | `http://localhost:5173` |

Frontend gọi API qua đường dẫn `/api`. Vite chuyển tiếp các đường dẫn này sang cổng 8000, gồm cả luồng SSE.

## 1. Yêu cầu

- Windows 10/11 với PowerShell. Các lệnh dưới đây viết cho PowerShell.
- Python **3.11 trở lên** (đồ án dùng 3.13; trình chạy `py` có sẵn khi cài Python từ python.org).
- Node.js **24 trở lên** (kèm `npm`).
- Khóa API của ít nhất một mô hình: Gemini (`GEMINI_API_KEY`) hoặc một máy chủ tương thích OpenAI.
  Nếu chỉ muốn xem giao diện, có thể bỏ qua khóa và chạy chế độ giả lập (mục 5).

Thư mục làm việc giả định như sau. Dữ liệu nằm **ngoài** repo, cạnh thư mục `viqa`:

```text
DoAnTotNghiep\
├── viqa\                  repo này
└── data\
    ├── raw\olist\         9 file CSV gốc của Olist
    └── olist.duckdb       tạo ra ở bước 3
```

## 2. Cài đặt backend

Chạy tại thư mục gốc repo:

```powershell
cd D:\DoAnTotNghiep\viqa
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy .env.example .env
```

Mở `.env` rồi điền:

| Biến | Ý nghĩa |
|---|---|
| `GEMINI_API_KEY` | Khóa Gemini, dùng cho mô hình mặc định `gemini-flash-lite` |
| `VIQA_MISTRAL_API_BASE`, `MISTRAL_API_KEY` | Địa chỉ và khóa máy chủ Mistral tương thích OpenAI (không bắt buộc) |
| `VIQA_DB_PATH` | **Bắt buộc.** Đường dẫn file DuckDB Olist, ví dụ `..\data\olist.duckdb` |

Mô hình nào thiếu biến môi trường sẽ không hiện trong ô chọn mô hình trên web. Danh sách mô hình nằm ở
[config/models.yaml](config/models.yaml). Không đưa `.env` vào git và không chia sẻ khóa.

## 3. Dựng cơ sở dữ liệu Olist (một lần)

1. Tải bộ dữ liệu [olistbr/brazilian-ecommerce](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (version 2) từ Kaggle.
2. Giải nén 9 file CSV vào `D:\DoAnTotNghiep\data\raw\olist\`.
3. Tạo file DuckDB và kiểm tra nó khớp manifest:

```powershell
cd D:\DoAnTotNghiep\viqa
.\.venv\Scripts\python.exe -m viqa.datasets.olist build --src ..\data\raw\olist --out ..\data\olist.duckdb
.\.venv\Scripts\python.exe -m viqa.datasets.olist check --db ..\data\olist.duckdb --manifest bench\retail\manifest.yaml
```

Lệnh `build` kiểm SHA-256 từng file CSV trước khi nạp; muốn tạo lại file đã có thì thêm `--force`. Lệnh `check` báo
`Số vấn đề: 0` là đạt.

## 4. Chạy backend

```powershell
cd D:\DoAnTotNghiep\viqa
.\.venv\Scripts\python.exe -m viqa.api
```

- Phải chạy từ thư mục gốc repo: server đọc `.env` và `config/` theo thư mục hiện tại.
- Đổi địa chỉ hoặc cổng bằng `--host` và `--port`. Nếu đổi cổng, sửa `target` trong `web/vite.config.ts` cho khớp.
- Kiểm tra server: mở `http://127.0.0.1:8000/api/health`.
- Phiên hỏi đáp được lưu trong `workspaces\sessions.sqlite`. Dữ liệu người dùng tải lên được lưu trong `workspaces\`.
  Cả hai đều tự tạo và không đưa vào git.
- Đăng nhập bật mặc định (`VIQA_AUTH=1`). Tạo quản trị viên đầu tiên bằng
  `.\.venv\Scripts\python.exe -m viqa.users add admin --role admin`; đặt `VIQA_AUTH=0` để tắt khi chạy cục bộ.

## 5. Chạy frontend

Mở **terminal thứ hai**, giữ backend đang chạy ở terminal đầu:

```powershell
cd D:\DoAnTotNghiep\viqa\web
npm ci
npm run dev
```

Chỉ cần chạy `npm ci` lần đầu hoặc khi `package-lock.json` thay đổi. Sau đó mở `http://localhost:5173` trong trình duyệt.

### Chế độ giả lập (không gọi LLM)

Dùng để xem giao diện hoặc kiểm thử mà không tốn quota. Vẫn cần `VIQA_DB_PATH` trỏ tới file Olist.

```powershell
cd D:\DoAnTotNghiep\viqa
.\.venv\Scripts\python.exe -m viqa.api --fake-llm
```

Chế độ này tự tạo hai tài khoản demo: `admin` / `admin1234` (quản trị viên) và `analyst` / `analyst1234` (người dùng).

Terminal thứ hai vẫn chạy `npm run dev` trong `web\` như trên.

### Bản build tĩnh

`npm run build` tạo bản build trong `web\dist\`, chỉ dùng để kiểm tra build. Server API không phục vụ thư mục này,
nên khi dùng hằng ngày vẫn chạy `npm run dev`.

## 6. Kiểm tra mã

Backend, chạy tại gốc repo:

```powershell
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python.exe -m pytest -q --basetemp=..\scratch\pytest
```

Frontend, chạy trong `web\`:

```powershell
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

Trên Windows, chạy Vitest từ đường dẫn có chữ ổ đĩa viết hoa `D:\…`. Đường dẫn chữ thường `d:/…` có thể làm mọi bộ
test báo lỗi `failed to find the current suite`.

## 7. Benchmark (tùy chọn)

Bộ câu hỏi Olist nằm ở `bench/retail/`, bộ BIRD Việt hóa ở `bench/bird/`. Ví dụ chạy 5 câu tập dev:

```powershell
.\.venv\Scripts\python.exe -m viqa.bench check-gold --cases bench\retail\cases.yaml --db ..\data\olist.duckdb
.\.venv\Scripts\python.exe -m viqa.bench run --cases bench\retail\cases.yaml --db ..\data\olist.duckdb --split dev --limit 5
```

Kết quả được ghi vào `bench\runs\<run-id>\`. Tập `test` chỉ chạy khi có `--allow-test`; xem
[bench/retail/README.md](bench/retail/README.md).

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `Lỗi: chưa đặt VIQA_DB_PATH` | Điền `VIQA_DB_PATH` trong `.env` và chạy server từ gốc repo |
| Web báo không kết nối được API | Kiểm backend còn chạy ở cổng 8000 và `/api/health` mở được |
| Ô chọn mô hình trống hoặc thiếu mô hình | Thiếu khóa API trong `.env`; khởi động lại backend sau khi sửa |
| Gemini báo `503` hoặc `429` | Gói miễn phí đang quá tải hoặc hết hạn mức; đợi rồi thử lại |
