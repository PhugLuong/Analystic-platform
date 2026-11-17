import { useEffect, useRef, useState } from "react";
import { KindIcon } from "./KindIcon";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";

import { api } from "../api/client";
import type { PreviewResponse, TableSchema } from "../api/types";
import { displayValue } from "../format";

type Sort = { column: string; desc: boolean } | null;
export type ColumnFocus = { column: string; nonce: number };

const PAGE_SIZE = 50;
const HIGHLIGHT_MS = 1500;

/** Power BI "Data view" grid: sticky header, zebra rows, cell selection, no totals. */
export function TableView({ wid, table, focus }: { wid: string; table: TableSchema; focus?: ColumnFocus }) {
  const [page, setPage] = useState(0); const [sort, setSort] = useState<Sort>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null); const [error, setError] = useState("");
  const [menu, setMenu] = useState<string | null>(null);
  const [cell, setCell] = useState<{ row: number; column: number } | null>(null);
  const [expired, setExpired] = useState(0);
  const highlight = focus && focus.nonce !== expired && table.columns.some((column) => column.name === focus.column) ? focus.column : null;
  const gridRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    let active = true; const offset = page * PAGE_SIZE;
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (sort) { query.set("order_by", sort.column); query.set("desc", String(sort.desc)); }
    void api.workspacePreview(wid, table.name, query.toString()).then((value) => { if (active) { setPreview(value); setError(""); setCell(null); } }).catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Không thể xem bảng"); });
    return () => { active = false; };
  }, [page, sort, table.name, wid]);
  useEffect(() => {
    if (!menu) return;
    const close = (event: PointerEvent) => { if (!(event.target instanceof Element) || !event.target.closest(".grid-menu, .grid-sort-menu")) setMenu(null); };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [menu]);
  useEffect(() => {
    if (!focus || !table.columns.some((column) => column.name === focus.column)) return;
    const header = [...(gridRef.current?.querySelectorAll<HTMLElement>("th[data-column]") ?? [])].find((node) => node.dataset.column === focus.column);
    header?.scrollIntoView?.({ block: "nearest", inline: "center" });
    const timer = setTimeout(() => setExpired(focus.nonce), HIGHLIGHT_MS);
    return () => clearTimeout(timer);
  }, [focus, table.columns]);
  const changeSort = (column: string) => {
    setPage(0);
    setSort((value) => value?.column !== column ? { column, desc: false } : value.desc ? null : { column, desc: true });
  };
  const setOrder = (column: string, desc: boolean | null) => { setMenu(null); setPage(0); setSort(desc === null ? null : { column, desc }); };
  const offset = page * PAGE_SIZE; const count = preview?.rows.length ?? 0; const end = offset + count;
  const nextDisabled = count < PAGE_SIZE || end >= table.row_count;
  return <section className="workspace-table-view">
    <div className="grid-title"><code>{table.name}</code>{table.description_vi && <span className="grid-description" title={table.description_vi}>{table.description_vi}</span>}</div>
    {error && <div className="notice error">{error}</div>}
    <div className="table-wrap grid-scroll" ref={gridRef}>
      <table className="pbi-grid">
        <thead><tr>{table.columns.map((column) => <th className={`${column.kind === "num" ? "numeric" : ""}${highlight === column.name ? " col-highlight" : ""}`} data-column={column.name} title={column.description_vi} key={column.name}>
          <div className="grid-head">
            <button type="button" className="grid-sort" onClick={() => changeSort(column.name)}><KindIcon kind={column.kind} /> {column.name}{sort?.column === column.name && <span className="sort-mark" aria-label={sort.desc ? "giảm dần" : "tăng dần"}>{sort.desc ? "↓" : "↑"}</span>}</button>
            <button type="button" className="grid-sort-menu" aria-label={`Tùy chọn sắp xếp ${column.name}`} aria-haspopup="menu" aria-expanded={menu === column.name} onClick={() => setMenu(menu === column.name ? null : column.name)}><ChevronDown size={12} strokeWidth={1.75} aria-hidden /></button>
            {menu === column.name && <div className="grid-menu" role="menu">
              <button type="button" role="menuitem" onClick={() => setOrder(column.name, false)}>Sắp xếp tăng dần</button>
              <button type="button" role="menuitem" onClick={() => setOrder(column.name, true)}>Sắp xếp giảm dần</button>
              <button type="button" role="menuitem" onClick={() => setOrder(column.name, null)}>Bỏ sắp xếp</button>
            </div>}
          </div>
        </th>)}</tr></thead>
        <tbody>{preview?.rows.map((row, rowIndex) => <tr key={rowIndex}>{table.columns.map((column, columnIndex) => {
          const value = displayValue(row[columnIndex], column.kind);
          const classes = [column.kind === "num" ? "numeric" : "", cell?.row === rowIndex && cell.column === columnIndex ? "cell-selected" : "", highlight === column.name ? "col-highlight" : ""].filter(Boolean).join(" ");
          return <td className={classes} title={value.title} key={column.name} onClick={() => setCell({ row: rowIndex, column: columnIndex })}>{value.text}</td>;
        })}</tr>)}</tbody>
      </table>
    </div>
    <div className="grid-pager"><button type="button" aria-label="Trang trước" disabled={page === 0} onClick={() => setPage((value) => value - 1)}><ChevronLeft size={14} strokeWidth={1.75} aria-hidden /></button>
      <span>Dòng {count ? offset + 1 : 0}–{end}</span>
      <button type="button" aria-label="Trang sau" disabled={nextDisabled} onClick={() => setPage((value) => value + 1)}><ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button></div>
  </section>;
}
