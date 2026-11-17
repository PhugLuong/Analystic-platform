import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { BookOpen, KeyRound, LayoutGrid, Maximize2, MoreHorizontal, Pencil, Plus, ScanSearch, Table2, Trash2 } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { Column, ModelPosition, Relation, RelationInput, TableSchema, WorkspaceSchema } from "../api/types";
import { formatNumber } from "../format";
import { routeHref } from "../routing";
import { Card } from "./Card";
import { KindIcon } from "./KindIcon";
import { autoLayout, CARDINALITY, orderTables, RelationDiagram, relationKey } from "./RelationDiagram";
import type { Connection, DiagramHandle, Selection } from "./RelationDiagram";

const CONCEPT = /\s*\(khái niệm: [^)]*\)\s*$/;
const SAVE_DELAY_MS = 600;
const NEW_NOTE = "Bội số sẽ được tính từ dữ liệu sau khi lưu";

function Meaning({ column }: { column: Column }) {
  if (column.source === "general" && column.general_vi) return <span className="model-meaning"><em className="model-general">{column.general_vi}</em> <span className="model-badge">Chung</span></span>;
  if ((column.source === "workspace" || column.source === "ai") && column.description_vi) return <span className="model-meaning">{column.description_vi.replace(CONCEPT, "")}</span>;
  return <span className="model-meaning model-empty">Chưa có ý nghĩa</span>;
}

/** What `PUT /relations` accepts; composite keys keep their `columns`/`ref_columns`. */
const toInput = (relation: Relation): RelationInput => ({
  table: relation.table, column: relation.column, ref_table: relation.ref_table, ref_column: relation.ref_column, origin: relation.origin,
  ...(relation.columns ? { columns: relation.columns, ref_columns: relation.ref_columns } : {}),
});
const ends = (relation: Relation) => relation.columns
  ? `${relation.table}.(${relation.columns.join(", ")}) → ${relation.ref_table}.(${(relation.ref_columns ?? []).join(", ")})`
  : `${relation.table}.${relation.column} → ${relation.ref_table}.${relation.ref_column}`;
const cardinalityLabel = (relation: Relation) => CARDINALITY[relation.cardinality]?.label ?? relation.cardinality;

type Pair = { table: string; column: string; ref_table: string; ref_column: string };

function RelationDialog({ schema, relations, initial, editing, onSave, onCancel }: {
  schema: WorkspaceSchema; relations: Relation[]; initial: Pair; editing?: Relation; onSave: (pair: Pair) => Promise<void>; onCancel: () => void;
}) {
  const [pair, setPair] = useState(initial);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const columnsOf = (table: string) => schema.tables.find((item) => item.name === table)?.columns ?? [];
  const pickTable = (side: "table" | "ref_table", value: string) => {
    const column = columnsOf(value)[0]?.name ?? "";
    setPair((current) => side === "table" ? { ...current, table: value, column } : { ...current, ref_table: value, ref_column: column });
  };
  const existing = relations.find((relation) => !relation.columns && relation.table === pair.table && relation.column === pair.column && relation.ref_table === pair.ref_table && relation.ref_column === pair.ref_column);
  const submit = async () => {
    setBusy(true); setError("");
    try { await onSave(pair); }
    catch (caught) { setError(caught instanceof ApiError ? caught.detail : "Không thể lưu quan hệ"); setBusy(false); }
  };
  const tables = schema.tables.map((table) => <option key={table.name} value={table.name}>{table.name}</option>);
  const options = (table: string) => columnsOf(table).map((column) => <option key={column.name} value={column.name}>{column.name}</option>);
  return <div className="dialog-backdrop"><section className="create-dialog model-dialog" role="dialog" aria-modal="true" aria-labelledby="relation-dialog-title">
    <header><h2 id="relation-dialog-title">{editing ? "Sửa quan hệ" : "Tạo quan hệ"}</h2></header>
    <div className="model-dialog-grid">
      <label>Từ bảng<select value={pair.table} onChange={(event) => pickTable("table", event.target.value)}>{tables}</select></label>
      <label>Cột<select aria-label="Cột nguồn" value={pair.column} onChange={(event) => setPair({ ...pair, column: event.target.value })}>{options(pair.table)}</select></label>
      <label>Đến bảng<select value={pair.ref_table} onChange={(event) => pickTable("ref_table", event.target.value)}>{tables}</select></label>
      <label>Cột<select aria-label="Cột đích" value={pair.ref_column} onChange={(event) => setPair({ ...pair, ref_column: event.target.value })}>{options(pair.ref_table)}</select></label>
    </div>
    <p className="model-dialog-note">{existing ? `Bội số: ${cardinalityLabel(existing)}` : NEW_NOTE}</p>
    {error && <p className="field-error" role="alert">{error}</p>}
    <div className="model-dialog-actions">
      <button type="button" onClick={onCancel}>Hủy</button>
      <button type="button" className="primary" disabled={busy || !pair.table || !pair.column || !pair.ref_table || !pair.ref_column} onClick={() => void submit()}>Lưu</button>
    </div>
  </section></div>;
}

