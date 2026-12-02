"""T67: the money unit of a workspace, the display name and unit of result columns, and the unit in the insight."""
from __future__ import annotations

from pathlib import Path

from tests.conftest import MANIFEST
from viqa.catalog import Catalog
from viqa.columnlabels import column_labels
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutputV2, SchemaContext
from viqa.insight import Facts, compute_facts, numbers_supported, with_currency
from viqa.insight_v3 import write_insight_v3
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest, manifest_currency

RETAIL_MANIFEST = Path(__file__).parents[1] / "bench" / "retail" / "manifest.yaml"


# ------------------------------------------------------------------------------------------------ currency
def test_currency_from_manifest_key_is_trimmed_and_cut() -> None:
    assert manifest_currency({"currency": "  VND  ", "conventions_vi": ["Tiền tệ là real Brazil (BRL)."]}) == "VND"
    assert manifest_currency({"currency": "ABCDEFGHIJKLMN", "conventions_vi": []}) == "ABCDEFGHIJ"


def test_currency_from_convention_regex() -> None:
    conventions = ["Quy ước khác.", "Tiền tệ là real Brazil (BRL); không quy đổi.", "Đơn vị tiền: đồng (VND)."]
    assert manifest_currency({"conventions_vi": conventions}) == "BRL"
    assert manifest_currency({"conventions_vi": ["Đơn vị tiền là đô la (USD)."]}) == "USD"


def test_currency_empty_without_key_or_convention() -> None:
    assert manifest_currency({"conventions_vi": ["Mỗi dòng là một đơn hàng.", "Tiền tệ không nêu mã."]}) == ""
    assert manifest_currency({}) == ""


def test_manifest_loader_accepts_optional_currency(tmp_path) -> None:
    import yaml

    from tests.test_manifest import _valid_manifest

    data = _valid_manifest()
    data["currency"] = "BRL"
    path = tmp_path / "m.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert load_manifest(path)["currency"] == "BRL"
    del data["currency"]
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert "currency" not in load_manifest(path)


def test_real_retail_manifest_is_untouched_and_yields_no_key() -> None:
    assert "currency" not in load_manifest(RETAIL_MANIFEST)


def test_catalog_schema_context_carries_currency(retail_db) -> None:
    manifest = {**MANIFEST, "conventions_vi": [*MANIFEST.get("conventions_vi", []), "Tiền tệ là real Brazil (BRL)."]}
    with_unit = Catalog(retail_db, manifest=manifest)
    without = Catalog(retail_db, manifest=MANIFEST)
    try:
        assert with_unit.schema_context().currency == "BRL" and with_unit.currency() == "BRL"
        assert without.schema_context().currency == "" and without.currency() == ""
        assert with_unit.schema_context().to_prompt().replace("Tiền tệ là real Brazil (BRL).", "") != ""
    finally:
        with_unit.close()
        without.close()


def test_to_prompt_ignores_currency(catalog) -> None:
    schema = catalog.schema_context()
    plain = schema.to_prompt()
    marked = SchemaContext(**{**schema.model_dump(), "currency": "BRL"})
    assert marked.to_prompt() == plain
    assert "BRL" not in marked.to_prompt()


# ------------------------------------------------------------------------------------------------ labels
PLAN = AnalysisPlan(metrics=["Doanh thu", "tỷ lệ giao trễ", "Giá trị đơn hàng trung bình"],
                    dimensions=["tháng", "Danh mục sản phẩm"])


def test_label_matches_plan_names_without_accents() -> None:
    out = column_labels(["doanh_thu", "thang", "danh_muc_san_pham", "khac"], ["num", "str", "str", "num"], PLAN, "BRL")
    assert [item["label_vi"] for item in out] == ["Doanh thu", "Tháng", "Danh mục sản phẩm", ""]


def test_label_uses_cleaned_plan_names() -> None:
    plan = AnalysisPlan(metrics=["Doanh thu = SUM(price)", "Doanh số (tỷ lệ %)"])
    out = column_labels(["doanh_thu", "doanh_so"], ["num", "num"], plan, "BRL")
    assert out[0]["label_vi"] == "Doanh thu"
    assert out[1]["label_vi"] == "Doanh số"


def test_unit_only_for_numeric_money_columns() -> None:
    columns = ["doanh_thu", "ty_le_giao_tre", "gia_tri_don_hang_trung_binh", "ma_don_hang", "tong_tien",
               "pct_doanh_thu"]
    kinds = ["num", "num", "num", "num", "num", "num"]
    out = column_labels(columns, kinds, PLAN, "BRL")
    assert out[0]["unit"] == "BRL"
    assert out[1]["unit"] == ""           # rate name
    assert out[2]["unit"] == "BRL"        # label "Giá trị đơn hàng trung bình": money in the spec's rule
    assert out[3]["unit"] == ""
    assert out[4]["unit"] == ""           # no label and no accents in the name: the money words do not match
    assert out[5]["unit"] == ""           # percent name


