import { useState } from "react";
import { BookOpen, KeyRound, Network, Table2 } from "lucide-react";

import type { Column, TableSchema, WorkspaceSchema } from "../api/types";
import { formatNumber } from "../format";
import { routeHref } from "../routing";
import { Card } from "./Card";
import { KindIcon } from "./KindIcon";
import { orderTables, RelationDiagram } from "./RelationDiagram";

const CONCEPT = /\s*\(khái niệm: [^)]*\)\s*$/;

function Meaning({ column }: { column: Column }) {
  if (column.source === "general" && column.general_vi) return <span className="model-meaning"><em className="model-general">{column.general_vi}</em> <span className="model-badge">Chung</span></span>;
  if ((column.source === "workspace" || column.source === "ai") && column.description_vi) return <span className="model-meaning">{column.description_vi.replace(CONCEPT, "")}</span>;
  return <span className="model-meaning model-empty">Chưa có ý nghĩa</span>;
}

function TableDetail({ table, schema, wid, sid, onSelect, onViewData }: {
  table: TableSchema; schema: WorkspaceSchema; wid: string; sid?: string; onSelect: (name: string) => void; onViewData: (name: string) => void;
}) {
  const outgoing = schema.foreign_keys.filter((key) => key.table === table.name);
  const incoming = schema.foreign_keys.filter((key) => key.ref_table === table.name);
  const linked = new Set(outgoing.map((key) => key.column));
  const described = (table.source === "workspace" || table.source === "ai") && table.description_vi;
  const catalog = routeHref(sid ? { kind: "session", wid, sid, screen: "catalog" } : { kind: "workspace", wid, screen: "catalog" });
  return <aside className="model-detail" aria-label="Chi tiết bảng">
    <Card title={<span className="model-mono">{table.name}</span>} subtitle={`${formatNumber(table.row_count)} dòng × ${table.columns.length} cột`}>
      <p className={described ? "model-desc" : "model-desc model-empty"}>{described ? table.description_vi : "Chưa có mô tả"}</p>
      <ul className="model-columns">{table.columns.map((column) => <li key={column.name}>
        <div className="model-column-head">
          {table.primary_key.includes(column.name) ? <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa chính" /> : linked.has(column.name) ? <Network size={12} strokeWidth={1.75} aria-label="Khóa ngoại" /> : null}
          <KindIcon kind={column.kind} /><span className="model-mono">{column.name}</span><span className="model-type">{column.duckdb_type}</span>
        </div>
        <Meaning column={column} />
      </li>)}</ul>
      {(outgoing.length > 0 || incoming.length > 0) && <section className="model-relations"><h3>Quan hệ</h3><ul>
        {outgoing.map((key) => <li key={`o:${key.column}:${key.ref_table}.${key.ref_column}`}><span className="model-mono">{key.column}</span> → <button type="button" className="model-link model-mono" onClick={() => onSelect(key.ref_table)}>{key.ref_table}</button><span className="model-mono">.{key.ref_column}</span></li>)}
        {incoming.map((key) => <li key={`i:${key.table}.${key.column}`}><button type="button" className="model-link model-mono" onClick={() => onSelect(key.table)}>{key.table}</button><span className="model-mono">.{key.column}</span> → <span className="model-mono">{key.ref_column}</span></li>)}
      </ul></section>}
      <div className="model-actions">
        <button type="button" className="primary" onClick={() => onViewData(table.name)}><Table2 size={14} strokeWidth={1.75} aria-hidden />Xem dữ liệu</button>
        <a className="model-secondary" href={catalog}><BookOpen size={14} strokeWidth={1.75} aria-hidden />Sửa ý nghĩa</a>
      </div>
    </Card>
  </aside>;
}

export function ModelScreen({ wid, sid, schema, onViewData }: { wid: string; sid?: string; schema: WorkspaceSchema; onViewData: (table: string) => void }) {
  const [picked, setPicked] = useState<string>();
  const selected = schema.tables.some((table) => table.name === picked) ? picked : orderTables(schema)[0]?.name;
  const table = schema.tables.find((item) => item.name === selected);
  return <>
    <div className="model-legend"><span><KeyRound size={12} strokeWidth={1.75} aria-hidden />Khóa chính</span><span><Network size={12} strokeWidth={1.75} aria-hidden />Khóa ngoại</span><span><i className="model-legend-line" />Quan hệ</span></div>
    <div className="model-layout">
      <RelationDiagram schema={schema} selected={selected} onSelect={setPicked} />
      {table && <TableDetail table={table} schema={schema} wid={wid} sid={sid} onSelect={setPicked} onViewData={onViewData} />}
    </div>
  </>;
}
