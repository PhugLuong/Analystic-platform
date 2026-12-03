# ViSight: hỏi đáp dữ liệu bán lẻ bằng tiếng Việt

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-24%2B-339933?logo=nodedotjs&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-read--only-FFF000?logo=duckdb&logoColor=black)
![License](https://img.shields.io/badge/license-MIT-blue)

ViSight cho phép người không biết SQL đặt câu hỏi về dữ liệu bán hàng bằng tiếng Việt, ví dụ "5 danh mục có doanh thu cao nhất năm 2018?", và nhận lại bảng kết quả, biểu đồ cùng nhận xét định lượng. Hệ thống dùng mô hình ngôn ngữ lớn để lập kế hoạch và sinh một câu truy vấn SQL chỉ đọc, kiểm tra truy vấn bằng chương trình, thực thi trên DuckDB và tự sửa khi truy vấn lỗi. Mọi con số trong nhận xét đều được tính bằng mã, không do mô hình tự đưa ra.

Đây là mã nguồn của đồ án tốt nghiệp "Hệ thống hỏi đáp dữ liệu bán lẻ bằng tiếng Việt sử dụng Text-to-SQL và mô hình ngôn ngữ lớn". Gói Python có tên `viqa`.

![Màn hình hỏi đáp: biểu đồ và bảng kết quả bên trái, trợ lý với các bước xử lý và nhận xét bên phải](docs/images/hoi-dap.png)

## Mục lục

- [Tính năng](#tính-năng)
- [Cách hệ thống trả lời một câu hỏi](#cách-hệ-thống-trả-lời-một-câu-hỏi)
- [Kết quả đánh giá](#kết-quả-đánh-giá)
- [Giao diện](#giao-diện)
- [Công nghệ và cấu trúc thư mục](#công-nghệ-và-cấu-trúc-thư-mục)
- [Cài đặt và chạy](#cài-đặt-và-chạy)
- [Kiểm thử](#kiểm-thử)
- [Benchmark](#benchmark)
- [Lỗi thường gặp](#lỗi-thường-gặp)
- [Giấy phép và dữ liệu](#giấy-phép-và-dữ-liệu)

## Tính năng

- **Nạp dữ liệu của người dùng:** tạo không gian làm việc từ tệp CSV, TSV, JSON, XLSX hoặc bảng dán từ Excel (tối đa 10 tệp, mỗi tệp đến 50 MB). Hệ thống tự suy ra kiểu dữ liệu, khóa chính, khóa ngoại và có thể nhờ AI đề xuất mô tả cột để người dùng duyệt.
- **Sơ đồ quan hệ:** xem và chỉnh quan hệ giữa các bảng trước khi hỏi.
- **Hỏi đáp tiếng Việt:** hiển thị từng bước xử lý, câu SQL đã chạy, bảng kết quả, biểu đồ Vega-Lite có thể tùy chỉnh và nhận xét đã đối chiếu số liệu. Hỏi tiếp dựa trên kết quả trước được hỗ trợ.
- **Từ chối câu hỏi ngoài phạm vi** dữ liệu và hỏi lại khi câu hỏi mơ hồ.
- **Tri thức nghiệp vụ:** quy ước gắn với từng bộ dữ liệu (ví dụ doanh thu chỉ tính đơn đã giao) và kho tri thức bán lẻ chung (định nghĩa chỉ số, cách tính tăng trưởng, tỷ trọng).
- **Trang Tổng quan và báo cáo:** ghim kết quả thành trang tổng quan, sinh báo cáo phân tích từ trang và xuất HTML hoặc PDF.
- **Tài khoản và phân quyền:** đăng nhập, đăng ký chờ duyệt, hai vai trò quản trị viên và người dùng. Mỗi người chỉ thấy không gian làm việc của mình.
- **Hai loại mô hình:** Gemini 3.5 Flash-Lite qua dịch vụ đám mây hoặc Mistral Small 3.2 24B tự triển khai trên máy chủ tương thích OpenAI. Có thể chọn mô hình ngay trên giao diện.

## Cách hệ thống trả lời một câu hỏi

1. **Dựng ngữ cảnh lược đồ:** tên bảng, cột, kiểu dữ liệu, vài giá trị mẫu, khóa, mô tả tiếng Việt, quy ước nghiệp vụ và hồ sơ dữ liệu do chương trình đo.
2. **Thêm tri thức nghiệp vụ** liên quan tới câu hỏi.
3. **Lập kế hoạch:** mô hình xác định câu hỏi có nằm trong phạm vi dữ liệu không, cần bảng nào, chỉ số nào, lọc theo điều kiện gì.
4. **Sinh một câu SQL**, không sinh nhiều câu để bỏ phiếu.
5. **Kiểm tra truy vấn:** chỉ chấp nhận một câu lệnh đọc dữ liệu, chặn DDL, DML và hàm đọc tệp; thêm các kiểm tra tất định như phép nối làm lặp dòng hay định dạng ngày sai.
6. **Thực thi** trên DuckDB mở ở chế độ chỉ đọc, có giới hạn thời gian và số dòng. Nếu truy vấn lỗi hoặc bị chặn, mô hình được sửa tối đa hai lần.
7. **Tính số liệu chính, chọn biểu đồ và viết nhận xét.** Câu nào nêu con số không có trong dữ kiện sẽ bị loại trước khi hiển thị.

Khi hỏi đáp, chỉ lược đồ, vài giá trị mẫu và câu hỏi được gửi tới mô hình. Toàn bộ dữ liệu không rời máy chủ. Chi tiết kiến trúc ở [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Kết quả đánh giá

Thực nghiệm dùng 401 câu hỏi kiểm tra trên sáu cơ sở dữ liệu: Olist, bộ cửa hàng `vnstore` có lược đồ tiếng Việt và bốn cơ sở dữ liệu bán lẻ của BIRD được Việt hóa câu hỏi. Cấu hình đo: `temperature = 0`, mỗi câu sinh một truy vấn, sửa lỗi tối đa hai lần.

| Chỉ số | Gemini 3.5 Flash-Lite | Mistral Small 3.2 24B |
|---|---|---|
| Độ chính xác thực thi, lượt đo thứ nhất (356 câu chưa gặp) | 93,3% | 83,4% |
| Độ chính xác thực thi, phiên bản cuối (cùng 356 câu) | 94,4% | 84,6% |
| Độ chính xác thực thi, bộ kiểm tra độc lập 4 (45 câu) | 91,1% | 80,0% |
| Tự sửa lỗi thành công (sau khi sửa cho kết quả đúng) | 80,8% | 80,9% |
| Tỷ lệ lỗi chọn bảng, cột | 4,2% | 11,0% |
| Mức tăng so với cấu hình chỉ gửi lược đồ và câu hỏi | +19,1 điểm | +23,6 điểm |

Lượt đo thứ nhất là ước lượng chính trên câu hỏi hệ thống chưa gặp. Các bộ câu hỏi và cách chấm nằm trong [bench/](bench/).

## Giao diện

| Nạp dữ liệu | Sơ đồ quan hệ |
|---|---|
| ![Tạo không gian làm việc từ tệp](docs/images/nap-du-lieu.png) | ![Sơ đồ quan hệ giữa các bảng Olist](docs/images/so-do-quan-he.png) |
| **Trang Tổng quan** | **Báo cáo phân tích** |
| ![Trang Tổng quan với các biểu đồ đã ghim](docs/images/trang-tong-quan.png) | ![Báo cáo phân tích sinh từ trang Tổng quan](docs/images/bao-cao.png) |

## Công nghệ và cấu trúc thư mục

| Phần | Công nghệ |
|---|---|
| Lõi xử lý và API | Python 3.11+, FastAPI, DuckDB, sqlglot, LiteLLM, Pydantic |
| Giao diện | React 19, TypeScript, Vite, Redux Toolkit, Vega-Lite |
| Lưu trữ | DuckDB cho dữ liệu nghiệp vụ, SQLite cho tài khoản và phiên hỏi đáp, Markdown cho tri thức |
| Truy xuất tri thức | BM25 và vector nhúng BGE-M3 qua ONNX Runtime, chỉ dùng khi kho tri thức vượt ngân sách độ dài |

```text
.
├── src/viqa/        lõi xử lý: pipeline, kiểm tra SQL, thực thi, nhận xét, báo cáo, API (viqa.api)
│   ├── prompts/     lời nhắc cho mô hình
│   └── knowledge/   kho tri thức bán lẻ có sẵn
├── web/             giao diện React
├── config/          danh sách mô hình (models.yaml)
├── bench/           bộ câu hỏi đánh giá: Olist, vnstore, BIRD Việt hóa, kiểm tra bảo mật
├── tests/           kiểm thử phía máy chủ (pytest)
└── docs/            kiến trúc và ảnh giao diện
```

## Cài đặt và chạy

Hệ thống gồm hai phần chạy ở hai cửa sổ terminal:

| Phần | Thư mục | Địa chỉ |
|---|---|---|
| Máy chủ API | gốc repo | `http://127.0.0.1:8000` |
| Giao diện web | `web/` | `http://localhost:5173` |

Giao diện gọi API qua đường dẫn `/api`. Vite chuyển tiếp các yêu cầu này sang cổng 8000, kể cả luồng sự kiện SSE.

### Yêu cầu

- Windows 10 hoặc 11 với PowerShell. Các lệnh dưới đây viết cho PowerShell.
- Python 3.11 trở lên. Trình chạy `py` có sẵn khi cài Python từ python.org.
- Node.js 24 trở lên, kèm `npm`.
- Khóa API Gemini, hoặc địa chỉ và khóa của một máy chủ tương thích OpenAI chạy Mistral Small 3.2. Nếu chỉ muốn xem giao diện, có thể bỏ qua bước này và dùng [chế độ giả lập](#chế-độ-giả-lập).

Dữ liệu nằm ngoài repo, trong thư mục `data` đặt cạnh thư mục mã nguồn:

```text
<thư mục làm việc>\
├── viqa\                 repo này
└── data\
    ├── raw\olist\        9 tệp CSV gốc của Olist
    └── olist.duckdb      tạo ở bước 4
```

### 1. Tải mã nguồn

```powershell
git clone https://github.com/PhugLuong/Analystic-platform.git viqa
cd viqa
```

### 2. Cài đặt máy chủ

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy .env.example .env
```

### 3. Cấu hình `.env`

| Biến | Ý nghĩa |
|---|---|
| `VIQA_DB_PATH` | **Bắt buộc.** Đường dẫn tệp DuckDB của Olist, ví dụ `..\data\olist.duckdb` |
| `GEMINI_API_KEY` | Khóa Gemini cho mô hình mặc định `gemini-flash-lite` |
| `VIQA_MISTRAL_API_BASE`, `MISTRAL_API_KEY` | Địa chỉ và khóa máy chủ Mistral tương thích OpenAI, không bắt buộc |
| `VIQA_AUTH` | Bật đăng nhập (mặc định `1`); đặt `0` để tắt khi chạy thử trên máy cá nhân |

Mô hình nào thiếu biến môi trường sẽ không xuất hiện trong ô chọn mô hình. Danh sách mô hình nằm ở [config/models.yaml](config/models.yaml). Tệp `.env` đã được loại khỏi git; không chia sẻ khóa API.

### 4. Dựng cơ sở dữ liệu Olist (một lần)

1. Tải bộ dữ liệu [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (phiên bản 2) từ Kaggle.
2. Giải nén 9 tệp CSV vào `..\data\raw\olist\`.
3. Tạo tệp DuckDB và kiểm tra:

```powershell
.\.venv\Scripts\python.exe -m viqa.datasets.olist build --src ..\data\raw\olist --out ..\data\olist.duckdb
.\.venv\Scripts\python.exe -m viqa.datasets.olist check --db ..\data\olist.duckdb --manifest bench\retail\manifest.yaml
```

Lệnh `build` kiểm tra mã SHA-256 của từng tệp CSV trước khi nạp; thêm `--force` để tạo lại tệp đã có. Lệnh `check` báo `Số vấn đề: 0` là đạt.

### 5. Chạy máy chủ API

Chạy từ thư mục gốc repo, vì máy chủ đọc `.env` và `config/` theo thư mục hiện tại:

```powershell
.\.venv\Scripts\python.exe -m viqa.users add admin --role admin
.\.venv\Scripts\python.exe -m viqa.api
```

Lệnh đầu tạo tài khoản quản trị viên đầu tiên và hỏi mật khẩu; chỉ cần chạy một lần. Mở `http://127.0.0.1:8000/api/health` để kiểm tra máy chủ. Đổi địa chỉ hoặc cổng bằng `--host` và `--port`; nếu đổi cổng, sửa `target` trong `web/vite.config.ts` cho khớp. Phiên hỏi đáp và dữ liệu người dùng tải lên được lưu trong `workspaces\`, thư mục này tự tạo và không đưa vào git.

### 6. Chạy giao diện web

Mở terminal thứ hai, giữ máy chủ đang chạy ở terminal đầu:

```powershell
cd web
npm ci
npm run dev
```

`npm ci` chỉ cần chạy lần đầu hoặc khi `package-lock.json` thay đổi. Sau đó mở `http://localhost:5173` và đăng nhập bằng tài khoản vừa tạo.

### Chế độ giả lập

Chế độ này không gọi mô hình ngôn ngữ, dùng để xem giao diện hoặc chạy thử mà không cần khóa API. Vẫn cần `VIQA_DB_PATH` trỏ tới tệp Olist.

```powershell
.\.venv\Scripts\python.exe -m viqa.api --fake-llm
```

Chế độ giả lập tự tạo hai tài khoản demo `admin` / `admin1234` (quản trị viên) và `analyst` / `analyst1234` (người dùng). Chỉ dùng các tài khoản này khi chạy thử trên máy cá nhân. Giao diện vẫn chạy bằng `npm run dev` trong `web\` như trên.

## Kiểm thử

Phía máy chủ, chạy tại gốc repo:

```powershell
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python.exe -m pytest -q
```

Phía giao diện, chạy trong `web\`:

```powershell
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

Trên Windows, chạy Vitest từ đường dẫn có chữ ổ đĩa viết hoa (`D:\…`). Đường dẫn chữ thường (`d:/…`) có thể làm mọi bộ test báo lỗi `failed to find the current suite`.

## Benchmark

Bộ câu hỏi Olist nằm ở `bench/retail/`, bộ `vnstore` ở `bench/vnstore/` và bộ BIRD Việt hóa ở `bench/bird/`. Nguồn, giấy phép và cách xây dựng từng bộ được ghi trong tệp `SOURCES.md` của thư mục tương ứng. Ví dụ kiểm tra truy vấn chuẩn rồi chạy 5 câu của tập phát triển:

```powershell
.\.venv\Scripts\python.exe -m viqa.bench check-gold --cases bench\retail\cases.yaml --db ..\data\olist.duckdb --manifest bench\retail\manifest.yaml
.\.venv\Scripts\python.exe -m viqa.bench run --cases bench\retail\cases.yaml --db ..\data\olist.duckdb --manifest bench\retail\manifest.yaml --split dev --limit 5
```

Kết quả được ghi vào `bench\runs\<run-id>\`. Tập kiểm tra chỉ chạy khi thêm `--allow-test`; xem [bench/retail/README.md](bench/retail/README.md).

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `Lỗi: chưa đặt VIQA_DB_PATH` | Điền `VIQA_DB_PATH` trong `.env` và chạy máy chủ từ gốc repo |
| Giao diện báo không kết nối được API | Kiểm tra máy chủ còn chạy ở cổng 8000 và `/api/health` mở được |
| Ô chọn mô hình trống hoặc thiếu mô hình | Thiếu khóa API trong `.env`; khởi động lại máy chủ sau khi sửa |
| Gemini báo `503` hoặc `429` | Gói miễn phí đang quá tải hoặc hết hạn mức; đợi rồi thử lại |

## Giấy phép và dữ liệu

- Mã nguồn phát hành theo giấy phép [MIT](LICENSE).
- Dữ liệu Olist theo giấy phép CC BY-NC-SA 4.0 và không có trong repo. Bộ câu hỏi BIRD Việt hóa theo CC BY-SA 4.0 như dữ liệu gốc của BIRD.
- Luồng làm việc của giao diện có tham khảo Data Formulator (Microsoft Research) về mặt tính năng. Repo không chứa mã của Data Formulator hay của dự án khác.

Tác giả: Phùng Văn Lương.
