import type { Report } from "../api/types";

type TableExport = { columns: string[]; rows: string[][] };
const sourceLabels = { llm: "Đã kiểm số liệu", facts: "Dữ kiện tự động", user: "Người dùng sửa" } as const;

const escapeHtml = (value: unknown): string => String(value ?? "")
  .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;").replaceAll("'", "&#39;");

const list = (title: string, values: string[]) => values.length
  ? `<section><h2>${escapeHtml(title)}</h2><ul>${values.map((value) => `<li>${escapeHtml(value)}</li>`).join("")}</ul></section>` : "";

const tableHtml = (table?: TableExport) => table ? `<table><thead><tr>${table.columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}</tr></thead><tbody>${table.rows.map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table>` : "";

export function reportHtml(report: Report, charts: Record<string, string>, tables: Record<string, TableExport>): string {
  const sections = report.sections.map((section) => {
    const key = `${section.session_id}/${section.result_id}`;
    return `<section class="report-section"><h2>${escapeHtml(section.heading)}</h2><p>${escapeHtml(section.text)}</p><small>${escapeHtml(sourceLabels[section.source])}</small>${charts[key] ?? tableHtml(tables[key])}</section>`;
  }).join("");
  return `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${escapeHtml(report.title)}</title><style>body{max-width:760px;margin:40px auto;padding:0 24px;background:white;color:#141414;font:16px/1.6 system-ui,sans-serif}h1,h2{font-family:Georgia,serif}h1{font-size:30px}h2{margin-top:28px}table{width:100%;border-collapse:collapse}th,td{padding:6px 8px;border:1px solid #ddd;text-align:left}svg{max-width:100%;height:auto}.footer{margin-top:40px;font-size:12px}</style></head><body><h1>${escapeHtml(report.title)}</h1><p>${escapeHtml(report.context)}</p>${list("Tóm tắt", report.summary)}${sections}${list("Điều cần kiểm chứng", report.checks)}${list("Khuyến nghị", report.recommendations)}${list("Giới hạn", report.limitations)}<p class="footer">Tạo bởi ViSight · ${escapeHtml(new Date().toLocaleString("vi-VN"))}</p></body></html>`;
}
