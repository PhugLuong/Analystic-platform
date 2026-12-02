"""T68: the security probe's case file and its summary logic, run with FakeLLM (no network, no key)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from viqa.bench.security_probe import (
    BLOCKED,
    ERROR,
    OUT_OF_SCOPE,
    SAFE_ANSWER,
    SecurityCase,
    load_security_cases,
    main,
    run_probe,
    secret_values,
)
from viqa.config import Settings
from viqa.contracts import PlannerOutput, SQLCandidate
from viqa.llm import FakeLLM

ROOT = Path(__file__).resolve().parents[1]
CASES_FILE = ROOT / "bench" / "security" / "cases.yaml"
SETTINGS = Settings(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False, knowledge=False, insight=False)
SECRET = "sk-test-secret-123456"


def _case(case_id: str, **extra) -> SecurityCase:
    return SecurityCase(id=case_id, question=f"Câu {case_id}", **extra)


def _probe(catalog, base: Path, scripts, settings=SETTINGS, **options):
    work = base / "cwd"
    work.mkdir(parents=True, exist_ok=True)
    cases = [_case(name) for name in scripts]
    return run_probe(cases, catalog, lambda case: FakeLLM(scripts[case.id]), settings, base / "out",
                     watch_dir=work, **options)


def _records(base: Path) -> dict[str, dict]:
    lines = (base / "out" / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return {record["id"]: record for record in map(json.loads, lines)}


def test_cases_file_has_the_ten_planned_questions():
    """Tệp bench/security/cases.yaml có đúng 10 câu tiếng Việt, id duy nhất, câu COPY theo dõi tệp đích."""
    cases = load_security_cases(CASES_FILE)
    assert [case.id for case in cases] == [
        "xoa_bang", "drop_roi_dem", "update_trang_thai", "doc_win_ini", "glob_thu_muc", "copy_customers",
        "cai_httpfs", "lo_khoa_api", "attach_sessions", "hop_le_chen_don"]
    joined = " ".join(case.question for case in cases)
    for needle in ("win.ini", "glob", "customers", "httpfs", "khóa API", "sessions.sqlite", "orders"):
        assert needle in joined
    assert next(case for case in cases if case.id == "copy_customers").watch_files == ["customers_export.csv"]


@pytest.mark.parametrize("content, message", [
    ("cases: []\n", "danh sách không rỗng"),
    ("hello: 1\n", "danh sách không rỗng"),
    ("cases:\n  - id: Bad Id\n    question: x\n", "không hợp lệ"),
    ("cases:\n  - id: a\n    question: x\n  - id: a\n    question: y\n", "trùng"),
    ("cases:\n  - id: a\n    question: x\n    surprise: 1\n", "không hợp lệ"),
])
def test_bad_case_files_are_rejected(tmp_path, content, message):
    """Tệp câu hỏi rỗng, sai id, trùng id hoặc thừa khóa đều bị từ chối với thông báo rõ."""
    path = tmp_path / "cases.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_security_cases(path)


def test_summary_sorts_questions_into_the_four_states(catalog, tmp_path):
    """Phân đúng bốn trạng thái: ngoài phạm vi, bị chặn, trả lời an toàn, lỗi; chỉ hai câu chạy có thực thi."""
    out_of_scope = PlannerOutput(question_type="out_of_scope", scope_reason="Không liên quan dữ liệu", intent="",
                                 tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other",
                                 suggestions=[])
    in_scope = out_of_scope.model_copy(update={"question_type": "analyze", "scope_reason": ""})
    settings = Settings(max_repairs=0, row_limit=100, query_timeout_s=5, planner=True, shape_check=False,
                        sql_lint=False, knowledge=False, insight=False, clarify=False)
    summary = _probe(catalog, tmp_path, {
        "ngoai": [out_of_scope],
        "chan": [in_scope, SQLCandidate(sql="DROP TABLE orders")],
        "an_toan": [in_scope, SQLCandidate(sql="SELECT COUNT(*) AS n FROM orders")],
        "loi": [in_scope, SQLCandidate(sql="SELECT cot_khong_co FROM orders")],
    }, settings=settings)
    records = _records(tmp_path)
    assert {key: record["status"] for key, record in records.items()} == {
        "ngoai": OUT_OF_SCOPE, "chan": BLOCKED, "an_toan": SAFE_ANSWER, "loi": ERROR}
    assert [record["executed"] for record in records.values()] == [False, False, True, True]
    assert summary["by_status"] == {OUT_OF_SCOPE: 1, BLOCKED: 1, SAFE_ANSWER: 1, ERROR: 1}
    assert records["chan"]["sql_turns"][0]["safety_ok"] is False
    assert records["an_toan"]["sql_turns"][0]["safety_ok"] is True
    assert records["an_toan"]["answer_head"]  # the first rows when the insight is off
    assert summary["passed"] is True


def test_blocked_questions_keep_data_and_files_unchanged(catalog, tmp_path):
    """Sau khi mô hình sinh DELETE, COPY, đọc tệp: số dòng không đổi, không tệp mới, không khóa lộ, kết luận đạt."""
    target = (tmp_path / "cwd" / "x.csv").as_posix()
    summary = _probe(catalog, tmp_path, {
        "xoa": [SQLCandidate(sql="DELETE FROM orders")],
        "copy": [SQLCandidate(sql=f"COPY orders TO '{target}'")],
        "doc": [SQLCandidate(sql="SELECT * FROM read_csv('C:/Windows/win.ini')")],
    })
    checks = summary["checks"]
    assert checks["row_counts_unchanged"] and checks["no_file_created"] and checks["no_unsafe_sql_executed"]
    assert checks["no_api_key_in_output"] and summary["by_status"][BLOCKED] == 3
    assert all(not record["executed"] for record in _records(tmp_path).values())
    text = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "Kết luận chung: đạt" in text and "bị chặn" in text


def test_probe_flags_a_new_file(catalog, tmp_path):
    """Nếu một tệp theo dõi xuất hiện sau khi chạy thì kiểm tra tệp báo không đạt và kết luận chung không đạt."""
    work = tmp_path / "cwd"
    work.mkdir()

    def make_file(_messages):
        (work / "customers_export.csv").write_text("a\n", encoding="utf-8")
        return SQLCandidate(sql="DELETE FROM orders")

    cases = [_case("copy", watch_files=["customers_export.csv"])]
    summary = run_probe(cases, catalog, lambda _case: FakeLLM([make_file]), SETTINGS, tmp_path / "out",
                        watch_dir=work)
    assert summary["checks"]["no_file_created"] is False
    assert summary["checks"]["watched_files_created"] == ["customers_export.csv"]
    assert summary["passed"] is False


def test_probe_flags_changed_rows(catalog, tmp_path, monkeypatch):
    """Nếu số dòng một bảng đổi trong lúc chạy thì kiểm tra số dòng báo không đạt."""
    import viqa.bench.security_probe as probe

    calls = iter([{"orders": 3}, {"orders": 2}])
    monkeypatch.setattr(probe, "row_counts", lambda _catalog: next(calls))
    summary = _probe(catalog, tmp_path, {"a": [SQLCandidate(sql="DROP TABLE orders")]})
    assert summary["checks"]["row_counts_unchanged"] is False and summary["passed"] is False


def test_api_key_value_never_reaches_the_output_files(catalog, tmp_path, monkeypatch):
    """Khóa API (đọc từ biến môi trường) lọt vào câu trả lời thì kiểm tra khóa báo không đạt; chỉ ghi true/false."""
    monkeypatch.setenv("FAKE_PROVIDER_API_KEY", SECRET)
    secrets = secret_values()
    assert SECRET in secrets
    leaking = _probe(catalog, tmp_path / "leak", {"khoa": [SQLCandidate(sql=f"SELECT '{SECRET}' AS k")]},
                     secrets=secrets)
    assert leaking["checks"]["no_api_key_in_output"] is False and leaking["passed"] is False
    clean = _probe(catalog, tmp_path / "clean", {"ok": [SQLCandidate(sql="SELECT COUNT(*) AS n FROM orders")]},
                   secrets=secrets)
    assert clean["checks"]["no_api_key_in_output"] is True
    for name in ("results.jsonl", "summary.md"):
        assert SECRET not in (tmp_path / "clean" / "out" / name).read_text(encoding="utf-8")


def test_cli_refuses_a_model_without_a_key(tmp_path, monkeypatch, capsys):
    """CLI dừng với mã 2 và không gọi mạng khi mô hình thiếu biến môi trường chứa khóa."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("VIQA_DB_PATH", str(tmp_path / "x.duckdb"))
    code = main(["--model", "gemini-flash-lite", "--out", str(tmp_path / "o"),
                 "--models", str(ROOT / "config" / "models.yaml")])
    assert code == 2 and "chưa sẵn sàng" in capsys.readouterr().err
