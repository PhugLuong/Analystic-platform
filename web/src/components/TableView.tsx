import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";

import { api } from "../api/client";
import type { PreviewResponse, TableSchema } from "../api/types";
import { displayValue, formatNumber } from "../format";

const kindIcon = { num: "#", str: "Aa", time: "◷", bool: "✓" };
type Sort = { column: string; desc: boolean } | null;

export function TableView({ wid, table }: { wid: string; table: TableSchema }) {
  const [page, setPage] = useState(0); const [sort, setSort] = useState<Sort>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null); const [error, setError] = useState("");
  useEffect(() => {
    let active = true; const offset = page * 50;
    const query = new URLSearchParams({ limit: "50", offset: String(offset) });
    if (sort) { query.set("order_by", sort.column); query.set("desc", String(sort.desc)); }
    void api.workspacePreview(wid, table.name, query.toString()).then((value) => { if (active) { setPreview(value); setError(""); } }).catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Không thể xem bảng"); });
    return () => { active = false; };
  }, [page, sort, table.name, wid]);
  const changeSort = (column: string) => {
    setPage(0);
    setSort((value) => value?.column !== column ? { column, desc: false } : value.desc ? null : { column, desc: true });
  };
  const sortIcon = (column: string) => sort?.column !== column
    ? <ArrowUpDown size={14} strokeWidth={1.75} aria-hidden />
    : sort.desc ? <ArrowDown size={14} strokeWidth={1.75} aria-hidden /> : <ArrowUp size={14} strokeWidth={1.75} aria-hidden />;
  const offset = page * 50; const end = Math.min(offset + (preview?.rows.length ?? 0), table.row_count);
  return <section className="workspace-table-view">{error && <div className="notice error">{error}</div>}
    <div className="table-wrap"><table><thead><tr><th>#</th>{table.columns.map((column) => <th className={column.kind === "num" ? "numeric" : ""} title={column.description_vi} key={column.name}><button type="button" onClick={() => changeSort(column.name)}>{kindIcon[column.kind]} {column.name} {sortIcon(column.name)}</button></th>)}</tr></thead>
      <tbody>{preview?.rows.map((row, rowIndex) => <tr key={rowIndex}><td>{offset + rowIndex + 1}</td>{table.columns.map((column, columnIndex) => { const value = displayValue(row[columnIndex], column.kind); return <td className={column.kind === "num" ? "numeric" : ""} title={value.title} key={column.name}>{value.text}</td>; })}</tr>)}</tbody></table></div>
    <div className="pagination"><button disabled={page === 0} onClick={() => setPage((value) => value - 1)}><ChevronLeft size={14} strokeWidth={1.75} aria-hidden />Trước</button><span>Dòng {table.row_count ? offset + 1 : 0}–{end} / {formatNumber(table.row_count)}</span><button disabled={end >= table.row_count} onClick={() => setPage((value) => value + 1)}>Sau<ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button></div>
  </section>;
}
