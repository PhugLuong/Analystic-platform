import { isMarkdownReport, type MarkdownReport, type Report } from "../api/types";
import { parseInline, parseMarkdown, type Block, type ListBlock } from "./markdown";

type TableExport = { columns: string[]; rows: string[][] };
const sourceLabels = { llm: "Đã kiểm số liệu", facts: "Dữ kiện tự động", user: "Người dùng sửa" } as const;

const escapeHtml = (value: unknown): string => String(value ?? "")
  .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;").replaceAll("'", "&#39;");

const list = (title: string, values: string[]) => values.length
  ? `<section><h2>${escapeHtml(title)}</h2><ul>${values.map((value) => `<li>${escapeHtml(value)}</li>`).join("")}</ul></section>` : "";

const tableHtml = (table?: TableExport) => table ? `<table><thead><tr>${table.columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}</tr></thead><tbody>${table.rows.map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table>` : "";

const inlineHtml = (text: string) => parseInline(text).map((part) => {
  const value = escapeHtml(part.text);
  return part.kind === "strong" ? `<strong>${value}</strong>` : part.kind === "em" ? `<em>${value}</em>` : part.kind === "code" ? `<code>${value}</code>` : value;
}).join("");

const listHtml = (block: ListBlock): string => {
  const tag = block.ordered ? "ol" : "ul";
  const start = block.ordered && block.start !== 1 ? ` start="${block.start}"` : "";
  return `<${tag}${start}>${block.items.map((item) => `<li>${inlineHtml(item.text)}${item.children ? listHtml(item.children) : ""}</li>`).join("")}</${tag}>`;
};

function blockHtml(block: Block, charts: Record<string, string>, tables: Record<string, TableExport>): string {
  switch (block.type) {
    case "heading": return `<h${block.level}>${inlineHtml(block.text)}</h${block.level}>`;
    case "paragraph": return `<p>${inlineHtml(block.text)}</p>`;
    case "list": return listHtml(block);
    case "quote": return `<blockquote>${inlineHtml(block.text)}</blockquote>`;
    case "rule": return "<hr>";
    case "table": return `<table><thead><tr>${block.header.map((cell) => `<th>${inlineHtml(cell)}</th>`).join("")}</tr></thead><tbody>${block.rows.map((row) => `<tr>${block.header.map((_, index) => `<td>${inlineHtml(row[index] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    case "chart": return `<figure>${charts[block.ref] ?? tableHtml(tables[block.ref])}${block.caption ? `<figcaption>${escapeHtml(block.caption)}</figcaption>` : ""}</figure>`;
  }
}

/** The Markdown report as one standalone page: every piece of text is escaped; charts are the SVG drawn on screen, or a 10-row table. */
function markdownReportHtml(report: MarkdownReport, charts: Record<string, string>, tables: Record<string, TableExport>): string {
  const body = parseMarkdown(report.markdown).map((block) => blockHtml(block, charts, tables)).join("");
  const edited = report.edited ? " · Đã chỉnh sửa" : "";
  return `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${escapeHtml(report.title)}</title><style>body{max-width:720px;margin:40px auto;padding:0 24px;background:white;color:#141414;font:17px/1.7 system-ui,sans-serif}h1,h2,h3{font-family:Georgia,serif;line-height:1.3}h1{font-size:30px}h2{margin-top:36px;font-size:22px}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:6px 8px;border:1px solid #ddd;text-align:left}figure{margin:20px 0;text-align:center}figcaption{color:#76716a;font-size:14px;font-style:italic}svg{max-width:100%;height:auto}blockquote{margin:16px 0;padding-left:16px;border-left:3px solid #bccbf4;color:#3f3d3a}code{font-family:monospace}.footer{margin-top:40px;color:#76716a;font-size:12px}</style></head><body>${body}<p class="footer">Viết bởi trợ lý ViSight · Số liệu đã được kiểm: ${report.checked.kept} khối giữ nguyên, ${report.checked.replaced} khối thay bằng dữ kiện, ${report.checked.dropped} khối bị bỏ${edited} · ${escapeHtml(new Date().toLocaleString("vi-VN"))}</p></body></html>`;
}

/** `charts` and `tables` are keyed by `session_id/result_id` for a section report and by `F<n>` for a Markdown report. */
export function reportHtml(report: Report, charts: Record<string, string>, tables: Record<string, TableExport>): string {
  if (isMarkdownReport(report)) return markdownReportHtml(report, charts, tables);
  const sections = report.sections.map((section) => {
    const key = `${section.session_id}/${section.result_id}`;
    return `<section class="report-section"><h2>${escapeHtml(section.heading)}</h2><p>${escapeHtml(section.text)}</p><small>${escapeHtml(sourceLabels[section.source])}</small>${charts[key] ?? tableHtml(tables[key])}</section>`;
  }).join("");
  return `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${escapeHtml(report.title)}</title><style>body{max-width:760px;margin:40px auto;padding:0 24px;background:white;color:#141414;font:16px/1.6 system-ui,sans-serif}h1,h2{font-family:Georgia,serif}h1{font-size:30px}h2{margin-top:28px}table{width:100%;border-collapse:collapse}th,td{padding:6px 8px;border:1px solid #ddd;text-align:left}svg{max-width:100%;height:auto}.footer{margin-top:40px;font-size:12px}</style></head><body><h1>${escapeHtml(report.title)}</h1><p>${escapeHtml(report.context)}</p>${list("Tóm tắt", report.summary)}${sections}${list("Điều cần kiểm chứng", report.checks)}${list("Khuyến nghị", report.recommendations)}${list("Giới hạn", report.limitations)}<p class="footer">Tạo bởi ViSight · ${escapeHtml(new Date().toLocaleString("vi-VN"))}</p></body></html>`;
}
