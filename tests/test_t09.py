"""T09: repairable SQL mistakes, three-tier knowledge store (tiers A and C), retrieval and wiring."""
from __future__ import annotations

import argparse
import json

import pytest
from fastapi.testclient import TestClient

from viqa.api.app import create_app
from viqa.bench.__main__ import _build_meta
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.knowledge import BUILTIN_DIR, KnowledgeError, KnowledgeStore, domain_context, method_context
from viqa.knowledge.search import fold, tokenize
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.safety import check_read_only

TABLES = {"products", "orders", "order_products"}


def write_item(root, pack, slug, title, body, *, tier="domain", tags=(), always=False, kinds=()):
    path = root / pack / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    kinds_line = f"kinds: [{', '.join(kinds)}]\n" if kinds else ""
    path.write_text(
        f"---\ntitle: {title}\ntier: {tier}\ntags: [{', '.join(tags)}]\nalways_apply: {str(always).lower()}\n"
        f"{kinds_line}---\n\n{body}\n",
        encoding="utf-8",
    )


@pytest.fixture()
def tiny_store(tmp_path):
    builtin = tmp_path / "builtin"
    write_item(builtin, "chung", "nguyen_tac", "Nguyên tắc chung", "Không bịa cột.", always=True)
    write_item(builtin, "chung", "doanh_thu", "Doanh thu", "Tổng tiền hàng của đơn hoàn tất.", tags=["doanh số"])
    write_item(builtin, "chung", "khach_quay_lai", "Khách quay lại", "Khách có từ 2 đơn trở lên.", tags=["mua lại"])
    write_item(builtin, "chung", "giao_hang", "Thời gian giao hàng", "Số ngày từ đặt đến nhận.", tags=["giao trễ"])
    write_item(builtin, "chung", "danh_gia", "Điểm đánh giá", "Khách chấm từ 1 đến 5 sao.")
    write_item(builtin, "pp", "bao_cao", "Báo cáo", "Tóm tắt, phát hiện, khuyến nghị.", tier="method",
               kinds=["report"])
    return KnowledgeStore(builtin, tmp_path / "custom")


# ---------------- Phần 0: lỗi phân tích SQL được tự sửa ----------------

@pytest.mark.parametrize("sql", [
    "",
    "SELECT o.x FROM orders or WHERE or.order_id = 1",   # bí danh là từ khóa → không phân tích được
    "SELECT * FROM khong_co",
    "SELECT 1; SELECT 2",
])
def test_model_mistakes_are_repairable(sql):
    verdict = check_read_only(sql, TABLES)
    assert verdict.ok is False and verdict.repairable is True


@pytest.mark.parametrize("sql", [
    "DELETE FROM orders",
    "SELECT * FROM read_csv('x.csv')",
    "SELECT * FROM other.orders",
    "CREATE TABLE t AS SELECT 1",
])
def test_dangerous_statements_stay_final(sql):
    verdict = check_read_only(sql, TABLES)
    assert verdict.ok is False and verdict.repairable is False


def test_unparseable_sql_enters_repair_loop_and_recovers(catalog):
    llm = FakeLLM([
        SQLCandidate(sql="SELECT COUNT(*) AS n FROM orders or WHERE or.order_id > 0"),
        SQLCandidate(sql="SELECT COUNT(*) AS n FROM orders"),
    ])
    events = list(Pipeline(catalog, llm, Settings(planner=False, max_repairs=2)).stream("Có bao nhiêu đơn?"))
    answer = events[-1].payload["answer"]
    assert [e.type for e in events] == ["schema", "sql", "repair", "result", "done"]
    assert answer["result"]["rows"] == [[3]]
    assert answer["attempts"][0]["safety_rejected"] is False
    assert "Không phân tích được SQL" in answer["attempts"][0]["error"]
    assert "Không phân tích được SQL" in llm.calls[1][0]["content"]  # lỗi được đưa cho bước sửa


def test_unparseable_sql_uses_the_shared_repair_budget(catalog):
    bad = SQLCandidate(sql="SELECT * FROM orders or")
    llm = FakeLLM([bad, bad])
    answer = Pipeline(catalog, llm, Settings(planner=False, max_repairs=1)).run("q")
    assert len(llm.calls) == 2 and len(answer.attempts) == 2
    assert answer.error and not answer.attempts[-1].safety_rejected  # lỗi thường, không phải "bị chặn"


def test_delete_is_still_blocked_without_repair(catalog):
    llm = FakeLLM([SQLCandidate(sql="DELETE FROM orders")])
    events = list(Pipeline(catalog, llm, Settings(planner=False, max_repairs=2)).stream("Xóa đơn"))
    assert [e.type for e in events] == ["schema", "sql", "error", "done"]
    assert events[2].payload["safety"] is True and len(llm.calls) == 1


# ---------------- Kho tri thức ----------------

