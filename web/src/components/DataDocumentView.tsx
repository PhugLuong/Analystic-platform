import { useState } from "react";
import { ChevronRight, KeyRound } from "lucide-react";

import type { ColumnProfile, Column, DataDocument, TableProfile } from "../api/types";
import { displayValue, formatNumber } from "../format";
import { KindIcon } from "./KindIcon";

function Meaning({ column }: { column: ColumnProfile }) {
  if (column.meaning_source === "general" && column.meaning) return <span className="model-meaning"><em className="model-general">{column.meaning}</em> <span className="model-badge">Chung</span></span>;
  if (column.meaning_source === "workspace" && column.meaning) return <span className="model-meaning">{column.meaning}</span>;
  return <span className="model-meaning model-empty">Chưa có ý nghĩa</span>;
}

function missing(pct: number): string {
  return pct === 0 ? "0%" : `${pct.toFixed(1).replace(".", ",")}%`;
}

function bound(column: ColumnProfile, value: string | null): string {
  if (value === null) return "—";
  if (column.kind === "num") {
    const number = Number(value);
    if (Number.isFinite(number)) return displayValue(number).text;
  }
  if (column.kind === "time") return displayValue(value, "time").text;
  return value;
}

function TableBlock({ table, initiallyOpen }: { table: TableProfile; initiallyOpen: boolean }) {
  const [open, setOpen] = useState(initiallyOpen);
  return <section className="doc-table">
    <button type="button" className="doc-table-head" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      <ChevronRight className={open ? "open" : ""} size={14} strokeWidth={1.75} aria-hidden />
      <span className="model-mono">{table.name}</span>
      <span className="doc-table-sub">{formatNumber(table.row_count)} dòng × {table.columns.length} cột</span>
    </button>
    {open && <>
      {table.description && <p className="doc-table-desc">{table.description}</p>}
      <div className="table-wrap"><table>
        <thead><tr><th>Cột</th><th>Ý nghĩa</th><th>Thiếu</th><th>Giá trị khác</th><th>Nhỏ nhất</th><th>Lớn nhất</th><th>Ngoại lai</th><th>Hay gặp</th></tr></thead>
        <tbody>{table.columns.map((column) => <tr key={column.name}>
          <td><span className="doc-col">{column.is_key && <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa" />}<KindIcon kind={column.kind as Column["kind"]} /><span className="model-mono">{column.name}</span></span></td>
          <td className="doc-meaning"><Meaning column={column} /></td>
          <td className="numeric">{missing(column.null_pct)}</td>
          <td className="numeric">{formatNumber(column.distinct_count)}</td>
          <td>{bound(column, column.min)}</td>
          <td>{bound(column, column.max)}</td>
          <td className="numeric">{column.outlier_count === null ? "—" : formatNumber(column.outlier_count)}</td>
          <td>{column.top_values.join(", ")}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}

function Section({ title, items }: { title: string; items: string[] }) {
  return <section className="doc-section"><h3 className="section-label">{title}</h3><ul>{items.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul></section>;
}

export function DataDocumentView({ document: doc }: { document: DataDocument }) {
  return <div className="data-document">
    {doc.summary.length > 0 && <Section title="Tổng quan" items={doc.summary} />}
    <section className="doc-section">
      <h3 className="section-label">Vấn đề chất lượng</h3>
      {doc.issues.length ? <ul>{doc.issues.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul> : <p className="muted">Không phát hiện vấn đề chất lượng</p>}
    </section>
    {doc.relations.length > 0 && <Section title="Quan hệ" items={doc.relations} />}
    {doc.conventions.length > 0 && <Section title="Quy ước của dữ liệu" items={doc.conventions} />}
    {doc.tables.map((table, index) => <TableBlock key={table.name} table={table} initiallyOpen={index === 0} />)}
  </div>;
}
