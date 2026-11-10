import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";

import type { WorkspaceSchema } from "../api/types";

export function NotesEditor({ wid, schema, onSchemaReload }: { wid: string; schema: WorkspaceSchema; onSchemaReload?: () => Promise<void> | void }) {
  const table = schema.tables[0];
  const initialColumns = useMemo(() => Object.fromEntries(table.columns.map((column) => [column.name, column.description_vi ?? ""])), [table.columns]);
  const [tableDescription, setTableDescription] = useState(table.description_vi); const [columns, setColumns] = useState(initialColumns);
  const [rules, setRules] = useState(schema.conventions_vi); const [rulesChanged, setRulesChanged] = useState(false);
  const [error, setError] = useState(""); const [saved, setSaved] = useState(false);
  useEffect(() => { setTableDescription(table.description_vi); setColumns(initialColumns); setRules(schema.conventions_vi); setRulesChanged(false); }, [initialColumns, schema.conventions_vi, table.description_vi]);
  if (schema.readonly) return <section className="notes-editor"><p>Workspace mẫu — không sửa được</p><h3>{table.name}</h3><p>{table.description_vi}</p>{table.columns.map((column) => <p key={column.name}><code>{column.name}</code> — {column.description_vi}</p>)}</section>;
  const addRule = () => { if (rules.length >= 30) { setError("Tối đa 30 quy tắc"); return; } setRules([...rules, ""]); setRulesChanged(true); };
  const save = async () => {
    const changedColumns = Object.fromEntries(Object.entries(columns).filter(([key, value]) => value !== initialColumns[key]));
    const tableChange: { description_vi?: string; columns?: Record<string, string> } = {};
    if (tableDescription !== table.description_vi) tableChange.description_vi = tableDescription;
    if (Object.keys(changedColumns).length) tableChange.columns = changedColumns;
    const body: { tables?: Record<string, typeof tableChange>; conventions_vi?: string[] } = {};
    if (Object.keys(tableChange).length) body.tables = { [table.name]: tableChange };
    if (rulesChanged) body.conventions_vi = rules.filter((rule) => rule.trim()).map((rule) => rule.trim());
    try { const response = await fetch(`/api/workspaces/${encodeURIComponent(wid)}/notes`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); if (!response.ok) throw new Error((await response.json() as { detail?: string }).detail); await onSchemaReload?.(); setSaved(true); setError(""); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể lưu"); }
  };
  return <section className="notes-editor"><label>Mô tả bảng<textarea value={tableDescription} maxLength={500} onChange={(event) => setTableDescription(event.target.value)} /></label>
    <h3>Mô tả cột</h3>{table.columns.map((column) => <label key={column.name}>{column.name}{schema.edited.columns.includes(`${table.name}.${column.name}`) && <span className="edited">đã sửa</span>}<input aria-label={`Mô tả cột ${column.name}`} value={columns[column.name]} onChange={(event) => setColumns((value) => ({ ...value, [column.name]: event.target.value }))} /></label>)}
    <h3>Quy tắc nghiệp vụ</h3>{rules.map((rule, index) => { const label = `Xóa quy tắc ${index + 1}`; return <div className="rule-row" key={index}><input aria-label={`Quy tắc ${index + 1}`} maxLength={300} value={rule} onChange={(event) => { const next = [...rules]; next[index] = event.target.value; setRules(next); setRulesChanged(true); }} /><button className="icon-button danger-button" aria-label={label} title={label} onClick={() => { setRules(rules.filter((_, item) => item !== index)); setRulesChanged(true); }}><X size={14} strokeWidth={1.75} /></button></div>; })}
    <button type="button" onClick={addRule}>Thêm quy tắc</button><p className="muted">Ví dụ: Doanh thu chỉ tính đơn có trạng thái 'Đã giao'</p>
    {error && <p className="field-error">{error}</p>}{saved && <p className="success">Đã lưu</p>}<button type="button" className="primary" onClick={() => void save()}>Lưu</button>
  </section>;
}
