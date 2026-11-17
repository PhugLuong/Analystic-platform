import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, MoreHorizontal, Plus, Table2 } from "lucide-react";

import { apiFetch } from "../api/client";
import type { TableSchema } from "../api/types";
import { KindIcon } from "./KindIcon";

const COLLAPSED_KEY = "viqa.data-pane-collapsed";

function storageGet(key: string): string { try { return localStorage.getItem(key) ?? ""; } catch { return ""; } }
function storageSet(key: string, value: string): void { try { localStorage.setItem(key, value); } catch { /* private mode */ } }

/** Lower-case, without Vietnamese diacritics, so "khach" finds "khách_hàng". */
export const fold = (value: string) => value.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();

/** Power BI style "Data pane": a searchable tree of tables and their columns. */
export function DataPane({ wid, tables, selected, upload, onSelectTable, onSelectColumn, onSchemaReload, onAddTable }: {
  wid: string;
  tables: TableSchema[];
  selected: string | undefined;
  upload: boolean;
  onSelectTable: (name: string) => void;
  onSelectColumn: (table: string, column: string) => void;
  onSchemaReload: () => void;
  onAddTable: () => void;
}) {
  const [collapsed, setCollapsed] = useState(() => storageGet(COLLAPSED_KEY) === "1");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [menu, setMenu] = useState<string | null>(null);
  const [error, setError] = useState("");
  const changeCollapsed = (value: boolean) => { setCollapsed(value); storageSet(COLLAPSED_KEY, value ? "1" : ""); };
  useEffect(() => {
    if (!menu) return;
    const close = (event: PointerEvent) => { if (!(event.target instanceof Element) || !event.target.closest(".pane-menu, .pane-dots")) setMenu(null); };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [menu]);
  if (collapsed) return <aside className="data-pane collapsed" aria-label="Dữ liệu">
    <button type="button" className="icon-button" aria-label="Mở ngăn dữ liệu" title="Mở ngăn dữ liệu" onClick={() => changeCollapsed(false)}>«</button>
  </aside>;
  const needle = fold(query.trim());
  const rows = tables.map((table) => {
    const tableHit = !needle || fold(table.name).includes(needle);
    const columns = needle && !tableHit ? table.columns.filter((column) => fold(column.name).includes(needle)) : table.columns;
    return { table, columns, visible: tableHit || columns.length > 0, expanded: open.has(table.name) || (needle !== "" && !tableHit) };
  }).filter((row) => row.visible);
  const toggle = (name: string) => setOpen((value) => { const next = new Set(value); if (next.has(name)) next.delete(name); else next.add(name); return next; });
  const remove = (name: string) => {
    setMenu(null);
    if (!window.confirm(`Xóa bảng “${name}”?`)) return;
    void apiFetch(`/api/workspaces/${encodeURIComponent(wid)}/tables/${encodeURIComponent(name)}`, { method: "DELETE" }).then(async (response) => {
      if (!response.ok) throw new Error((await response.json() as { detail?: string }).detail ?? "Không thể xóa bảng");
      setError(""); onSchemaReload();
    }).catch((caught: unknown) => setError(caught instanceof Error ? caught.message : "Không thể xóa bảng"));
  };
  return <aside className="data-pane" aria-label="Dữ liệu">
    <div className="pane-head">
      <h2>Dữ liệu</h2>
      <span className="pane-head-actions">
        <button type="button" className="icon-button" aria-label="Thêm bảng" title="Thêm bảng" onClick={onAddTable}><Plus size={14} strokeWidth={1.75} aria-hidden /></button>
        <button type="button" className="icon-button" aria-label="Thu gọn ngăn dữ liệu" title="Thu gọn ngăn dữ liệu" onClick={() => changeCollapsed(true)}>»</button>
      </span>
    </div>
    <input className="pane-search" type="search" placeholder="Tìm" aria-label="Tìm" value={query} onChange={(event) => setQuery(event.target.value)} />
    <div className="pane-tree" role="group" aria-label="Bảng dữ liệu">
      {rows.map(({ table, columns, expanded }) => <div className="pane-node" key={table.name}>
        <div className={table.name === selected ? "pane-row active" : "pane-row"}>
          <button type="button" className="pane-arrow" aria-expanded={expanded} aria-label={`${expanded ? "Đóng" : "Mở"} cột của ${table.name}`} onClick={() => toggle(table.name)}>
            {expanded ? <ChevronDown size={14} strokeWidth={1.75} aria-hidden /> : <ChevronRight size={14} strokeWidth={1.75} aria-hidden />}
          </button>
          <button type="button" className="pane-name" aria-current={table.name === selected ? "true" : undefined} onClick={() => onSelectTable(table.name)}><Table2 size={14} strokeWidth={1.75} aria-hidden /><span>{table.name}</span></button>
          {upload && <button type="button" className="pane-dots icon-button" aria-label={`Tùy chọn bảng ${table.name}`} aria-haspopup="menu" aria-expanded={menu === table.name}
            onClick={() => setMenu(menu === table.name ? null : table.name)}><MoreHorizontal size={14} strokeWidth={1.75} aria-hidden /></button>}
          {menu === table.name && <div className="pane-menu" role="menu"><button type="button" role="menuitem" onClick={() => remove(table.name)}>Xóa bảng</button></div>}
        </div>
        {expanded && <ul className="pane-columns">{columns.map((column) => <li key={column.name}>
          <button type="button" title={column.description_vi} onClick={() => onSelectColumn(table.name, column.name)}><KindIcon kind={column.kind} /><span>{column.name}</span></button>
        </li>)}</ul>}
      </div>)}
      {rows.length === 0 && <p className="muted pane-empty">Không có kết quả.</p>}
    </div>
    {error && <p className="field-error">{error}</p>}
  </aside>;
}
