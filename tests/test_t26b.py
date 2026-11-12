"""T26b: general knowledge with checked references; no item forces an order-status filter on its own (D17)."""
from __future__ import annotations

import re

from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
from viqa.knowledge.fields import load_fields
from viqa.knowledge.model import parse_markdown

NEUTRAL = ["doanh_thu", "gia_ban_trung_binh", "gia_tri_don_trung_binh", "nguoi_ban", "san_pham_ban_chay",
           "so_luong_ban"]
FORCED = re.compile(r"(chỉ|trên) (tính )?(trên )?(các )?đơn (đã )?hoàn tất", re.IGNORECASE)


def store() -> KnowledgeStore:
    return KnowledgeStore(BUILTIN_DIR, None)


def test_status_filters_are_only_applied_when_asked():
    items = {item.id: item for item in store().items(tier="domain")}
    for slug in NEUTRAL:
        body = items[f"ban_le/{slug}"].body
        assert "không tự thêm điều kiện này" in body, slug
        assert not FORCED.search(body), slug
    forcing = [item.id for item in items.values() if FORCED.search(item.body)]
    assert forcing == [], forcing


def test_references_are_https_dated_and_cover_the_metric_definitions():
    items = {item.id: item for item in store().items()}
    with_refs = {item_id for item_id, item in items.items() if item.references}
    assert {"ban_le/doanh_thu", "ban_le/gia_tri_don_trung_binh", "ban_le/khach_quay_lai", "ban_le/loi_nhuan",
            "ban_le/ton_kho", "phuong_phap/rfm"} <= with_refs
    for item_id in with_refs:
        for reference in items[item_id].references:
            assert reference.url.startswith("https://") and reference.accessed in {"2026-11-11", "2026-11-12"}, item_id


def test_references_round_trip_through_markdown():
    item = store().get("ban_le/doanh_thu")
    again = parse_markdown(item.to_markdown(), pack="ban_le", slug="doanh_thu", source="builtin")
    assert again.references == item.references and again.body == item.body


def test_field_dictionary_entries_cite_schema_org_or_shopify():
    entries = load_fields()
    cited = [entry for entry in entries if entry.references]
    assert len(cited) >= 15
    for entry in cited:
        assert all(ref.url.startswith(("https://schema.org/", "https://help.shopify.com/")) for ref in entry.references)


def test_api_returns_references(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import make_client

    with make_client(catalog, monkeypatch, tmp_path) as client:
        body = client.get("/api/knowledge/ban_le/doanh_thu").json()
        assert body["references"][0]["url"].startswith("https://help.shopify.com/")
