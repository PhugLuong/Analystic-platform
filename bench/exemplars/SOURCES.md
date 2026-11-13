# Nguồn dữ liệu của ngân hàng ví dụ (T23b)

**Online Retail II**, UCI Machine Learning Repository.
- Trang: <https://archive.ics.uci.edu/dataset/502/online+retail+ii>
- Trích dẫn: Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C5CG6D>
- Giấy phép: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Kiểm ngày 2026-11-13.
- Nội dung: giao dịch của một nhà bán lẻ trực tuyến ở Anh, bán đồ quà tặng, từ 01/12/2009 đến 09/12/2011. File gốc có 1.067.371 dòng.

**Đã thay đổi so với bản gốc** (CC BY yêu cầu nêu rõ): `build.py` tách dữ liệu thành 3 bảng.
- Bỏ phần trùng giữa hai sheet (tuần 01–09/12/2010).
- Ngày dạng số của Excel được đổi sang TIMESTAMP.
- Mỗi hóa đơn lấy giờ sớm nhất và nước xuất hiện nhiều nhất.
- Thêm cột `invoice_type` và cột `products.is_merchandise`.

Repo không chứa dữ liệu. Câu hỏi, SQL và lời phân tích trong `src/viqa/knowledge/exemplars/online_retail.yaml` do Opus soạn. Mọi con số đã được kiểm bằng `check.py`.

Dựng lại:
```
python -I bench/exemplars/load.py online_retail_II.xlsx raw.duckdb
python -I bench/exemplars/build.py raw.duckdb online_retail.duckdb
python bench/exemplars/check.py online_retail.duckdb
```