function DetectDialog({ proposals, onAdd, onCancel }: { proposals: Relation[]; onAdd: (chosen: Relation[]) => Promise<void>; onCancel: () => void }) {
  const [chosen, setChosen] = useState(() => new Set(proposals.map(relationKey)));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toggle = (key: string) => setChosen((current) => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; });
  const submit = async () => {
    setBusy(true); setError("");
    try { await onAdd(proposals.filter((proposal) => chosen.has(relationKey(proposal)))); }
    catch (caught) { setError(caught instanceof ApiError ? caught.detail : "Không thể lưu quan hệ"); setBusy(false); }
  };
  return <div className="dialog-backdrop"><section className="create-dialog model-dialog" role="dialog" aria-modal="true" aria-labelledby="detect-dialog-title">
    <header><h2 id="detect-dialog-title">Phát hiện quan hệ tự động</h2></header>
    {proposals.length === 0 ? <p>Không tìm thấy quan hệ mới</p> : <ul className="model-proposals">
      {proposals.map((proposal) => { const key = relationKey(proposal); return <li key={key}><label>
        <input type="checkbox" checked={chosen.has(key)} onChange={() => toggle(key)} />
        <span className="model-mono">{ends(proposal)}</span><span className="model-sym">{CARDINALITY[proposal.cardinality]?.symbol} {CARDINALITY[proposal.cardinality]?.word}</span>
      </label></li>; })}
    </ul>}
    {error && <p className="field-error" role="alert">{error}</p>}
    <div className="model-dialog-actions">
      <button type="button" onClick={onCancel}>{proposals.length === 0 ? "Đóng" : "Hủy"}</button>
      {proposals.length > 0 && <button type="button" className="primary" disabled={busy || chosen.size === 0} onClick={() => void submit()}>Thêm các quan hệ đã chọn</button>}
    </div>
  </section></div>;
}

