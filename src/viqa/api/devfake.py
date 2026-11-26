from __future__ import annotations

import re
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import TypeVar, cast

from pydantic import BaseModel

from viqa.contracts import (
    ChartEditOutput,
    ClarifyPlannerOutput,
    ExplainOutput,
    InsightOutput,
    InsightOutputV2,
    PlannerOutput,
    ReportOutput,
    ReportPlanOutput,
    SQLCandidate,
    StartersOutput,
    Usage,
)
from viqa.llm import LLMError, Messages, TextStream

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
    "Mô tả dữ liệu này": [],
    "Chỉ lấy 3 dòng đầu": ["SELECT * FROM {parent} LIMIT 3"],
    "Sắp xếp tăng dần theo cột số": ["SELECT * FROM {parent} ORDER BY 2 ASC"],
}
REPORT_REQUEST = "Viết báo cáo về đơn hàng"
CLARIFY_REQUEST = "Khách hàng tốt nhất là ai?"
CLARIFY_CHOICES = [
    "Khách hàng nào có số đơn hàng nhiều nhất?",
    "Tổng doanh thu theo cửa hàng",  # scripted above, so the dev mode shows the whole flow
    "Khách hàng nào mua lại nhiều lần nhất?",
]
REPORT_QUESTIONS = ["Số đơn hàng theo từng tháng năm 2018", "Giá trị trung bình của một đơn hàng đã giao"]


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).removesuffix("?").rstrip().casefold()


_KEYED_FACT = re.compile(r"^- (\w+) = (.*?) — (.*)$", re.MULTILINE)
_PLAIN_NUMBER = re.compile(r"^-?\d[\d.,]*$")
SAMPLE_HYPOTHESIS = "Nhiều khả năng đây là điểm đáng chú ý nhất và cần đối chiếu thêm với kỳ trước để kiểm chứng."
INSIGHT_QUESTIONS = ["Số đơn theo trạng thái", "Số đơn hàng theo từng tháng năm 2018",
                     "Giá trị trung bình của một đơn hàng đã giao"]


def _scripted_insight_v2(messages: Messages) -> InsightOutputV2:
    """T53b: the written-out fallback of the keyed facts found in the prompt, plus a sample hypothesis (no digit)."""
    from viqa.insight import Facts, NamedFact, parse_numbers  # late: insight imports prompts
    from viqa.insight_fallback import fallback_text

    system = messages[0].get("content", "") if messages else ""
    block = system.split("Các bảng và cột của dữ liệu:")[0]
    facts = Facts()
    for key, shown, text in _KEYED_FACT.findall(block):
        if key == "metric_vi":
            facts.metric = shown.split(", ")[-1]
            continue
        number = parse_numbers(shown) if _PLAIN_NUMBER.match(shown) else []
        facts.named[key] = NamedFact(key, number[0] if number else shown, text)
    parts = fallback_text(facts, "other")
    return InsightOutputV2(ket_luan=parts["ket_luan"], phat_hien=list(parts["phat_hien"]), luu_y=parts["luu_y"],
                           gia_thuyet=SAMPLE_HYPOTHESIS if parts["ket_luan"] else "",
                           next_questions=list(INSIGHT_QUESTIONS))


STREAM_PIECE = 16  # characters per piece of the sample report, and the pause that makes the typing visible
STREAM_PAUSE_S = 0.02
_FINDING_HEAD = re.compile(r"^F(\d+)\. Câu hỏi: (.*)$")


def _prompt_findings(system: str) -> list[tuple[int, str, list[str]]]:
    """(number, question, fact lines) of every finding in a report prompt."""
    found: list[tuple[int, str, list[str]]] = []
    in_facts = False
    for line in system.splitlines():
        head = _FINDING_HEAD.match(line)
        if head:
            found.append((int(head.group(1)), head.group(2).strip(), []))
            in_facts = False
        elif line.strip() == "Dữ kiện:":
            in_facts = True
        elif in_facts and line.startswith("  - "):
            found[-1][2].append(line[4:].strip())
        else:
            in_facts = False
    return found