def test_unit_empty_for_text_column_or_no_currency() -> None:
    assert column_labels(["doanh_thu"], ["str"], PLAN, "BRL")[0]["unit"] == ""
    assert column_labels(["doanh_thu"], ["num"], PLAN, "")[0]["unit"] == ""


def test_labels_without_plan() -> None:
    out = column_labels(["doanh_thu", "x"], ["num", "num"], None, "BRL")
    assert out == [{"label_vi": "", "unit": "BRL"}, {"label_vi": "", "unit": ""}]


def test_answer_record_has_label_and_unit() -> None:
    from viqa.api.app import _answer_record
    from viqa.contracts import Answer

    result = ExecutionResult(columns=["thang", "doanh_thu"], column_types=["VARCHAR", "DOUBLE"],
                             rows=[["2017-01", 1.0]], row_count=1)
    answer = Answer(question="Doanh thu theo tháng?", plan=AnalysisPlan(metrics=["doanh thu"], dimensions=["tháng"]),
                    sql="SELECT 1", result=result)
    record = _answer_record(answer, answer.question, "m", "BRL")
    assert record["columns"][0]["label_vi"] == "Tháng" and record["columns"][0]["unit"] == ""
    assert record["columns"][1]["label_vi"] == "Doanh thu" and record["columns"][1]["unit"] == "BRL"
    old = _answer_record(answer, answer.question, "m")
    assert old["columns"][1]["unit"] == ""


# ------------------------------------------------------------------------------------------------ insight
LINE = "Đơn vị tiền của dữ liệu: BRL. Khi nêu một số tiền, ghi đơn vị BRL ngay sau con số."


def _case():
    data = ExecutionResult(columns=["category", "revenue"], column_types=["VARCHAR", "DOUBLE"],
                           rows=[["Sports", 726033.19], ["News", 500.0]], row_count=2)
    plan = AnalysisPlan(answer_shape="comparison", metrics=["doanh thu"])
    return compute_facts(data, plan, "Doanh thu theo danh mục")


def _system_prompt(catalog, currency: str) -> str:
    llm = FakeLLM([InsightOutputV2(ket_luan="Sports dẫn đầu.", phat_hien=[], luu_y="", gia_thuyet="",
                                   next_questions=["Q1", "Q2", "Q3"])] * 3)
    schema = catalog.schema_context().model_copy(update={"currency": currency})
    write_insight_v3(llm, "Doanh thu theo danh mục", _case(), schema, "", None, [], None)
    return str(llm.calls[0][0]["content"])


def test_with_currency_helper() -> None:
    assert with_currency("khối", "") == "khối"
    assert with_currency("khối", "BRL") == f"khối\n{LINE}"


def test_v3_prompt_has_currency_line_only_when_set(catalog) -> None:
    with_line = _system_prompt(catalog, "BRL")
    without = _system_prompt(catalog, "")
    assert LINE in with_line
    assert "Đơn vị tiền của dữ liệu" not in without


def test_number_check_survives_currency_code() -> None:
    facts = Facts(lines=["Doanh thu: 726.033,19"], raw_numbers=[726033.19])
    assert numbers_supported("Doanh thu đạt 726.033,19 BRL.", facts, "")
    assert numbers_supported("Doanh thu đạt 726.033,19 BRL, thấp hơn 726.033,19 BRL.", facts, "")
    assert not numbers_supported("Doanh thu đạt 999.999,00 BRL.", facts, "")


# ------------------------------------------------------------------------------------------------ leak check
def _leak(text: str, column: str, question: str) -> str:
    from viqa.insight import leak_context, leak_reason

    facts = Facts(columns=[column])
    return leak_reason(text, leak_context(facts, None, question))


def test_spelt_out_vietnamese_alias_in_the_question_is_not_an_english_label() -> None:
    text = "Doanh thu tăng từ 111.798,36 BRL ở tháng 1/2017 lên 726.033,19 BRL ở tháng 12/2017."
    assert _leak(text, "doanh_thu", "Doanh thu theo từng tháng của năm 2017?") == ""


def test_metric_display_name_also_clears_the_spelt_out_phrase() -> None:
    from viqa.insight import leak_context, leak_reason

    facts = Facts(columns=["doanh_thu"], metric_vi="doanh thu")
    assert leak_reason("Doanh thu đạt 10.", leak_context(facts, None, "Tổng quan theo tháng")) == ""


def test_english_label_is_still_flagged() -> None:
    reason = _leak("Total freight cost is 10", "total_freight_cost", "Phí vận chuyển theo bang")
    assert reason.startswith("nhãn tiếng Anh")


def test_raw_identifier_is_still_flagged() -> None:
    assert _leak("Cột doanh_thu đạt 10.", "doanh_thu", "Doanh thu theo tháng").startswith("tên cột thô")
