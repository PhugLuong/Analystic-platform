"""T53h: writes bench/insight_holdout/cases.yaml and the stored query results (results/<id>.json).

A second, smaller measure set (15 cases) kept apart from bench/insight (T53d). The T53d set was used to tune the
insight prompt over four rounds, so its numbers can be over-fitted; this set is meant to be measured once, after
the tuning is done. Do not use its cases to change the prompt.

The SQL is hand-written, one query per case. The results are stored so that every insight version writes its text
on exactly the same rows. `tags` marks the hard situations the set must cover (checked by tests/test_t53h.py).

Run from the repository root (needs both databases):
    PYTHONPATH=src python bench/insight_holdout/build.py --olist <olist.duckdb> --vnstore <vnstore.duckdb>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import yaml

HERE = Path(__file__).parent

DONE = "trang_thai = 'Hoàn thành'"
# Olist: a delivered order has a customer delivery date.
DELIVERED = "o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL"

CASES: list[dict[str, object]] = [
    # ---- single_value (2)
    dict(id="h01", workspace="olist", shape="single_value", metric_vi="số ngày giao hàng trung bình",
         tags=["non_additive"],
         question="Từ lúc khách đặt đến lúc nhận được hàng, trung bình mất bao nhiêu ngày?",
         sql="SELECT ROUND(AVG(date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date))"
             "::DOUBLE, 1) AS so_ngay_giao_tb FROM orders o WHERE " + DELIVERED),
    dict(id="h02", workspace="vnstore", shape="single_value", metric_vi="số khách mới và số khách VIP trong đó",
         tags=[],
         question="Trong năm 2025 cửa hàng có thêm bao nhiêu khách hàng mới, trong đó có mấy khách VIP?",
         sql="SELECT COUNT(*) AS so_khach_moi, COUNT(*) FILTER (WHERE nhom_khach = 'VIP') AS so_khach_vip "
             "FROM khach_hang WHERE year(ngay_tao) = 2025"),
    # ---- ranking (3)
    dict(id="h03", workspace="olist", shape="ranking", metric_vi="điểm đánh giá trung bình",
         tags=["lowest", "non_additive"],
         question="Nhóm người bán theo bang, 5 bang nào có đơn bị chấm điểm trung bình thấp nhất "
                  "(chỉ xét bang từ 500 lượt chấm)?",
         sql="SELECT s.seller_state AS bang_nguoi_ban, ROUND(AVG(r.review_score)::DOUBLE, 2) AS diem_tb, "
             "COUNT(*) AS so_luot FROM (SELECT DISTINCT order_id, seller_id FROM order_items) oi "
             "JOIN sellers s ON s.seller_id = oi.seller_id JOIN order_reviews r ON r.order_id = oi.order_id "
             "GROUP BY 1 HAVING COUNT(*) >= 500 ORDER BY 2, 1 LIMIT 5"),
    dict(id="h04", workspace="vnstore", shape="ranking", metric_vi="doanh thu",
         tags=[],
         question="Doanh thu theo tỉnh thành của khách hàng, 5 nơi đứng đầu là đâu? Không tính đơn hủy.",
         sql="SELECT k.tinh_thanh, SUM(h.khach_can_tra) AS doanh_thu FROM hoa_don h "
             f"JOIN khach_hang k ON k.ma_kh = h.ma_kh WHERE h.{DONE} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5"),
    dict(id="h05", workspace="vnstore", shape="ranking", metric_vi="số lượng bán ra",
         tags=["lowest"],
         question="Năm mặt hàng nào bán được ít nhất, tính theo số lượng? Không tính đơn hủy.",
         sql="SELECT g.ten_hang, SUM(d.so_luong) AS so_luong_ban FROM chi_tiet_hoa_don d "
             "JOIN hoa_don h ON h.ma_hd = d.ma_hd JOIN hang_hoa g ON g.ma_hang = d.ma_hang "
             f"WHERE h.{DONE} GROUP BY 1 ORDER BY 2, 1 LIMIT 5"),
    # ---- list (3)
    dict(id="h06", workspace="olist", shape="list", metric_vi="số đơn và giá trị thanh toán",
         tags=["which_list"],
         question="Khách đã dùng những hình thức thanh toán nào, mỗi hình thức có bao nhiêu đơn và tổng tiền?",
         sql="SELECT payment_type AS hinh_thuc, COUNT(DISTINCT order_id) AS so_don, "
             "ROUND(SUM(payment_value)::DOUBLE, 2) AS tong_tien FROM order_payments GROUP BY 1 ORDER BY 3 DESC, 1"),
    dict(id="h07", workspace="vnstore", shape="list", metric_vi="số hóa đơn",
         tags=["which_list"],
         question="Những khách hàng nào đã mua từ 40 hóa đơn trở lên? Không tính đơn hủy.",
         sql="SELECT k.ten_khach_hang, k.nhom_khach, COUNT(*) AS so_hoa_don FROM hoa_don h "
             f"JOIN khach_hang k ON k.ma_kh = h.ma_kh WHERE h.{DONE} GROUP BY 1, 2 HAVING COUNT(*) >= 40 "
             "ORDER BY 3 DESC, 1"),
    dict(id="h08", workspace="vnstore", shape="list", metric_vi="số mặt hàng và giá bán trung bình",
         tags=["non_additive"],
         question="Mỗi nhóm hàng đang có bao nhiêu mặt hàng và giá bán trung bình của nhóm là bao nhiêu?",
         sql="SELECT nhom_hang, COUNT(*) AS so_mat_hang, ROUND(AVG(gia_ban)::DOUBLE, 0) AS gia_ban_tb "
             "FROM hang_hoa GROUP BY 1 ORDER BY 2 DESC, 1"),
    # ---- trend (3)
    dict(id="h09", workspace="olist", shape="trend", metric_vi="số đơn bị hủy",
         tags=["partial_last_period"],
         question="Số đơn bị hủy mỗi tháng trong năm 2018 biến đổi ra sao?",
         sql="SELECT strftime(order_purchase_timestamp, '%Y-%m') AS thang, COUNT(*) AS so_don_huy FROM orders "
             "WHERE order_status = 'canceled' AND order_purchase_timestamp >= TIMESTAMP '2018-01-01' "
             "GROUP BY 1 ORDER BY 1"),
    dict(id="h10", workspace="vnstore", shape="trend", metric_vi="tỷ lệ hóa đơn qua sàn thương mại điện tử",
         tags=["percent_over_time", "non_additive"],
         question="Hóa đơn bán qua sàn TMĐT chiếm bao nhiêu phần trăm tổng số hóa đơn ở mỗi tháng của năm 2025? "
                  "Không tính đơn hủy.",
         sql="SELECT strftime(thoi_gian, '%Y-%m') AS thang, "
             "ROUND(100.0 * COUNT(*) FILTER (WHERE kenh_ban = 'Sàn TMĐT') / COUNT(*), 2) AS ty_le_san_tmdt "
             f"FROM hoa_don WHERE {DONE} AND year(thoi_gian) = 2025 GROUP BY 1 ORDER BY 1"),
    dict(id="h11", workspace="olist", shape="trend", metric_vi="điểm đánh giá trung bình",
         tags=["non_additive"],
         question="Điểm khách chấm trung bình mỗi tháng trong năm 2017 lên xuống thế nào?",
         sql="SELECT strftime(o.order_purchase_timestamp, '%Y-%m') AS thang, "
             "ROUND(AVG(r.review_score)::DOUBLE, 2) AS diem_tb FROM order_reviews r "
             "JOIN orders o ON o.order_id = r.order_id "
             "WHERE o.order_purchase_timestamp >= TIMESTAMP '2017-01-01' "
             "AND o.order_purchase_timestamp < TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 1"),
    # ---- comparison (2)
    dict(id="h12", workspace="vnstore", shape="comparison", metric_vi="số hóa đơn",
         tags=["two_period"],
         question="Sáu tháng đầu năm 2025 cửa hàng xuất được nhiều hay ít hóa đơn hơn cùng kỳ năm 2024, "
                  "lệch bao nhiêu? Không tính đơn hủy.",
         sql="SELECT CAST(year(thoi_gian) AS VARCHAR) || '-H1' AS ky, COUNT(*) AS so_hoa_don FROM hoa_don "
             f"WHERE {DONE} AND month(thoi_gian) <= 6 GROUP BY 1 ORDER BY 1"),
    dict(id="h13", workspace="olist", shape="comparison", metric_vi="điểm đánh giá trung bình",
         tags=["non_additive"],
         question="Đơn giao đúng hạn và đơn giao trễ được khách chấm điểm trung bình chênh nhau thế nào?",
         sql="SELECT CASE WHEN o.order_delivered_customer_date <= o.order_estimated_delivery_date "
             "THEN 'Đúng hạn' ELSE 'Trễ hạn' END AS nhom_giao, ROUND(AVG(r.review_score)::DOUBLE, 2) AS diem_tb, "
             "COUNT(*) AS so_luot FROM orders o JOIN order_reviews r ON r.order_id = o.order_id "
             "WHERE " + DELIVERED + " GROUP BY 1 ORDER BY 1"),
    # ---- other (2)
    dict(id="h14", workspace="olist", shape="other", metric_vi="số đơn",
         tags=[],
         question="Khách thường chia thanh toán thành bao nhiêu kỳ trả góp, các mức đó phân bố ra sao?",
         sql="SELECT CASE WHEN n = 1 THEN '1. Trả một lần' WHEN n <= 3 THEN '2. Từ 2 đến 3 kỳ' "
             "WHEN n <= 6 THEN '3. Từ 4 đến 6 kỳ' WHEN n <= 10 THEN '4. Từ 7 đến 10 kỳ' ELSE '5. Trên 10 kỳ' END "
             "AS nhom_ky, COUNT(*) AS so_don FROM (SELECT order_id, MAX(payment_installments) AS n "
             "FROM order_payments GROUP BY 1) GROUP BY 1 ORDER BY 1"),
    dict(id="h15", workspace="vnstore", shape="other", metric_vi="số hóa đơn",
         tags=[],
         question="Trong tuần, hóa đơn dồn vào những ngày nào nhiều nhất? Không tính đơn hủy.",
         sql="SELECT CASE isodow(thoi_gian) WHEN 1 THEN 'Thứ hai' WHEN 2 THEN 'Thứ ba' WHEN 3 THEN 'Thứ tư' "
             "WHEN 4 THEN 'Thứ năm' WHEN 5 THEN 'Thứ sáu' WHEN 6 THEN 'Thứ bảy' ELSE 'Chủ nhật' END AS thu, "
             f"COUNT(*) AS so_hoa_don FROM hoa_don WHERE {DONE} GROUP BY isodow(thoi_gian), 1 "
             "ORDER BY 2 DESC, isodow(thoi_gian)"),
]

HEADER = (
    "# T53h: 15 kết quả truy vấn để đo nhận xét một lần sau khi sửa xong (bộ kiểm chưa dùng để sửa). "
    "SQL viết tay, kết quả lưu ở results/.\n"
    "# Sinh bởi build.py. Không dùng câu trong bộ này để sửa đề bài; không trùng ý với các bộ khác.\n"
)


def _json_value(value: object) -> object:
    if hasattr(value, "isoformat"):
        return value.isoformat(sep=" ") if hasattr(value, "hour") else value.isoformat()
    if hasattr(value, "as_tuple"):  # Decimal
        return float(value)
    return value


def run_case(case: dict[str, object], olist: str, vnstore: str) -> dict[str, object]:
    """Run one SQL on its database (read-only) and return the stored result."""
    import duckdb

    path = olist if case["workspace"] == "olist" else vnstore
    con = duckdb.connect(path, read_only=True)
    try:
        cursor = con.execute(str(case["sql"]))
        columns = [item[0] for item in cursor.description]
        types = [str(item[1]) for item in cursor.description]
        rows = [[_json_value(value) for value in row] for row in cursor.fetchall()]
    finally:
        con.close()
    return {"columns": columns, "column_types": types, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--olist", default=os.environ.get("VIQA_OLIST_DB", ""))
    parser.add_argument("--vnstore", default=os.environ.get("VIQA_VNSTORE_DB", ""))
    args = parser.parse_args()
    if not args.olist or not args.vnstore:
        raise SystemExit("Cần --olist và --vnstore (hoặc VIQA_OLIST_DB, VIQA_VNSTORE_DB)")
    (HERE / "results").mkdir(exist_ok=True)
    text = yaml.safe_dump({"version": 1, "cases": CASES}, allow_unicode=True, sort_keys=False, width=120)
    (HERE / "cases.yaml").write_text(HEADER + text, encoding="utf-8", newline="\r\n")
    for case in CASES:
        stored = run_case(case, args.olist, args.vnstore)
        (HERE / "results" / f"{case['id']}.json").write_text(
            json.dumps(stored, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(case["id"], case["workspace"], case["shape"], len(stored["rows"]), "dòng")


if __name__ == "__main__":
    main()