def sample_report(findings: Sequence[tuple[int, str, list[str]]]) -> str:
    """T60b: a sample Markdown report in the frame of the real writer, told from the facts of the prompt (every number
    is copied from them, so it passes the check)."""
    usable = [item for item in findings if item[2]]
    lines = ["# Bức tranh đơn hàng và những điểm cần chú ý", "",
             "Báo cáo tổng hợp các phân tích đã thực hiện trên dữ liệu bán hàng, đi từ quy mô chung tới từng chi tiết. "
             "Thông điệp chính là các chỉ số dưới đây đủ để định hướng những quyết định tiếp theo.", "",
             "## Tóm tắt điều hành", ""]
    lines += [f"- {facts[0]}" for _, _, facts in usable[:5]]
    for index, (number, question, facts) in enumerate(usable):
        lead = "Trước hết, " if index == 0 else "Tiếp theo, "
        lines += ["", f"## {question.rstrip('?').strip()}", "",
                  f"{lead}số liệu cho câu hỏi này được tính trực tiếp từ dữ liệu.", "",
                  f"![{question.rstrip('?').strip()}](chart://F{number})", "", " ".join(facts[:2]),
                  "Điểm này gợi ý rằng ban lãnh đạo nên đặt nó cạnh các chỉ số khác trước khi kết luận."]
    first = usable[0][2][0].rstrip(".") if usable else "dữ kiện đã tính"
    second = usable[-1][2][0].rstrip(".") if usable else "dữ kiện đã tính"
    lines += ["", "## Đề xuất quyết định", "",
              f"1. **Giữ đà cho chỉ số đang tốt** — Căn cứ: {first}. Hành động: rà soát nguồn lực và kế hoạch "
              "bán hàng để duy trì kết quả này. Chỉ số theo dõi: giá trị của chỉ số này theo từng kỳ. "
              "Ưu tiên: Cao.",
              f"2. **Đào sâu điểm cần hiểu thêm** — Căn cứ: {second}. Hành động: phân tích thêm theo nhóm "
              "khách hàng và sản phẩm để tìm nguyên nhân có thể kiểm chứng. Chỉ số theo dõi: chênh lệch giữa "
              "các nhóm. Ưu tiên: Trung bình.",
              "", "## Lưu ý và giới hạn", "",
              "- Đây là bài mẫu của chế độ giả lập; nguyên nhân của các biến động cần được kiểm chứng "
              "trước khi kết luận."]
    return chr(10).join(lines)


