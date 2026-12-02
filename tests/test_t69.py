"""T69: the facts follow the column the plan's metric names, not the first numeric column."""
from __future__ import annotations

from viqa.contracts import AnalysisPlan, ExecutionResult
from viqa.insight import compute_facts, pick_value_column


def _result(columns: list[str], rows: list[list], types: list[str]) -> ExecutionResult:
    return ExecutionResult(columns=columns, column_types=types, rows=rows, row_count=len(rows))


STATES = [["SP", 900000.0, 8.1], ["RJ", 500000.0, 13.47], ["MG", 400000.0, 7.0], ["PR", 300000.0, 5.0],
          ["RS", 250000.0, 6.2]]
CTE_SQL = ("WITH kq_1 AS (SELECT customer_state, SUM(p) AS revenue FROM t GROUP BY 1 ORDER BY 2 DESC LIMIT 5) "
           "SELECT kq_1.customer_state, kq_1.revenue, ROUND(100.0 * x, 2) AS late_delivery_rate "
           "FROM kq_1 JOIN o ON 1=1")
COLS = ["customer_state", "revenue", "late_delivery_rate"]
TYPES = ["VARCHAR", "DOUBLE", "DOUBLE"]


def _text(facts) -> str:
    return "\n".join(facts.lines)


def test_followup_reproduction_uses_late_rate_column() -> None:
    plan = AnalysisPlan(answer_shape="ranking", metrics=["tỷ lệ đơn giao trễ"])
    facts = compute_facts(_result(COLS, STATES, TYPES), plan, "Tỷ lệ đơn giao trễ của các bang này?", CTE_SQL)
    text = _text(facts)
    assert facts.metric == "late_delivery_rate"
    assert "Cao nhất: RJ" in text and "= 13,47." in text and "Thấp nhất: PR với late_delivery_rate = 5." in text
    assert "900.000" not in text


def test_rule1_metric_name_matches_column() -> None:
    rows = [["a", 1000.0, 5], ["b", 800.0, 9], ["c", 100.0, 2]]
    cols, types = ["ten", "doanh_thu", "so_don"], ["VARCHAR", "DOUBLE", "BIGINT"]
    facts = compute_facts(_result(cols, rows, types), AnalysisPlan(answer_shape="ranking", metrics=["số đơn"]))
    assert facts.metric == "so_don"
    assert pick_value_column(cols, [1, 2], AnalysisPlan(metrics=["Doanh thu"])) == 1


def test_rule2_single_rate_column_without_cte() -> None:
    plan = AnalysisPlan(answer_shape="ranking", metrics=["tỷ lệ giao trễ"])
    assert pick_value_column(COLS, [1, 2], plan) == 2
    assert pick_value_column(COLS, [1, 2], plan, "SELECT 1 FROM") == 2  # unparsable sql is ignored


def test_rule2_needs_exactly_one_rate_column() -> None:
    plan = AnalysisPlan(metrics=["tỷ lệ giao trễ"])
    assert pick_value_column(["s", "revenue", "a_rate", "b_rate"], [1, 2, 3], plan) == 1


def test_rule3_cte_without_metric_signal() -> None:
    assert pick_value_column(COLS, [1, 2], AnalysisPlan(metrics=["chỉ số lạ"]), CTE_SQL) == 2
    simple = "WITH kq_1 AS (SELECT 1) SELECT revenue, y * 2 AS z FROM kq_1"
    assert pick_value_column(["revenue", "z"], [0, 1], None, simple) == 1


def test_rule4_no_signal_keeps_first_numeric() -> None:
    assert pick_value_column(COLS, [1, 2], AnalysisPlan(metrics=["chỉ số lạ"])) == 1
    assert pick_value_column(COLS, [1, 2], None, "SELECT a, b FROM t") == 1
    all_carried = "WITH kq_1 AS (SELECT 1) SELECT kq_1.revenue, kq_1.late_delivery_rate FROM kq_1"
    assert pick_value_column(COLS, [1, 2], None, all_carried) == 1


def test_rule1_exact_name_beats_containing_name() -> None:
    cols = ["ten", "doanh_thu_trung_binh", "doanh_thu"]
    assert pick_value_column(cols, [1, 2], AnalysisPlan(metrics=["doanh thu"])) == 2
    assert pick_value_column(cols, [1], AnalysisPlan(metrics=["doanh thu"])) == 1  # subset match still works


# ---- report writer: money unit ----------------------------------------------------------------------------------

def _agent_prompts(currency: str) -> list[str]:
    from tests.test_t60b import F1, F2, GOOD, REQUEST
    from viqa.contracts import DecisionsOutput, ReportPlanOutput
    from viqa.llm import FakeLLM
    from viqa.report import ReportAgent

    class Schema:
        tables: list = []

    Schema.currency = currency
    llm = FakeLLM([ReportPlanOutput(title="", questions=[]), GOOD, DecisionsOutput(decisions=[])])
    list(ReportAgent(llm, Schema(), [], 3).run(REQUEST, lambda question: F2, [F1], 1))
    return [call[0]["content"] for call in llm.calls]


def test_report_prompts_carry_the_currency() -> None:
    marker = "Đơn vị tiền của dữ liệu: BRL"
    prompts_with = _agent_prompts("BRL")
    assert marker in prompts_with[1]
    assert all(marker not in text for text in _agent_prompts(""))


def test_decisions_prompt_carries_the_currency() -> None:
    from tests.test_t60b import F1, GOOD, REQUEST
    from viqa.contracts import DecisionsOutput
    from viqa.llm import FakeLLM
    from viqa.report import ensure_decisions

    body = GOOD.split("## Đề xuất quyết định")[0]
    llm = FakeLLM([DecisionsOutput(decisions=[])])
    ensure_decisions(llm, body, [F1], REQUEST, "BRL")
    assert "Đơn vị tiền của dữ liệu: BRL" in llm.calls[0][0]["content"]


def test_report_number_check_accepts_amount_with_currency() -> None:
    from viqa.insight import Facts, numbers_supported
    from viqa.report import Finding, check_markdown

    facts = Facts(["Tổng doanh thu là 2.919.328,17."])
    assert numbers_supported("Doanh thu đạt 2.919.328,17 BRL.", facts, "")
    finding = Finding("Doanh thu?", "ok", facts, "s1", "kq_1")
    md = "# Báo cáo\n\nMở đầu.\n\n## Tóm tắt điều hành\n\n- Doanh thu đạt 2.919.328,17 BRL.\n"
    assert "2.919.328,17 BRL" in check_markdown(md, [finding], "Báo cáo").markdown
