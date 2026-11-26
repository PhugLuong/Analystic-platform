import { describe, expect, it } from "vitest";

import { applyFormat, copyText, markdownTitle, parseInline, parseMarkdown } from "./markdown";

describe("parseMarkdown", () => {
  it("reads every kind of block", () => {
    const blocks = parseMarkdown([
      "# Tiêu đề", "Đoạn mở đầu", "tiếp theo.", "", "## Mục", "### Mục nhỏ", "- một", "- hai", "  - con", "* ba", "",
      "1. đầu", "2. sau", "", "> trích dẫn", "", "| Vùng | Doanh thu |", "|---|---|", "| SP | 41.746 |", "| RJ | 9.000 |", "", "---",
      "![Doanh thu theo vùng](chart://F2)",
    ].join("\n"));
    expect(blocks).toEqual([
      { type: "heading", level: 1, text: "Tiêu đề" },
      { type: "paragraph", text: "Đoạn mở đầu tiếp theo." },
      { type: "heading", level: 2, text: "Mục" },
      { type: "heading", level: 3, text: "Mục nhỏ" },
      { type: "list", ordered: false, start: 1, items: [
        { text: "một", children: null },
        { text: "hai", children: { type: "list", ordered: false, start: 1, items: [{ text: "con", children: null }] } },
        { text: "ba", children: null },
      ] },
      { type: "list", ordered: true, start: 1, items: [{ text: "đầu", children: null }, { text: "sau", children: null }] },
      { type: "quote", text: "trích dẫn" },
      { type: "table", header: ["Vùng", "Doanh thu"], rows: [["SP", "41.746"], ["RJ", "9.000"]] },
      { type: "rule" },
      { type: "chart", ref: "F2", caption: "Doanh thu theo vùng" },
    ]);
  });

  it("keeps a long numbered item together with its indented continuation line", () => {
    const [list] = parseMarkdown("1. **Giữ giá** — Căn cứ: số liệu.\n   Hành động: rà soát. Ưu tiên: Cao.\n2. **Hai** — Căn cứ: x.");
    expect(list).toMatchObject({ type: "list", ordered: true });
    expect(list.type === "list" && list.items.map((item) => item.text)).toEqual([
      "**Giữ giá** — Căn cứ: số liệu. Hành động: rà soát. Ưu tiên: Cao.", "**Hai** — Căn cứ: x.",
    ]);
  });

  it("shows HTML as plain text and never as markup", () => {
    const blocks = parseMarkdown("<script>alert('x')</script>\n\n[bấm vào](javascript:alert(1)) <img src=x onerror=alert(1)>");
    expect(blocks).toEqual([
      { type: "paragraph", text: "<script>alert('x')</script>" },
      { type: "paragraph", text: "[bấm vào](javascript:alert(1)) <img src=x onerror=alert(1)>" },
    ]);
    expect(parseInline("[bấm vào](javascript:alert(1)) <b>x</b>")).toEqual([{ kind: "text", text: "bấm vào <b>x</b>" }]);
  });

  it("does not turn an unfinished chart line into a chart block", () => {
    for (const partial of ["![Doanh thu", "![Doanh thu](chart:/", "![Doanh thu](chart://F", "![Doanh thu](chart://F1", "![](chart://Fx)"]) {
      const blocks = parseMarkdown(`Đoạn trước.\n\n${partial}`);
      expect(blocks.some((block) => block.type === "chart")).toBe(false);
      expect(blocks).toEqual([{ type: "paragraph", text: "Đoạn trước." }]);
    }
    expect(parseMarkdown("![ok](chart://F3)")).toEqual([{ type: "chart", ref: "F3", caption: "ok" }]);
  });

  it("keeps an unclosed ** as literal text and never throws on a cut draft", () => {
    expect(parseInline("giá **cao")).toEqual([{ kind: "text", text: "giá **cao" }]);
    expect(parseInline("a **b** và *c* với `d`")).toEqual([
      { kind: "text", text: "a " }, { kind: "strong", text: "b" }, { kind: "text", text: " và " },
      { kind: "em", text: "c" }, { kind: "text", text: " với " }, { kind: "code", text: "d" },
    ]);
    const full = "# Báo cáo\n\n- **Giá** tăng\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n![x](chart://F1)\n\n1. **Quyết định** — Căn cứ: y.";
    for (let end = 0; end <= full.length; end += 1) expect(() => parseMarkdown(full.slice(0, end))).not.toThrow();
  });
});

describe("markdown helpers", () => {
  it("finds the title from the first # line only", () => {
    expect(markdownTitle("Mở đầu\n## Mục\n# Tiêu đề thật\n# Hai")).toBe("Tiêu đề thật");
    expect(markdownTitle("## Chỉ có mục\nChữ")).toBeNull();
  });

  it("turns chart lines into [Biểu đồ: ...] for the clipboard", () => {
    expect(copyText("Câu dẫn\n![Doanh thu theo vùng](chart://F1)\nDiễn giải")).toBe("Câu dẫn\n[Biểu đồ: Doanh thu theo vùng]\nDiễn giải");
  });

  it("wraps a selection and prefixes the lines of a selection", () => {
    expect(applyFormat("abc def", 4, 7, "bold")).toEqual({ value: "abc **def**", start: 6, end: 9 });
    expect(applyFormat("abc def", 0, 3, "italic").value).toBe("*abc* def");
    expect(applyFormat("một\nhai\nba", 5, 6, "ordered")).toEqual({ value: "một\n1. hai\nba", start: 4, end: 10 });
    expect(applyFormat("một\nhai", 0, 7, "list").value).toBe("- một\n- hai");
    expect(applyFormat("một", 0, 0, "heading").value).toBe("## một");
    expect(applyFormat("một", 1, 1, "quote").value).toBe("> một");
  });
});
