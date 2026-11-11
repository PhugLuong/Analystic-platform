import { useMemo, useState } from "react";
import { KeyRound, Network } from "lucide-react";

import type { WorkspaceSchema } from "../api/types";
import { formatNumber } from "../format";

/** Tables ordered by number of relations (most connected first), then by name. */
export function orderTables(schema: WorkspaceSchema) {
  const links = (name: string) => schema.foreign_keys.filter((key) => key.table === name || key.ref_table === name).length;
  return [...schema.tables].sort((a, b) => links(b.name) - links(a.name) || a.name.localeCompare(b.name));
}

export function RelationDiagram({ schema, selected, onSelect }: { schema: WorkspaceSchema; selected?: string; onSelect: (table: string) => void }) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const ordered = useMemo(() => orderTables(schema), [schema]);
  return <section className="relation-diagram" aria-label="Sơ đồ quan hệ">
    {schema.foreign_keys.length === 0 && <><p>Chưa nhận diện được quan hệ giữa các bảng</p><p className="relation-hint">Quan hệ được suy tự động khi nạp dữ liệu.</p></>}
    <svg className="relation-lines" viewBox={`0 0 900 ${Math.max(260, Math.ceil(ordered.length / 3) * 220)}`} aria-label="Các quan hệ">
      {schema.foreign_keys.map((key) => { const from = ordered.findIndex((table) => table.name === key.table); const to = ordered.findIndex((table) => table.name === key.ref_table); return <line className={selected && (key.table === selected || key.ref_table === selected) ? "active" : undefined} key={`${key.table}.${key.column}`} x1={(from % 3) * 300 + 140} y1={Math.floor(from / 3) * 220 + 80} x2={(to % 3) * 300 + 140} y2={Math.floor(to / 3) * 220 + 80}><title>{key.column}</title></line>; })}
    </svg>
    <div className="relation-grid">{ordered.map((table) => { const linked = new Set(schema.foreign_keys.filter((key) => key.table === table.name).map((key) => key.column)); const visible = expanded[table.name] ? table.columns : table.columns.filter((column) => table.primary_key.includes(column.name) || linked.has(column.name)); return <article data-table-box className={table.name === selected ? "relation-box selected" : "relation-box"} key={table.name}>
      <button type="button" className="relation-title" aria-pressed={table.name === selected} onClick={() => onSelect(table.name)}><strong>{table.name}</strong><span>{formatNumber(table.row_count)} dòng</span></button>
      <ul>{visible.map((column) => <li key={column.name}>{table.primary_key.includes(column.name) ? <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa chính" /> : linked.has(column.name) ? <Network size={12} strokeWidth={1.75} aria-label="Khóa ngoại" /> : null}{column.name}</li>)}</ul>
      {visible.length < table.columns.length && <button type="button" onClick={() => setExpanded((value) => ({ ...value, [table.name]: true }))}>Hiện mọi cột</button>}
    </article>; })}</div>
  </section>;
}
