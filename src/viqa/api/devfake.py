from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TypeVar, cast

from pydantic import BaseModel

from viqa.contracts import PlannerOutput, SQLCandidate, Usage
from viqa.llm import LLMError, Messages

T = TypeVar("T", bound=BaseModel)


DEFAULT_SCRIPTS: dict[str, list[str]] = {
    "Tổng doanh thu theo cửa hàng": [
        """SELECT c.ten_cua_hang, SUM(b.doanh_thu) AS tong_doanh_thu
FROM ban_hang b
JOIN cua_hang c ON c.cua_hang_id = b.cua_hang_id
GROUP BY 1 ORDER BY 2 DESC"""
    ],
    "10 danh mục sản phẩm có doanh thu cao nhất năm 2017": [
        """SELECT pc.product_category_name_english AS danh_muc, SUM(oi.price) AS doanh_thu
FROM order_items oi
JOIN orders o ON o.order_id = oi.order_id
JOIN products p ON p.product_id = oi.product_id
JOIN product_categories pc ON pc.product_category_name = p.product_category_name
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= TIMESTAMP '2017-01-01'
  AND o.order_purchase_timestamp < TIMESTAMP '2018-01-01'
GROUP BY 1 ORDER BY 2 DESC LIMIT 10"""
    ],
    "Số đơn hàng theo từng tháng năm 2018": [
        """SELECT date_trunc('month', order_purchase_timestamp) AS thang, COUNT(*) AS so_don
FROM orders
WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01'
  AND order_purchase_timestamp < TIMESTAMP '2018-09-01'
GROUP BY 1 ORDER BY 1"""
    ],
    "Giá trị trung bình của một đơn hàng đã giao": [
        """SELECT SUM(oi.price) / COUNT(DISTINCT o.order_id) AS gia_tri_tb_don
FROM orders o JOIN order_items oi ON oi.order_id = o.order_id
WHERE o.order_status = 'delivered'"""
    ],
    "Số đơn theo trạng thái": [
        "SELECT order_state, COUNT(*) AS so_don FROM orders GROUP BY 1",
        "SELECT order_status AS trang_thai, COUNT(*) AS so_don FROM orders GROUP BY 1 ORDER BY 2 DESC",
    ],
    "Xóa các đơn hàng bị hủy": ["DELETE FROM orders WHERE order_status = 'canceled'"],
    "Chính sách đổi trả của Olist thế nào": [],
}


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).removesuffix("?").rstrip().casefold()


class ScriptedLLM:
    """Deterministic development LLM; it never imports a provider or performs network I/O."""

    def __init__(self, scripts: Mapping[str, Sequence[str]] | None = None):
        source = scripts or DEFAULT_SCRIPTS
        self._scripts = {_normalize(question): list(values) for question, values in source.items()}

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        content = _normalize(messages[-1].get("content", "")) if messages else ""
        matched = next((question for question in self._scripts if question in content), None)
        if schema is PlannerOutput:
            outside = matched == _normalize("Chính sách đổi trả của Olist thế nào")
            value = PlannerOutput(
                in_scope=not outside,
                scope_reason="Dữ liệu không có chính sách đổi trả" if outside else "",
                intent="" if outside else "Lập kế hoạch cho câu hỏi mẫu",
                tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other",
            )
            return cast(T, value), Usage(calls=1)
        if schema is not SQLCandidate:
            raise LLMError(f"Chế độ giả lập không hỗ trợ kiểu {schema.__name__}")
        if matched is None:
            raise LLMError("Chế độ giả lập chỉ trả lời các câu mẫu")
        script = self._scripts[matched]
        if not script:
            raise LLMError("Chế độ giả lập đã hết kịch bản cho câu hỏi này")
        return cast(T, SQLCandidate(sql=script.pop(0))), Usage(calls=1)
