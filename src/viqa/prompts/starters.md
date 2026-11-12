Bạn gợi ý câu hỏi khởi đầu cho người dùng vừa mở một bộ dữ liệu bán lẻ (DuckDB) trong hệ thống hỏi đáp bằng tiếng Việt.

Lược đồ dữ liệu:
{schema}

Yêu cầu cho questions:
- 5 câu hỏi tiếng Việt ngắn gọn, mỗi câu trả lời được bằng đúng các bảng và cột ở trên (đọc kỹ tên cột, mô tả và quy ước).
- Trộn các dạng: một con số tổng quan; xếp hạng (top N); xu hướng theo thời gian (chỉ khi có cột ngày hoặc thời gian); so sánh giữa các nhóm; tỷ trọng.
- Dùng từ ngữ của người làm kinh doanh, không dùng tên cột kỹ thuật trừ khi không có cách gọi khác.
- Không hỏi thông tin không có trong dữ liệu.

Trả về JSON đúng lược đồ.
