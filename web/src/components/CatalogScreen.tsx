import { Fragment, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { BookOpen, ChevronRight, Download, ListChecks, Pencil, Plus, Search, Trash2, Upload } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { CatalogUploadResult, Column, KnowledgeItem, KnowledgeSource, RulesUploadResult, TableSchema, WorkspaceSchema } from "../api/types";
import { Card } from "./Card";
import { KindIcon } from "./KindIcon";
import { ProposalsPanel } from "./ProposalsPanel";

type Tab = "catalog" | "rules";
const CONCEPT = /\s*\(khái niệm: ([^)]*)\)\s*$/;
const SOURCE_LABEL: Record<KnowledgeSource, string> = { workspace: "Của bạn", ai: "AI đề xuất", general: "Chung", none: "—" };

function splitMeaning(text: string): { meaning: string; concept: string } {
  const match = CONCEPT.exec(text);
  return match ? { meaning: text.slice(0, match.index), concept: match[1] } : { meaning: text, concept: "" };
}
function joinMeaning(meaning: string, concept: string): string {
  const value = meaning.trim(); const extra = concept.trim();
  return extra ? `${value} (khái niệm: ${extra})` : value;
}
function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.detail : error instanceof Error ? error.message : fallback;
}
function sourceOf(item: { source?: KnowledgeSource; description_vi?: string }): KnowledgeSource {
  return item.source ?? (item.description_vi ? "workspace" : "none");
}

function summary(schema: WorkspaceSchema): string {
  const counts: Record<KnowledgeSource, number> = { workspace: 0, ai: 0, general: 0, none: 0 };
  for (const table of schema.tables) for (const column of table.columns) counts[sourceOf(column)] += 1;
  const total = counts.workspace + counts.ai + counts.general + counts.none; const rules = schema.conventions_vi.length;
  if (counts.workspace + counts.ai > 0 || rules > 0) {
    return `Catalog của bạn: ${counts.workspace + counts.ai}/${total} trường · AI đề xuất: ${counts.ai} · tri thức chung: ${counts.general} · chưa có: ${counts.none} · ${rules} quy tắc của bạn`;
  }
  return `Chưa có tri thức riêng, đang dùng tri thức chung cho ${counts.general}/${total} trường.`;
}

function SourcePill({ source }: { source: KnowledgeSource }) {
  return <span className={`source-pill source-${source}`}>{SOURCE_LABEL[source]}</span>;
}

type Target = { table: TableSchema; column?: Column };

