import { describe, expect, it } from "vitest";

import type { Report } from "../api/types";
import { reportHtml } from "./reportHtml";

const report: Report = {
  title: "<script>alert('x')</script>", context: "Bối cảnh & dữ liệu", summary: ["Tóm tắt"], summary_source: "facts",
  sections: [{ heading: "<script>Mục</script>", text: "Nội dung", source: "facts", question: "Q", session_id: "s1", result_id: "kq_1" }],
  checks: ["Kiểm tra"], recommendations: ["Khuyến nghị"], limitations: [], source: "facts", edited: false,
};

describe("reportHtml", () => {
  it("escapes report and table strings", () => {
    const html = reportHtml(report, {}, { "s1/kq_1": { columns: ["<cột>"], rows: [["<img src=x>"]] } });
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&lt;cột&gt;");
    expect(html).toContain("&lt;img src=x&gt;");
  });

  it("places generated SVG in the matching section", () => {
    const html = reportHtml(report, { "s1/kq_1": "<svg data-chart=\"1\"></svg>" }, {});
    expect(html).toContain("<svg data-chart=\"1\"></svg>");
    expect(html).not.toContain("<table>");
  });

  it("falls back to a table when no SVG is available", () => {
    const html = reportHtml(report, {}, { "s1/kq_1": { columns: ["Cột"], rows: [["Giá trị"]] } });
    expect(html).toContain("<table>");
    expect(html).toContain("Giá trị");
  });
});