def test_builtin_knowledge_is_valid_and_covers_three_packs():
    store = KnowledgeStore(BUILTIN_DIR)
    packs = {item.pack for item in store.items()}
    assert {"ban_le", "kinh_doanh_chung", "phuong_phap"} <= packs
    assert len(store.items(tier="domain")) >= 20 and len(store.items(tier="method")) >= 8
    assert any(item.always_apply for item in store.items(tier="domain"))
    for item in store.items(tier="method"):
        assert item.kinds, item.id
    for kind in ("describe", "analyze", "report"):
        assert method_context(store, kind), kind


def test_fold_and_tokenize_handle_vietnamese():
    assert fold("Đơn hàng ĐÃ giao") == "don hang da giao"
    tokens = tokenize("Doanh thu của cửa hàng")
    assert "doanh_thu" in tokens and "cua_hang" in tokens and "cua" not in tokens


@pytest.mark.parametrize(("question", "expected"), [
    ("Tỷ lệ khách hàng quay lại là bao nhiêu?", "ban_le/khach_quay_lai"),
    ("10 danh mục bán chạy nhất năm 2017", "ban_le/san_pham_ban_chay"),
    ("Thời gian giao hàng trung bình theo bang", "ban_le/giao_hang"),
    ("Lợi nhuận tháng 3 là bao nhiêu", "ban_le/loi_nhuan"),
    ("Doanh thu tăng trưởng so với tháng trước", "kinh_doanh_chung/tang_truong"),
])
def test_builtin_retrieval_ranks_the_relevant_item_in_top_two(question, expected):
    ids = [item.id for item, _ in KnowledgeStore(BUILTIN_DIR).search(question, k=2)]
    assert expected in ids


def test_domain_context_puts_always_apply_first_and_drops_weak_matches(tiny_store):
    items = domain_context(tiny_store, "Tỷ lệ khách quay lại")
    ids = [item.id for item in items]
    assert ids[0] == "chung/nguyen_tac" and "chung/khach_quay_lai" in ids
    assert "chung/giao_hang" not in ids
    # "danh_gia" chỉ khớp yếu (một chữ "khách"): vượt ngưỡng tuyệt đối thấp nhưng dưới ngưỡng tương đối.
    weak = [item.id for item in domain_context(tiny_store, "Tỷ lệ khách quay lại", min_score=0.1)]
    assert "chung/khach_quay_lai" in weak and "chung/danh_gia" not in weak
    assert "chung/danh_gia" in [i.id for i, _ in tiny_store.search("Tỷ lệ khách quay lại", min_score=0.1)]
    assert all(item.tier == "domain" for item in items)
    assert [item.id for item in domain_context(tiny_store, "xyz không liên quan")] == ["chung/nguyen_tac"]


def test_custom_items_crud_persist_and_builtin_is_read_only(tiny_store, tmp_path):
    created = tiny_store.create("rieng", "doi_tra", {"tier": "domain", "title": "Đổi trả", "body": "Trong 7 ngày."})
    assert created.source == "custom" and (tmp_path / "custom" / "rieng" / "doi_tra.md").is_file()
    reloaded = KnowledgeStore(tmp_path / "builtin", tmp_path / "custom")
    assert reloaded.get("rieng/doi_tra").body == "Trong 7 ngày."
    assert tiny_store.search("bảo hành") == []  # dựng chỉ mục trước khi sửa
    updated = tiny_store.update("rieng/doi_tra", {"body": "Trong 30 ngày.", "tags": ["bảo hành"]})
    assert updated.body == "Trong 30 ngày." and updated.title == "Đổi trả"
    assert [i.id for i, _ in tiny_store.search("bảo hành")] == ["rieng/doi_tra"]  # chỉ mục được rebuild
    with pytest.raises(PermissionError):
        tiny_store.update("chung/doanh_thu", {"body": "x"})
    with pytest.raises(PermissionError):
        tiny_store.delete("chung/doanh_thu")
    with pytest.raises(FileExistsError):
        tiny_store.create("rieng", "doi_tra", {"tier": "domain", "title": "x", "body": "y"})
    with pytest.raises(KnowledgeError):
        tiny_store.create("Rieng", "../x", {"tier": "domain", "title": "x", "body": "y"})
    with pytest.raises(KnowledgeError):
        tiny_store.create("rieng", "rong", {"tier": "domain", "title": "x", "body": "   "})
    tiny_store.delete("rieng/doi_tra")
    assert not (tmp_path / "custom" / "rieng" / "doi_tra.md").exists()


def test_custom_item_clashing_with_builtin_is_rejected(tmp_path):
    write_item(tmp_path / "b", "chung", "a", "A", "x")
    write_item(tmp_path / "c", "chung", "a", "A2", "y")
    with pytest.raises(KnowledgeError):
        KnowledgeStore(tmp_path / "b", tmp_path / "c")


def test_version_changes_with_content(tiny_store):
    before = tiny_store.version()
    tiny_store.create("rieng", "moi", {"tier": "domain", "title": "Mới", "body": "Nội dung."})
    assert tiny_store.version() != before


# ---------------- Pipeline ----------------

def capture_sql_llm(sql: str):
    return FakeLLM([lambda messages: SQLCandidate(sql=sql)])