function CatalogRow({ target, readonly, editing, edited, onEdit, onCancel, onSaved, wid }: {
  target: Target; readonly: boolean; editing: boolean; edited: boolean; wid: string;
  onEdit: () => void; onCancel: () => void; onSaved: () => Promise<void> | void;
}) {
  const { table, column } = target; const item = column ?? table;
  const source = sourceOf(item); const description = item.description_vi ?? "";
  const general = column?.source === "general" ? column.general_vi ?? "" : "";
  const known = source === "workspace" || source === "ai";
  const parts = known ? splitMeaning(description) : { meaning: general, concept: "" };
  const label = column ? `${table.name}.${column.name}` : table.name;
  const [meaning, setMeaning] = useState(parts.meaning); const [concept, setConcept] = useState(parts.concept);
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  useEffect(() => { if (editing) { setMeaning(parts.meaning); setConcept(parts.concept); setError(""); } }, [editing]); // eslint-disable-line react-hooks/exhaustive-deps
  const editLabel = column ? `Sửa ${column.name}` : `Sửa bảng ${table.name}`;
  const save = async () => {
    const text = joinMeaning(meaning, concept); if (!text || busy) return;
    setBusy(true); setError("");
    try {
      await api.saveNotes(wid, { tables: { [table.name]: column ? { columns: { [column.name]: text } } : { description_vi: text } } });
      await onSaved();
    } catch (caught) { setError(errorText(caught, "Không thể lưu")); } finally { setBusy(false); }
  };
  const keys = (event: KeyboardEvent) => { if (event.key === "Escape") onCancel(); else if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void save(); } };
  const open = readonly ? undefined : onEdit;
  const first = column
    ? <td className="cat-field"><KindIcon kind={column.kind} /><code>{column.name.split(/(?<=_)/).map((part, index) => <Fragment key={index}>{index > 0 && <wbr />}{part}</Fragment>)}</code>{edited && <span className="edited">đã sửa</span>}</td>
    : <th className="cat-table-name" colSpan={2} scope="row"><code>{table.name}</code>{edited && <span className="edited">đã sửa</span>}</th>;
  const type = column ? <td className="cat-type">{column.duckdb_type}</td> : null;
  if (editing) {
    return <>
      <tr className={column ? "cat-row editing" : "cat-group editing"}>
        {first}{type}
        <td><input aria-label={`Ý nghĩa ${label}`} value={meaning} maxLength={500} autoFocus onChange={(event) => setMeaning(event.target.value)} onKeyDown={keys} /></td>
        <td><input aria-label={`Khái niệm ${label}`} value={concept} onChange={(event) => setConcept(event.target.value)} onKeyDown={keys} /></td>
        <td colSpan={2} className="cat-actions"><button type="button" className="primary" disabled={!meaning.trim() || busy} onClick={() => void save()}>Lưu</button><button type="button" onClick={onCancel}>Hủy</button></td>
      </tr>
      {error && <tr><td colSpan={6} className="cat-error"><p className="field-error" role="alert">{error}</p></td></tr>}
    </>;
  }
  const text = known ? <span>{parts.meaning}</span>
    : source === "general" && column ? <em className="cat-general">{general}</em>
      : <span className="cat-none">Chưa có ý nghĩa</span>;
  return <tr className={column ? "cat-row" : "cat-group"}>
    {first}{type}
    <td className="cat-clickable" onClick={open}>{text}</td>
    <td className="cat-clickable" onClick={open}>{parts.concept}</td>
    <td>{column && <SourcePill source={source} />}</td>
    {!readonly && <td className="cat-actions"><button type="button" className="icon-button" aria-label={editLabel} title={editLabel} onClick={onEdit}><Pencil size={14} strokeWidth={1.75} /></button></td>}
  </tr>;
}

function CatalogTab({ wid, schema, onSchemaReload, modelId }: { wid: string; schema: WorkspaceSchema; onSchemaReload: () => Promise<void> | void; modelId?: string }) {
  const [filter, setFilter] = useState(""); const [editing, setEditing] = useState<string | null>(null);
  const [result, setResult] = useState<CatalogUploadResult | null>(null); const [details, setDetails] = useState(false); const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const tables = schema.tables.filter((table) => !filter || table.name === filter);
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setError(""); setResult(null); setDetails(false);
    try { setResult(await api.uploadCatalog(wid, file)); await onSchemaReload(); }
    catch (caught) { setError(errorText(caught, "Không thể tải catalog lên")); }
    if (input.current) input.current.value = "";
  };
  const saved = async () => { setEditing(null); await onSchemaReload(); };
  return <div className="catalog-tab">
    <div className="catalog-toolbar">
      <select aria-label="Chọn bảng" value={filter} onChange={(event) => { setFilter(event.target.value); setEditing(null); }}>
        <option value="">Tất cả bảng</option>{schema.tables.map((table) => <option key={table.name} value={table.name}>{table.name}</option>)}
      </select>
      {!schema.readonly && <>
        <button type="button" onClick={() => input.current?.click()}><Upload size={15} strokeWidth={1.75} aria-hidden />Tải catalog lên</button>
        <input ref={input} type="file" accept=".csv,.tsv,.xlsx" hidden aria-label="Chọn file catalog" onChange={(event) => void upload(event.target.files?.[0])} />
      </>}
      <a className="catalog-link" href={`/api/workspaces/${encodeURIComponent(wid)}/catalog.csv`} download><Download size={15} strokeWidth={1.75} aria-hidden />Tải file mẫu</a>
    </div>
    {schema.readonly && <p className="muted">Workspace mẫu chỉ đọc.</p>}
    {result && <div className="notice ok" role="status">
      <span>Đã cập nhật {result.applied_tables} bảng, {result.applied_columns} trường.</span>
      {result.skipped.length > 0 && <><span>Bỏ qua {result.skipped.length} dòng</span><button type="button" onClick={() => setDetails((value) => !value)}>Xem chi tiết</button></>}
    </div>}
    {result && details && <ul className="skipped-list">{result.skipped.map((row, index) => <li key={index}>Dòng {row.row}: {row.reason}</li>)}</ul>}
    {error && <div className="notice error" role="alert">{error}</div>}
    <ProposalsPanel wid={wid} schema={schema} onSchemaReload={onSchemaReload} modelId={modelId} />
    <table className="catalog-table">
      <thead><tr><th>Trường</th><th>Kiểu</th><th>Ý nghĩa</th><th>Khái niệm</th><th>Nguồn</th>{!schema.readonly && <th><span className="sr-only">Thao tác</span></th>}</tr></thead>
      {tables.map((table) => <tbody key={table.name}>
        <CatalogRow wid={wid} target={{ table }} readonly={schema.readonly} editing={editing === table.name} edited={schema.edited.tables.includes(table.name)}
          onEdit={() => setEditing(table.name)} onCancel={() => setEditing(null)} onSaved={saved} />
        {table.columns.map((column) => { const key = `${table.name}.${column.name}`; return <CatalogRow key={key} wid={wid} target={{ table, column }} readonly={schema.readonly}
          editing={editing === key} edited={schema.edited.columns.includes(key)} onEdit={() => setEditing(key)} onCancel={() => setEditing(null)} onSaved={saved} />; })}
      </tbody>)}
    </table>
  </div>;
}

