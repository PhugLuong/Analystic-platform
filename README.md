# ViQA — Hỏi đáp dữ liệu bán lẻ bằng tiếng Việt

Đồ án tốt nghiệp: hệ thống hỏi đáp dữ liệu bán lẻ bằng tiếng Việt sử dụng Text-to-SQL và mô hình ngôn ngữ lớn.
Người dùng đặt câu hỏi tiếng Việt; hệ thống lập kế hoạch, sinh một câu SQL chỉ đọc, kiểm an toàn, thực thi trên DuckDB,
tự sửa lỗi, tính thống kê bằng code và trả về bảng, biểu đồ Vega-Lite cùng nhận xét định lượng.

Toàn bộ mã nguồn trong repo này do đồ án tự xây dựng. Data Formulator (Microsoft Research) chỉ được tham khảo về tính năng
và dùng làm hệ thống đối chứng trong thực nghiệm; không có mã nào của Data Formulator trong repo.

- Kiến trúc: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Dữ liệu: Brazilian E-Commerce Public Dataset by Olist (CC BY-NC-SA 4.0), không đưa vào git.

## Cài đặt (Windows, PowerShell)
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy .env.example .env    # điền khóa API
```

## Kiểm tra
```powershell
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python.exe -m pytest -q --basetemp=..\scratch\pytest
```
