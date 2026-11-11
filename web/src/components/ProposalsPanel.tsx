import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Loader2, RefreshCw, Sparkles, X } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { Proposals, WorkspaceSchema } from "../api/types";

function ageLabel(value: string) {
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return value;
  const minutes = Math.max(0, Math.floor((Date.now() - time) / 60_000));
  if (minutes < 60) return `${minutes} phút trước`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} giờ trước`;
  return new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(time));
}

function defaultSelection(value: Proposals) {
  return {
    tables: new Set(value.tables.map((item) => item.table)),
    columns: new Set(value.columns.map((item) => `${item.table}.${item.column}`)),
    conventions: new Set<number>(),
  };
}

function GroupActions({ onAll, onNone }: { onAll: () => void; onNone: () => void }) {
  return <span className="proposal-bulk"><button type="button" onClick={onAll}>Chọn tất cả</button><button type="button" onClick={onNone}>Bỏ chọn tất cả</button></span>;
}

export function ProposalsPanel({ wid, schema, onSchemaReload, modelId }: { wid: string; schema: WorkspaceSchema; onSchemaReload?: () => Promise<void> | void; modelId?: string }) {
  const [data, setData] = useState<Proposals | null>(null);
  const [selection, setSelection] = useState(() => defaultSelection({ created_at: "", model_id: "", tables: [], columns: [], conventions: [] }));
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const show = useCallback((value: Proposals | null) => { setData(value); if (value) setSelection(defaultSelection(value)); }, []);
  const readonly = schema.readonly;
  useEffect(() => {
    if (readonly) return;
    let active = true;
    void api.proposals(wid).then((value) => { if (active) show(value); }).catch((caught) => { if (active && !(caught instanceof ApiError && caught.status === 404)) setError(caught instanceof ApiError ? caught.detail : "Không thể kết nối máy chủ"); });
    return () => { active = false; };
  }, [readonly, show, wid]);
  if (readonly) return null;
  const fail = (caught: unknown) => setError(caught instanceof ApiError ? caught.detail : "Không thể kết nối máy chủ");
  const infer = async () => { setBusy(true); setError(""); try { show(await api.inferWorkspace(wid, modelId)); } catch (caught) { fail(caught); } finally { setBusy(false); } };
  const finish = async () => { show(null); await onSchemaReload?.(); };
  const apply = async () => {
    setBusy(true); setError("");
    try { await api.applyProposals(wid, { tables: [...selection.tables], columns: [...selection.columns], conventions: [...selection.conventions].sort((a, b) => a - b) }); await finish(); }
    catch (caught) { fail(caught); } finally { setBusy(false); }
  };
  const discard = async () => { setBusy(true); setError(""); try { await api.discardProposals(wid); await finish(); } catch (caught) { fail(caught); } finally { setBusy(false); } };
  const count = selection.tables.size + selection.columns.size + selection.conventions.size;
  const toggle = <T,>(key: "tables" | "columns" | "conventions", value: T) => setSelection((current) => {
    const next = new Set(current[key] as Set<T>); if (next.has(value)) next.delete(value); else next.add(value);
    return { ...current, [key]: next };
  });
  const setGroup = (key: "tables" | "columns" | "conventions", values: Array<string | number>, on: boolean) => setSelection((current) => {
    const next = new Set(current[key] as Set<string | number>); values.forEach((value) => { if (on) next.add(value); else next.delete(value); });
    return { ...current, [key]: next };
  });
  const errorBox = error && <div className="notice error">{error}</div>;
  const loading = busy && <p className="muted proposal-busy"><Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden />Đang để AI đọc dữ liệu…</p>;
  if (!data) {
    return <section className="proposals-compact"><div><Sparkles size={16} strokeWidth={1.75} aria-hidden /><span>AI có thể đọc dữ liệu và đề xuất mô tả cho các cột</span>
      <button type="button" disabled={busy} onClick={() => void infer()}>Đề xuất bằng AI</button></div>{loading}{errorBox}</section>;
  }
  const empty = !data.tables.length && !data.columns.length && !data.conventions.length;
  const tableNames = [...new Set(data.columns.map((item) => item.table))];
  const currentDescription = (table: string, column: string) => schema.tables.find((item) => item.name === table)?.columns.find((item) => item.name === column)?.description_vi ?? "";
  return <section className="proposals-panel">
    <header><span className="proposal-label">ĐỀ XUẤT CỦA AI</span><span className="muted">{data.model_id} · {ageLabel(data.created_at)}</span></header>
    {empty ? <p>AI không có đề xuất mới: các trường đã được duyệt hoặc tự sửa</p> : <>
      {data.tables.length > 0 && <div className="proposal-group"><h4>Mô tả bảng<GroupActions onAll={() => setGroup("tables", data.tables.map((item) => item.table), true)} onNone={() => setGroup("tables", data.tables.map((item) => item.table), false)} /></h4>
        {data.tables.map((item) => <label className="proposal-row" key={item.table}><input type="checkbox" aria-label={`Chọn bảng ${item.table}`} checked={selection.tables.has(item.table)} onChange={() => toggle("tables", item.table)} /><code>{item.table}</code><span>{item.description_vi}</span></label>)}</div>}
      {tableNames.map((table) => { const items = data.columns.filter((item) => item.table === table); const keys = items.map((item) => `${item.table}.${item.column}`);
        return <div className="proposal-group" key={table}><h4>Mô tả cột · <code>{table}</code><GroupActions onAll={() => setGroup("columns", keys, true)} onNone={() => setGroup("columns", keys, false)} /></h4>
          {items.map((item) => { const key = `${item.table}.${item.column}`; const current = currentDescription(item.table, item.column);
            return <label className="proposal-row" key={key}><input type="checkbox" aria-label={`Chọn cột ${key}`} checked={selection.columns.has(key)} onChange={() => toggle("columns", key)} /><code>{item.column}</code>
              {current && <><s className="muted">{current}</s><ArrowRight size={14} strokeWidth={1.75} aria-hidden /></>}<span>{item.description_vi}</span>{item.concept && <span className="proposal-pill">{item.concept}</span>}</label>; })}</div>; })}
      {data.conventions.length > 0 && <div className="proposal-group"><h4>Quy tắc nghiệp vụ<GroupActions onAll={() => setGroup("conventions", data.conventions.map((_, index) => index), true)} onNone={() => setGroup("conventions", data.conventions.map((_, index) => index), false)} /></h4>
        {data.conventions.map((item, index) => <label className="proposal-row proposal-rule" key={index}><input type="checkbox" aria-label={`Chọn quy tắc ${index + 1}`} checked={selection.conventions.has(index)} onChange={() => toggle("conventions", index)} /><span>{item.text}<small className="muted">Vì: {item.reason}</small></span></label>)}</div>}
    </>}
    {loading}{errorBox}
    <footer>{!empty && <button type="button" className="primary" disabled={busy || count === 0} onClick={() => void apply()}>{`Áp dụng mục đã chọn (${count})`}</button>}
      <button type="button" disabled={busy} onClick={() => void infer()}><RefreshCw size={14} strokeWidth={1.75} aria-hidden />Đề xuất lại</button>
      <button type="button" className="ghost" disabled={busy} onClick={() => void discard()}><X size={14} strokeWidth={1.75} aria-hidden />Bỏ đề xuất</button></footer>
  </section>;
}
