"""T32: parse_hint gives the repair step an actionable reason for unparsable SQL."""
from __future__ import annotations

from pathlib import Path

import pytest

from viqa.bench.cases import load_cases
from viqa.safety import check_read_only, parse_hint

ROOT = Path(__file__).resolve().parents[1]
GOLD_FILES = [
    ROOT / "bench" / "retail" / "cases.yaml",
    ROOT / "bench" / "bird" / "superstore" / "cases.yaml",
    ROOT / "bench" / "bird" / "car_retails" / "cases.yaml",
]


@pytest.mark.parametrize(
    ("sql", "word"),
    [
        ("SELECT * FROM order_items o JOIN orders or ON o.id = or.id", "or"),
        ("SELECT * FROM orders AS do WHERE do.x = 1", "do"),
    ],
)
def test_alias_hint(sql, word):
    hint = parse_hint(sql)
    assert hint == (
        f'Bí danh "{word}" trùng từ khóa SQL; đặt bí danh khác (ví dụ "{word}_1") rồi viết lại câu lệnh.'
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM orders WHERE status = 'or'",
        "SELECT * FROM a JOIN b ON a.id = b.id",
        "SELECT * FROM a LEFT JOIN b ON a.id = b.id",
        "SELECT * FROM a ORDER BY x",
        "SELECT 'it''s'",
        "SELECT 'it''s JOIN orders or ON' FROM t",
        "",
    ],
)
def test_no_hint_for_valid_sql(sql):
    assert parse_hint(sql) is None


@pytest.mark.parametrize("sql", ["SELECT * FROM t WHERE d < DATE '2016-01-01", "SELECT count(* FROM t"])
def test_truncated_hint(sql):
    assert parse_hint(sql) == (
        "Câu lệnh SQL bị cắt ngang (thiếu dấu nháy hoặc ngoặc đóng ở cuối); viết lại đầy đủ và ngắn gọn hơn."
    )


def test_check_read_only_appends_alias_hint():
    verdict = check_read_only("SELECT * FROM order_items o JOIN orders or ON o.id = or.id", {"orders", "order_items"})
    assert not verdict.ok and verdict.repairable
    assert '"or"' in verdict.reason and "trùng từ khóa" in verdict.reason
    assert verdict.reason.startswith("Không phân tích được SQL: ")
    assert ".." not in verdict.reason


def test_check_read_only_without_hint_keeps_old_reason():
    verdict = check_read_only("SELECT FROM WHERE", {"t"})
    assert not verdict.ok and verdict.repairable
    assert parse_hint("SELECT FROM WHERE") is None
    assert verdict.reason.startswith("Không phân tích được SQL: ")
    assert ". Bí danh" not in verdict.reason and "cắt ngang" not in verdict.reason
    assert verdict.reason.endswith("Line 1, Col: 17.")


def test_gold_sql_never_flagged():
    checked = 0
    for path in GOLD_FILES:
        for case in load_cases(path):
            if case.gold_sql:
                assert parse_hint(case.gold_sql) is None, (path.name, case.id)
                checked += 1
    assert checked > 50
    print(f"gold sql checked: {checked}")