def test_pipeline_injects_knowledge_into_prompt_and_streams_it(catalog, tiny_store):
    llm = capture_sql_llm("SELECT COUNT(*) FROM orders")
    events = list(Pipeline(catalog, llm, Settings(planner=False), tiny_store).stream("Doanh thu là bao nhiêu?"))
    assert [e.type for e in events] == ["schema", "knowledge", "sql", "result", "done"]
    titles = [item["title"] for item in events[1].payload["items"]]
    assert titles[0] == "Nguyên tắc chung" and "Doanh thu" in titles
    system = llm.calls[0][0]["content"]
    assert "Tri thức nghiệp vụ chung" in system and "Doanh thu: Tổng tiền hàng của đơn hoàn tất." in system
    assert events[-1].payload["answer"]["knowledge_used"] == titles


def test_knowledge_switch_off_or_no_store_keeps_pre_t09_prompt(catalog, tiny_store):
    baseline = capture_sql_llm("SELECT 1")
    Pipeline(catalog, baseline, Settings(planner=False)).run("Doanh thu?")
    switched_off = capture_sql_llm("SELECT 1")
    off = Settings(planner=False, knowledge=False)
    events = list(Pipeline(catalog, switched_off, off, tiny_store).stream("Doanh thu?"))
    assert switched_off.calls == baseline.calls
    assert "knowledge" not in [e.type for e in events]
    assert "Tri thức nghiệp vụ chung" not in baseline.calls[0][0]["content"]


def test_settings_parse_knowledge_switch(monkeypatch):
    monkeypatch.setenv("VIQA_KNOWLEDGE", "0")
    assert Settings().knowledge is False
    monkeypatch.setenv("VIQA_KNOWLEDGE", "on")
    with pytest.raises(ValueError):
        Settings()


# ---------------- API ----------------

def make_client(catalog, store, **settings):
    app = create_app(Settings(row_limit=100, max_repairs=1, planner=False, **settings), catalog=catalog,
                     knowledge=store, fake_llm=True,
                     llm_factory=lambda _: capture_sql_llm("SELECT COUNT(*) AS n FROM orders"))
    return TestClient(app)


def test_knowledge_api_list_search_get_and_crud(catalog, tiny_store):
    with make_client(catalog, tiny_store) as client:
        assert {i["id"] for i in client.get("/api/knowledge", params={"tier": "method"}).json()} == {"pp/bao_cao"}
        found = client.get("/api/knowledge/search", params={"q": "khách quay lại"}).json()
        assert found[0]["id"] == "chung/khach_quay_lai" and found[0]["score"] > 0
        assert client.get("/api/knowledge/chung/doanh_thu").json()["source"] == "builtin"
        assert client.get("/api/knowledge/chung/khong_co").status_code == 404
        body = {"pack": "rieng", "slug": "vat", "tier": "domain", "title": "VAT", "body": "Doanh thu chưa gồm VAT."}
        assert client.post("/api/knowledge", json=body).status_code == 201
        assert client.post("/api/knowledge", json=body).status_code == 409
        assert client.put("/api/knowledge/rieng/vat", json={"always_apply": True}).json()["always_apply"] is True
        assert client.put("/api/knowledge/chung/doanh_thu", json={"body": "x"}).status_code == 403
        assert client.put("/api/knowledge/rieng/vat", json={"body": ""}).status_code == 400
        assert client.post("/api/knowledge", json={**body, "slug": "x", "unknown": 1}).status_code == 422
        assert client.delete("/api/knowledge/chung/doanh_thu").status_code == 403
        assert client.delete("/api/knowledge/rieng/vat").status_code == 204
        assert client.delete("/api/knowledge/rieng/vat").status_code == 404


def test_ask_streams_knowledge_event_and_records_titles(catalog, tiny_store):
    with make_client(catalog, tiny_store) as client:
        sid = client.post("/api/sessions").json()["session_id"]
        response = client.post(f"/api/sessions/{sid}/ask", json={"question": "Doanh thu tháng này"})
        blocks = [b for b in response.text.split("\n\n") if b.strip()]
        names = [b.splitlines()[0].removeprefix("event: ") for b in blocks]
        assert names == ["schema", "knowledge", "sql", "result", "answer", "end"]
        answer = json.loads(blocks[4].splitlines()[1].removeprefix("data: "))
        assert "Doanh thu" in answer["knowledge_used"] and answer["status"] == "ok"


# ---------------- Bench ----------------

def test_meta_records_knowledge_switch_and_version(catalog, tmp_path, tiny_store):
    for name in ("cases.yaml", "db.bin", "manifest.yaml"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    args = argparse.Namespace(llm="oracle", cases=str(tmp_path / "cases.yaml"), db=str(tmp_path / "db.bin"),
                              manifest=str(tmp_path / "manifest.yaml"), split="dev", retry_wait=0.0)
    meta = _build_meta(args, Settings(knowledge=True), [], "a", catalog.schema_context())
    assert meta["settings"]["knowledge"] is True
    assert len(tiny_store.version()) == 64