function GeneralKnowledge() {
  const [open, setOpen] = useState(false); const [query, setQuery] = useState("");
  const [items, setItems] = useState<KnowledgeItem[]>([]); const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api.searchKnowledge(query).then((value) => { if (active) { setItems(value); setError(""); } }).catch((caught) => { if (active) setError(errorText(caught, "Không tải được tri thức chung.")); });
    }, query.trim() ? 300 : 0);
    return () => { active = false; window.clearTimeout(timer); };
  }, [open, query]);
  return <section className="general-knowledge">
    <button type="button" className="general-toggle" aria-expanded={open} onClick={() => setOpen((value) => !value)}><ChevronRight className={open ? "open" : ""} size={16} strokeWidth={1.75} aria-hidden />Tri thức chung (tham khảo)</button>
    {open && <div className="general-body">
      <label className="general-search"><Search size={15} strokeWidth={1.75} aria-hidden /><input aria-label="Tìm tri thức chung" placeholder="Tìm tri thức chung…" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      {error && <p className="field-error" role="alert">{error}</p>}
      {items.map((item) => <Card key={item.id} title={item.title}>
        <p className="knowledge-body">{item.body}</p>
        {item.references && item.references.length > 0 && <ul className="knowledge-refs">{item.references.map((ref) => <li key={ref.url}><a href={ref.url} target="_blank" rel="noreferrer">{ref.title}</a></li>)}</ul>}
      </Card>)}
    </div>}
  </section>;
}

