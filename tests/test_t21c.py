"""T21c: general knowledge defines metrics but never decides scope (BIRD ss28, cr13 were refused on this)."""
from __future__ import annotations

from viqa.knowledge import BUILTIN_DIR, KnowledgeStore


def test_no_general_item_decides_scope():
    deciding = [item.id for item in KnowledgeStore(BUILTIN_DIR, None).items() if "ngoài phạm vi" in item.body]
    assert deciding == []


def test_profit_uses_an_existing_profit_column_before_cost_columns():
    body = KnowledgeStore(BUILTIN_DIR, None).get("ban_le/loi_nhuan").body
    assert body.index("cột lợi nhuận") < body.index("giá vốn")
    assert "giá nhập" in body and "công thức" in body
