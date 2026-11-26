import { describe, expect, it } from "vitest";

import type { MarkdownReport, Report } from "../api/types";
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

  describe("Markdown report", () => {
    const markdownReport: MarkdownReport = {
      format: "markdown", title: "Doanh thu", edited: true, source: "llm", page: null,
      checked: { kept: 4, replaced: 1, dropped: 2, decisions: 2 },
      charts: [{ ref: "F1", session_id: "s1", result_id: "kq_1", question: "Q1" }, { ref: "F2", session_id: "s1", result_id: "kq_2", question: "Q2" }],
      markdown: ["# Báo cáo <script>alert(1)</script>", "Đoạn có **đậm** & <img src=x onerror=alert(1)> và [liên kết](javascript:alert(1)).", "![Biểu đồ <một>](chart://F1)", "![Biểu đồ hai](chart://F2)", "- <b>gạch</b>"].join("\n\n"),
    };

    it("escapes all text, keeps the drawn SVG and falls back to a table for a chart that was not drawn", () => {
      const html = reportHtml(markdownReport, { F1: "<svg data-chart=\"1\"></svg>" }, { F2: { columns: ["<cột>"], rows: [["<td>"]] } });
      expect(html).not.toContain("<script>");
      expect(html).not.toContain("<img");
      expect(html).not.toContain("javascript:");
      expect(html).toContain("<h1>Báo cáo &lt;script&gt;alert(1)&lt;/script&gt;</h1>");
      expect(html).toContain("<strong>đậm</strong> &amp; &lt;img src=x onerror=alert(1)&gt;");
      expect(html).toContain("<svg data-chart=\"1\"></svg>");
      expect(html).toContain("<figcaption>Biểu đồ &lt;một&gt;</figcaption>");
      expect(html).toContain("<th>&lt;cột&gt;</th>");
      expect(html).toContain("<td>&lt;td&gt;</td>");
      expect(html).toContain("<li>&lt;b&gt;gạch&lt;/b&gt;</li>");
      expect(html).toContain("4 khối giữ nguyên, 1 khối thay bằng dữ kiện, 2 khối bị bỏ");
      expect(html).toContain("Đã chỉnh sửa");
    });
  });
});