function RulesTab({ wid, schema, onSchemaReload }: { wid: string; schema: WorkspaceSchema; onSchemaReload: () => Promise<void> | void }) {
  const rules = schema.conventions_vi; const readonly = schema.readonly;
  const [editing, setEditing] = useState<number | null>(null); const [draft, setDraft] = useState(""); const [error, setError] = useState("");
  const [uploaded, setUploaded] = useState<RulesUploadResult | null>(null); const input = useRef<HTMLInputElement>(null);
  const commit = async (next: string[]) => {
    setError("");
    try { await api.saveNotes(wid, { conventions_vi: next }); setEditing(null); await onSchemaReload(); }
    catch (caught) { setError(errorText(caught, "Không thể lưu")); }
  };
  const submit = () => {
    const text = draft.trim(); if (!text) return;
    void commit(editing === rules.length ? [...rules, text] : rules.map((rule, index) => index === editing ? text : rule));
  };
  const keys = (event: KeyboardEvent) => { if (event.key === "Escape") setEditing(null); else if (event.key === "Enter") { event.preventDefault(); submit(); } };
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setError(""); setUploaded(null);
    try { setUploaded(await api.uploadRules(wid, file)); await onSchemaReload(); }
    catch (caught) { setError(errorText(caught, "Không thể tải quy tắc lên")); }
    if (input.current) input.current.value = "";
  };
  const editor = <div className="rule-edit"><input aria-label="Nội dung quy tắc" value={draft} maxLength={300} autoFocus onChange={(event) => setDraft(event.target.value)} onKeyDown={keys} />
    <button type="button" className="primary" disabled={!draft.trim()} onClick={submit}>Lưu</button><button type="button" onClick={() => setEditing(null)}>Hủy</button></div>;
  return <div className="rules-tab">
    <section>
      <h2 className="section-title">Quy tắc của bạn</h2>
      {readonly && <p className="muted">Workspace mẫu chỉ đọc.</p>}
      {!readonly && <div className="catalog-toolbar">
        <button type="button" onClick={() => { setDraft(""); setEditing(rules.length); }}><Plus size={15} strokeWidth={1.75} aria-hidden />Thêm quy tắc</button>
        <button type="button" onClick={() => input.current?.click()}><Upload size={15} strokeWidth={1.75} aria-hidden />Tải quy tắc lên</button>
        <input ref={input} type="file" accept=".txt,.md,.csv" hidden aria-label="Chọn file quy tắc" onChange={(event) => void upload(event.target.files?.[0])} />
      </div>}
      {!readonly && <p className="muted">Mỗi dòng một quy tắc, ví dụ: Doanh thu chỉ tính đơn đã giao.</p>}
      {uploaded && <div className="notice ok" role="status">Đã thêm {uploaded.added} quy tắc (tổng {uploaded.total})</div>}
      {error && <div className="notice error" role="alert">{error}</div>}
      <ul className="rule-list">
        {rules.map((rule, index) => <li key={index}>{editing === index ? editor : <>
          <span>{rule}</span>
          {!readonly && <span className="rule-actions">
            <button type="button" className="icon-button" aria-label={`Sửa quy tắc ${index + 1}`} title={`Sửa quy tắc ${index + 1}`} onClick={() => { setDraft(rule); setEditing(index); }}><Pencil size={14} strokeWidth={1.75} /></button>
            <button type="button" className="icon-button danger-button" aria-label={`Xóa quy tắc ${index + 1}`} title={`Xóa quy tắc ${index + 1}`} onClick={() => void commit(rules.filter((_, item) => item !== index))}><Trash2 size={14} strokeWidth={1.75} /></button>
          </span>}
        </>}</li>)}
        {editing === rules.length && <li>{editor}</li>}
      </ul>
    </section>
    <GeneralKnowledge />
  </div>;
}

export function CatalogScreen({ wid, schema, onSchemaReload, modelId }: { wid: string; schema: WorkspaceSchema; onSchemaReload: () => Promise<void> | void; modelId?: string }) {
  const [tab, setTab] = useState<Tab>("catalog");
  return <main className="screen-content">
    <div className="screen-intro"><p>Ý nghĩa của bảng, cột và quy tắc nghiệp vụ giúp trợ lý trả lời đúng.</p></div>
    <p className="knowledge-status">{summary(schema)}</p>
    <div className="data-tabs catalog-tabs" role="tablist" aria-label="Tri thức">
      <button type="button" role="tab" aria-selected={tab === "catalog"} className={tab === "catalog" ? "active" : ""} onClick={() => setTab("catalog")}><BookOpen size={16} strokeWidth={1.75} />Catalog</button>
      <button type="button" role="tab" aria-selected={tab === "rules"} className={tab === "rules" ? "active" : ""} onClick={() => setTab("rules")}><ListChecks size={16} strokeWidth={1.75} />Quy tắc nghiệp vụ</button>
    </div>
    {tab === "catalog" ? <CatalogTab wid={wid} schema={schema} onSchemaReload={onSchemaReload} modelId={modelId} /> : <RulesTab wid={wid} schema={schema} onSchemaReload={onSchemaReload} />}
  </main>;
}
