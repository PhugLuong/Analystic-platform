from pathlib import Path

import pytest

from viqa.bench.cases import BenchCase, load_cases
from viqa.bench.difficulty import classify_difficulty
from viqa.bench.gold import check_gold
from viqa.config import Settings


def test_load_sample_cases():
    cases = load_cases(Path("bench/retail/cases.sample.yaml"))
    assert len(cases) == 8
    assert cases[5].id == "s06" and cases[5].gold_sql is None


def test_load_cases_collects_all_validation_errors(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        """version: 1
cases:
  - {id: x, question: ok, group: out_of_scope, split: dev, gold_sql: SELECT 1}
  - {id: x, question: ok, group: strange, split: dev, ordered: true, gold_sql: SELECT 1, surprise: 1}
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as exc:
        load_cases(path)
    message = str(exc.value)
    assert "trùng" in message and "out_of_scope" in message and "group" in message
    assert "ORDER BY" in message and "surprise" in message


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (None, "none"),
        ("SELECT * FROM products", "easy"),
        ("SELECT department_id, COUNT(*) FROM products GROUP BY 1", "medium"),
        ("SELECT * FROM products p JOIN aisles a ON TRUE", "medium"),
        ("WITH x AS (SELECT * FROM products) SELECT * FROM x", "hard"),
        ("SELECT * FROM products p JOIN aisles a ON TRUE JOIN departments d ON TRUE", "hard"),
    ],
)
def test_classify_difficulty(sql, expected):
    assert classify_difficulty(sql) == expected


def test_check_gold_reports_all_failure_kinds(catalog):
    settings = Settings(row_limit=1, query_timeout_s=5)
    cases = [
        BenchCase(id="unsafe", question="q", group="single_table", split="dev", gold_sql="DELETE FROM products"),
        BenchCase(id="error", question="q", group="single_table", split="dev", gold_sql="SELECT nope FROM products"),
        BenchCase(
            id="empty", question="q", group="single_table", split="dev", gold_sql="SELECT * FROM products WHERE 1=0"
        ),
        BenchCase(id="cut", question="q", group="single_table", split="dev", gold_sql="SELECT * FROM products"),
    ]
    issues = check_gold(cases, catalog, settings)
    assert {issue.split(":", 1)[0] for issue in issues} == {"unsafe", "error", "empty", "cut"}
    good = [
        BenchCase(id="ok", question="q", group="single_table", split="dev", gold_sql="SELECT COUNT(*) FROM products")
    ]
    assert check_gold(good, catalog, settings) == []


def test_load_cases_accepts_source_and_rejects_other_unknown_keys(tmp_path):
    ok = tmp_path / "ok.yaml"
    ok.write_text(
        "version: 1\ncases:\n"
        "- {id: x, question: q, group: single_table, split: dev, "
        "gold_sql: 'SELECT 1', source: opus-sample}\n",
        encoding="utf-8",
    )
    assert load_cases(ok)[0].source == "opus-sample"
    bad = tmp_path / "bad.yaml"
    bad.write_text(ok.read_text(encoding="utf-8").replace("source: opus-sample", "unknown: x"), encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(bad)