function TableDetail({ table, relations, wid, sid, onSelect, onViewData }: {
  table: TableSchema; relations: Relation[]; wid: string; sid?: string; onSelect: (selection: Selection) => void; onViewData: (name: string) => void;
}) {
  const own = relations.filter((relation) => relation.table === table.name || relation.ref_table === table.name);
  const described = (table.source === "workspace" || table.source === "ai") && table.description_vi;
  const catalog = routeHref(sid ? { kind: "session", wid, sid, screen: "catalog" } : { kind: "workspace", wid, screen: "catalog" });
  return <Card title={<span className="model-mono">{table.name}</span>} subtitle={`${formatNumber(table.row_count)} dòng × ${table.columns.length} cột`}>
    <p className={described ? "model-desc" : "model-desc model-empty"}>{described ? table.description_vi : "Chưa có mô tả"}</p>
    <ul className="model-columns">{table.columns.map((column) => <li key={column.name}>
      <div className="model-column-head">
        {table.primary_key.includes(column.name) && <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa chính" />}
        <KindIcon kind={column.kind} /><span className="model-mono model-column-name" title={column.name}>{column.name}</span><span className="model-type" title={column.duckdb_type}>{column.duckdb_type}</span>
      </div>
      <Meaning column={column} />
    </li>)}</ul>
    {own.length > 0 && <section className="model-relations"><h3>Quan hệ</h3><ul>
      {own.map((relation) => <li key={relationKey(relation)}><button type="button" className="model-link model-mono" title={ends(relation)} onClick={() => onSelect({ kind: "relation", key: relationKey(relation) })}>{ends(relation)}</button><span className="model-relation-sym">{CARDINALITY[relation.cardinality]?.symbol}</span></li>)}
    </ul></section>}
    <div className="model-actions">
      <button type="button" className="primary" onClick={() => onViewData(table.name)}><Table2 size={14} strokeWidth={1.75} aria-hidden />Xem dữ liệu</button>
      <a className="model-secondary" href={catalog}><BookOpen size={14} strokeWidth={1.75} aria-hidden />Sửa ý nghĩa</a>
    </div>
  </Card>;
}

function RelationDetail({ relation, canEdit, onEdit, onDelete }: { relation: Relation; canEdit: boolean; onEdit: (relation: Relation) => void; onDelete: (relation: Relation) => void }) {
  return <Card title="Quan hệ" subtitle={<span className="model-mono">{ends(relation)}</span>}>
    <dl className="model-facts">
      <dt>Bội số</dt><dd>{cardinalityLabel(relation)}</dd>
      <dt>Nguồn</dt><dd>{relation.origin === "user" ? "Người dùng" : "Tự động"}</dd>
    </dl>
    {canEdit && <div className="model-actions">
      {!relation.columns && <button type="button" onClick={() => onEdit(relation)}><Pencil size={14} strokeWidth={1.75} aria-hidden />Sửa</button>}
      <button type="button" onClick={() => onDelete(relation)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button>
    </div>}
  </Card>;
}

function RelationList({ relations, selectedKey, canEdit, onSelect, onEdit, onDelete }: {
  relations: Relation[]; selectedKey: string | null; canEdit: boolean; onSelect: (key: string) => void; onEdit: (relation: Relation) => void; onDelete: (relation: Relation) => void;
}) {
  const [menu, setMenu] = useState<string | null>(null);
  if (relations.length === 0) return <p className="model-empty-list">Chưa có quan hệ nào. Bấm “Phát hiện quan hệ tự động” hoặc “Thêm quan hệ”.</p>;
  const sorted = [...relations].sort((a, b) => a.table.localeCompare(b.table) || a.column.localeCompare(b.column));
  return <table className="relation-table">
    <thead><tr><th>Từ bảng</th><th>Cột</th><th>Bội số</th><th>Đến bảng</th><th>Cột</th><th>Nguồn</th>{canEdit && <th><span className="sr-only">Thao tác</span></th>}</tr></thead>
    <tbody>{sorted.map((relation) => {
      const key = relationKey(relation); const info = CARDINALITY[relation.cardinality];
      return <tr key={key} className={key === selectedKey ? "selected" : undefined} onClick={() => onSelect(key)}>
        <td className="model-mono">{relation.table}</td>
        <td className="model-mono">{relation.columns ? relation.columns.join(", ") : relation.column}</td>
        <td><span className="model-sym">{info?.symbol}</span> {info?.word}</td>
        <td className="model-mono">{relation.ref_table}</td>
        <td className="model-mono">{relation.ref_columns ? relation.ref_columns.join(", ") : relation.ref_column}</td>
        <td>{relation.origin === "user" ? "Người dùng" : "Tự động"}</td>
        {canEdit && <td className="relation-actions" onClick={(event) => event.stopPropagation()}>
          <button type="button" className="menu-button" aria-label={`Tùy chọn quan hệ ${relation.table}.${relation.column}`} aria-expanded={menu === key} aria-haspopup="menu" onClick={() => setMenu(menu === key ? null : key)}><MoreHorizontal size={14} strokeWidth={1.75} aria-hidden /></button>
          {menu === key && <div className="relation-menu" role="menu">
            {!relation.columns && <button type="button" role="menuitem" onClick={() => { setMenu(null); onEdit(relation); }}>Sửa</button>}
            <button type="button" role="menuitem" onClick={() => { setMenu(null); onDelete(relation); }}>Xóa</button>
          </div>}
        </td>}
      </tr>;
    })}</tbody>
  </table>;
}

export function ModelScreen({ wid, sid, schema, onViewData, onSchemaReload }: {
  wid: string; sid?: string; schema: WorkspaceSchema; onViewData: (table: string) => void; onSchemaReload?: () => Promise<void> | void;
}) {
  const canEdit = !schema.readonly;
  const [relations, setRelations] = useState<Relation[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [saved, setSaved] = useState<Record<string, ModelPosition>>({});
  const [tab, setTab] = useState<"diagram" | "list">("diagram");
  const [selection, setSelection] = useState<Selection | null | undefined>(undefined);
  const [notice, setNotice] = useState("");
  const [dialog, setDialog] = useState<{ kind: "edit"; initial: Pair; editing?: Relation } | { kind: "detect"; proposals: Relation[] } | null>(null);
  const diagram = useRef<DiagramHandle>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pending = useRef<Record<string, ModelPosition> | null>(null);

  useEffect(() => {
    let alive = true;
    void Promise.allSettled([api.relations(wid), api.modelLayout(wid)]).then(([relationResult, layoutResult]) => {
      if (!alive) return;
      setRelations(relationResult.status === "fulfilled" ? relationResult.value.relations : []);
      if (relationResult.status === "rejected") setNotice("Không tải được quan hệ");
      setSaved(layoutResult.status === "fulfilled" ? layoutResult.value.positions ?? {} : {});
      setLoaded(true);
    });
    return () => { alive = false; };
  }, [wid]);

  const positions = useMemo(() => autoLayout(schema.tables, relations, saved), [schema.tables, relations, saved]);

  const flush = useCallback(() => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    const next = pending.current; pending.current = null;
    if (!next) return;
    api.saveModelLayout(wid, { positions: next }).catch(() => setNotice("Không lưu được vị trí"));
  }, [wid]);
  const scheduleSave = (next: Record<string, ModelPosition>) => {
    pending.current = next;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(flush, SAVE_DELAY_MS);
  };
  useEffect(() => () => flush(), [flush]);

  const move = (table: string, position: ModelPosition) => {
    const next = { ...positions, [table]: position };
    setSaved(next); scheduleSave(next);
  };
  const arrange = () => {
    const next = autoLayout(schema.tables, relations);
    setSaved(next); scheduleSave(next); flush();
  };

  const commit = async (list: RelationInput[]) => {
    await api.saveRelations(wid, list);
    const fresh = await api.relations(wid);
    setRelations(fresh.relations);
    await onSchemaReload?.();
  };
  const saveRelation = async (pair: Pair, editing?: Relation) => {
    const editedKey = editing ? relationKey(editing) : null;
    const entry: RelationInput = { ...pair, origin: "user" };
    const list = relations.map((relation) => relationKey(relation) === editedKey ? entry : toInput(relation));
    await commit(editedKey ? list : [...list, entry]);
    setDialog(null);
  };
  const addProposals = async (chosen: Relation[]) => {
    await commit([...relations.map(toInput), ...chosen.map(toInput)]);
    setDialog(null);
  };
  const remove = async (relation: Relation) => {
    if (!window.confirm(`Xóa quan hệ ${ends(relation)}?`)) return;
    const key = relationKey(relation);
    try { await commit(relations.filter((item) => relationKey(item) !== key).map(toInput)); setSelection(null); setNotice(""); }
    catch (caught) { setNotice(caught instanceof ApiError ? caught.detail : "Không thể xóa quan hệ"); }
  };
  const detect = async () => {
    setNotice("");
    try { setDialog({ kind: "detect", proposals: (await api.detectRelations(wid)).proposals }); }
    catch (caught) { setNotice(caught instanceof ApiError ? caught.detail : "Không thể phát hiện quan hệ"); }
  };
  const openNew = (connection?: Connection) => {
    const first = schema.tables[0]; const second = schema.tables[1] ?? first;
    setDialog({ kind: "edit", initial: connection ?? { table: first?.name ?? "", column: first?.columns[0]?.name ?? "", ref_table: second?.name ?? "", ref_column: second?.columns[0]?.name ?? "" } });
  };
  const openEdit = (relation: Relation) => setDialog({ kind: "edit", editing: relation, initial: { table: relation.table, column: relation.column, ref_table: relation.ref_table, ref_column: relation.ref_column } });

  const fallback = orderTables(schema.tables, relations)[0];
  const effective: Selection | null = selection === undefined ? (fallback ? { kind: "table", name: fallback.name } : null) : selection;
  const selectedTable = effective?.kind === "table" ? schema.tables.find((item) => item.name === effective.name) : undefined;
  const selectedRelation = effective?.kind === "relation" ? relations.find((item) => relationKey(item) === effective.key) : undefined;
  const hasPane = !!(selectedTable || selectedRelation);
  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const target = event.target as HTMLElement;
    if (event.key !== "Delete" || !canEdit || !selectedRelation || ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
    void remove(selectedRelation);
  };

  return <div className="model-screen" onKeyDown={onKeyDown}>
    <div className="model-toolbar">
      <div className="data-tabs model-tabs" role="tablist" aria-label="Chế độ xem">
        <button type="button" role="tab" aria-selected={tab === "diagram"} className={tab === "diagram" ? "active" : ""} onClick={() => setTab("diagram")}>Sơ đồ</button>
        <button type="button" role="tab" aria-selected={tab === "list"} className={tab === "list" ? "active" : ""} onClick={() => setTab("list")}>Danh sách quan hệ</button>
      </div>
      <div className="model-tools">
        {canEdit && <button type="button" onClick={() => void detect()}><ScanSearch size={14} strokeWidth={1.75} aria-hidden />Phát hiện quan hệ tự động</button>}
        {canEdit && <button type="button" onClick={() => openNew()}><Plus size={14} strokeWidth={1.75} aria-hidden />Thêm quan hệ</button>}
        <button type="button" onClick={arrange}><LayoutGrid size={14} strokeWidth={1.75} aria-hidden />Sắp xếp lại</button>
        <button type="button" onClick={() => { setTab("diagram"); diagram.current?.fit(); }}><Maximize2 size={14} strokeWidth={1.75} aria-hidden />Vừa khung</button>
      </div>
    </div>
    {notice && <p className="model-notice" role="status">{notice}</p>}
    <div className={hasPane ? "model-layout with-pane" : "model-layout"}>
      <div className="model-main" role="tabpanel">
        {!loaded ? <p className="model-empty-list">Đang tải quan hệ…</p> : tab === "diagram"
          ? <RelationDiagram ref={diagram} tables={schema.tables} relations={relations} positions={positions} selection={effective} canEdit={canEdit}
            onSelect={setSelection} onMove={move} onEditRelation={openEdit} onConnect={openNew} />
          : <RelationList relations={relations} selectedKey={effective?.kind === "relation" ? effective.key : null} canEdit={canEdit}
            onSelect={(key) => setSelection({ kind: "relation", key })} onEdit={openEdit} onDelete={(relation) => void remove(relation)} />}
      </div>
      {hasPane && <aside className="model-detail" aria-label="Thuộc tính">
        {selectedRelation ? <RelationDetail relation={selectedRelation} canEdit={canEdit} onEdit={openEdit} onDelete={(relation) => void remove(relation)} />
          : selectedTable && <TableDetail table={selectedTable} relations={relations} wid={wid} sid={sid} onSelect={setSelection} onViewData={onViewData} />}
      </aside>}
    </div>
    {dialog?.kind === "edit" && <RelationDialog schema={schema} relations={relations} initial={dialog.initial} editing={dialog.editing} onSave={(pair) => saveRelation(pair, dialog.editing)} onCancel={() => setDialog(null)} />}
    {dialog?.kind === "detect" && <DetectDialog proposals={dialog.proposals} onAdd={addProposals} onCancel={() => setDialog(null)} />}
  </div>;
}