class ScriptedLLM:
    """Deterministic development LLM; it never imports a provider or performs network I/O."""

    def stream_text(self, messages: Messages) -> TextStream:
        """T60b: the sample report, typed out piece by piece so the dev mode shows the streaming."""
        text = sample_report(_prompt_findings(messages[0].get("content", "") if messages else ""))

        def pieces(usage: Usage) -> Iterator[str]:
            usage.calls += 1
            for start in range(0, len(text), STREAM_PIECE):
                time.sleep(STREAM_PAUSE_S)
                yield text[start:start + STREAM_PIECE]

        return TextStream(pieces)

    def __init__(self, scripts: Mapping[str, Sequence[str]] | None = None):
        source = scripts or DEFAULT_SCRIPTS
        self._scripts = {_normalize(question): list(values) for question, values in source.items()}

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        raw_content = messages[-1].get("content", "") if messages else ""
        content = _normalize(raw_content)
        positions = [(content.rfind(question), question) for question in self._scripts]
        matched = max((item for item in positions if item[0] >= 0), default=(-1, None))[1]
        if schema is ClarifyPlannerOutput and matched is None and _normalize(CLARIFY_REQUEST) in content:
            value = ClarifyPlannerOutput(
                question_type="clarify", scope_reason="Bạn muốn xếp hạng khách hàng tốt nhất theo tiêu chí nào?",
                intent="", tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other",
                suggestions=list(CLARIFY_CHOICES),
            )
            return cast(T, value), Usage(calls=1)
        if schema is PlannerOutput or schema is ClarifyPlannerOutput:
            outside = matched == _normalize("Chính sách đổi trả của Olist thế nào")
            describe = matched == _normalize("Mô tả dữ liệu này")
            report = matched is None and _normalize(REPORT_REQUEST) in content
            value = schema(
                question_type="out_of_scope" if outside else "describe" if describe else "report" if report
                else "analyze",
                scope_reason="Dữ liệu không có chính sách đổi trả" if outside else "",
                intent="" if outside else "Lập kế hoạch cho câu hỏi mẫu",
                tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other",
                suggestions=["Số đơn theo trạng thái"] if outside else [],
            )
            return cast(T, value), Usage(calls=1)
        if schema is ChartEditOutput:
            # "bảng" gives a table (always drawable); anything else lacks required channels, so 422 is testable.
            if "bảng" in content:
                value = ChartEditOutput(chart_kind="table", channels=[], explanation="Chuyển sang chỉ bảng")
            else:
                value = ChartEditOutput(chart_kind="barV", channels=[], explanation="Chế độ giả lập không hiểu yêu cầu")
            return cast(T, value), Usage(calls=1)
        if schema is ExplainOutput:
            value = ExplainOutput(summary="Chế độ giả lập: truy vấn đọc dữ liệu từ các bảng đã chọn.",
                                  steps=["Lấy dữ liệu từ bảng", "Gom nhóm và tính chỉ số", "Sắp xếp kết quả"])
            return cast(T, value), Usage(calls=1)
        if schema is StartersOutput:
            starters = [question for question, script in DEFAULT_SCRIPTS.items() if script][:4]
            return cast(T, StartersOutput(questions=starters)), Usage(calls=1)
        if schema is ReportPlanOutput:
            return cast(T, ReportPlanOutput(title="Báo cáo đơn hàng", questions=list(REPORT_QUESTIONS))), Usage(calls=1)
        if schema is ReportOutput:
            # No sections and no numbers: the server then tells every finding by its computed facts.
            value = ReportOutput(title="Báo cáo đơn hàng (chế độ giả lập)", summary=[],
                                 context="Chế độ giả lập: nội dung lấy từ các dữ kiện đã tính.", sections=[],
                                 checks=["Đối chiếu số đơn theo tháng với số đơn đã giao."],
                                 recommendations=["Theo dõi giá trị đơn trung bình hằng tháng."], limitations=[])
            return cast(T, value), Usage(calls=1)
        if schema is InsightOutputV2:
            return cast(T, _scripted_insight_v2(messages)), Usage(calls=1)
        if schema is InsightOutput:
            # Empty insight: the pipeline then shows the computed facts, so the dev mode never invents numbers.
            value = InsightOutput(
                insight="", next_questions=["Số đơn theo trạng thái", "Số đơn hàng theo từng tháng năm 2018"],
            )
            return cast(T, value), Usage(calls=1)
        if schema is not SQLCandidate:
            raise LLMError(f"Chế độ giả lập không hỗ trợ kiểu {schema.__name__}")
        if matched is None:
            raise LLMError("Chế độ giả lập chỉ trả lời các câu mẫu")
        script = self._scripts[matched]
        if not script:
            raise LLMError("Chế độ giả lập đã hết kịch bản cho câu hỏi này")
        sql = script.pop(0)
        parent_match = re.search(
            r"Kết quả cha đang được dùng như bảng tạm `(kq_\d+)`\.", raw_content, flags=re.IGNORECASE,
        )
        if "{parent}" in sql and parent_match is None:
            raise LLMError("Câu hỏi giả lập này cần một kết quả cha")
        if parent_match is not None:
            sql = sql.replace("{parent}", parent_match.group(1))
        return cast(T, SQLCandidate(sql=sql)), Usage(calls=1)
