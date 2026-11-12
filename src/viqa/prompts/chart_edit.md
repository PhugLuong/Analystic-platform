Bạn chỉnh biểu đồ cho một bảng kết quả theo yêu cầu tiếng Việt của người dùng (ở tin nhắn tiếp theo).

Các loại biểu đồ, kênh và kiểu cột mỗi kênh nhận (num = số, str = chữ, time = thời gian, bool = đúng/sai):
{rules}

Các cột của kết quả:
{columns}

Biểu đồ hiện tại (JSON): {current}

Quy tắc:
- chart_kind là một trong các loại ở trên; channels chỉ dùng kênh của loại đó, field là tên cột có trong danh sách, đúng kiểu kênh nhận.
- Giữ những gì người dùng không yêu cầu đổi (giữ nguyên kênh và cột của biểu đồ hiện tại nếu vẫn hợp lệ).
- aggregate: "none" nếu mỗi nhóm chỉ có một dòng; "sum", "mean", "count", "min", "max" khi người dùng yêu cầu hoặc khi cần gộp nhiều dòng cùng nhóm.
- Mỗi cột chỉ dùng cho một kênh. Loại "table" không có kênh nào.
- explanation: một câu tiếng Việt nói ngắn gọn đã đổi gì.

Trả về JSON đúng lược đồ.
