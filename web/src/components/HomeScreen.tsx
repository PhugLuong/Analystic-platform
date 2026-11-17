import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowUp, Check, ChevronDown, ChevronRight, Database, MoreHorizontal, Pencil, Plus, Search, Trash2, X } from "lucide-react";

import { api, apiFetch, ApiError } from "../api/client";
import type { ModelInfo, WorkspaceSummary } from "../api/types";
import { useAppSelector } from "../store";
import { Brand } from "./Brand";
import { DataLoader } from "./DataLoader";

export const PENDING_ASK_KEY = "viqa.pending-ask";
export const LAST_WORKSPACE_KEY = "viqa.last-workspace";
const RECENT_LIMIT = 8;
const PICKER_SEARCH_MIN = 6;
// Six muted, fixed colors for the workspace icons (spec T41); picked by a hash of the name.
const ICON_COLORS = ["#7fa36b", "#6b8fc9", "#c98b6b", "#b36b8f", "#8f7fc9", "#c9b36b"];

const fold = (value: string) => value.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
const label = (item: WorkspaceSummary) => item.display_name ?? item.name;
const iconColor = (text: string) => ICON_COLORS[[...text].reduce((sum, char) => sum + char.charCodeAt(0), 0) % ICON_COLORS.length];
const pad = (value: number) => String(value).padStart(2, "0");
const dateLabel = (iso: string) => { const date = new Date(iso); return `${pad(date.getDate())}/${pad(date.getMonth() + 1)}/${date.getFullYear()}`; };
function storageGet(storage: Storage, key: string): string { try { return storage.getItem(key) ?? ""; } catch { return ""; } }
function storageSet(storage: Storage, key: string, value: string): void { try { storage.setItem(key, value); } catch { /* private mode */ } }

export function HomeScreen({ createOpen = false, onCloseCreate = () => { window.location.hash = "#/"; } }: { createOpen?: boolean; onCloseCreate?: () => void }) {
  const username = useAppSelector((state) => state.app.auth.username);
  const [items, setItems] = useState<WorkspaceSummary[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelChoice, setModelChoice] = useState(() => storageGet(localStorage, "viqa.model"));
  const [chosen, setChosen] = useState("");
  const [question, setQuestion] = useState("");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerQuery, setPickerQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [query, setQuery] = useState("");
  const [menu, setMenu] = useState("");
  const [editing, setEditing] = useState("");
  const [name, setName] = useState("");
  const picker = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try { setItems(await api.workspaces()); setError(""); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể tải danh sách workspace"); }
    finally { setLoaded(true); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void api.models().then(setModels).catch(() => setModels([])); }, []);
  useEffect(() => {
    if (!pickerOpen) return;
    const outside = (event: MouseEvent) => { if (!picker.current?.contains(event.target as Node)) setPickerOpen(false); };
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") setPickerOpen(false); };
    document.addEventListener("mousedown", outside); document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [pickerOpen]);
  useEffect(() => {
    if (!createOpen) return;
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") onCloseCreate(); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [createOpen, onCloseCreate]);

  const selectedModel = (models.find((model) => model.id === modelChoice && model.available) ?? models.find((model) => model.default && model.available) ?? models.find((model) => model.available))?.id ?? "";
  const last = storageGet(localStorage, LAST_WORKSPACE_KEY);
  const currentId = items.some((item) => item.id === chosen) ? chosen : items.some((item) => item.id === last) ? last : items[0]?.id ?? "";
  const current = items.find((item) => item.id === currentId);
  const canSend = question.trim().length > 0 && Boolean(currentId);

  const send = () => {
    if (!canSend) return;
    if (selectedModel) storageSet(localStorage, "viqa.model", selectedModel);
    storageSet(sessionStorage, PENDING_ASK_KEY, JSON.stringify({ wid: currentId, question: question.trim(), at: Date.now() }));
    window.location.hash = `#/w/${encodeURIComponent(currentId)}`;
  };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send(); }
  };
  const rename = async (item: WorkspaceSummary) => {
    try {
      const response = await apiFetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      if (!response.ok) throw new ApiError(response.status, (await response.json() as { detail?: string }).detail ?? "Không thể đổi tên");
      setItems((values) => values.map((value) => value.id === item.id ? { ...value, name } : value)); setEditing(""); setMenu("");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể đổi tên"); }
  };
  const remove = async (item: WorkspaceSummary) => {
    setMenu("");
    if (!window.confirm(`Xóa workspace “${item.name}” gồm ${item.table_count} bảng?`)) return;
    try {
      const response = await apiFetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      if (!response.ok) throw new Error("Không thể xóa workspace");
      setItems((values) => values.filter((value) => value.id !== item.id));
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể xóa workspace"); }
  };
  const openCreate = () => { setPickerOpen(false); window.location.hash = "#/new"; };

  const keyword = query.trim();
  const filtered = showAll && keyword ? items.filter((item) => fold(label(item)).includes(fold(keyword))) : items;
  const visible = showAll ? filtered : items.slice(0, RECENT_LIMIT);
  const pickerKeyword = pickerQuery.trim();
  const pickerItems = pickerKeyword ? items.filter((item) => fold(label(item)).includes(fold(pickerKeyword))) : items;

  return <main className="home-page">
    <section className="home-hero" aria-label="Hỏi dữ liệu">
      <Brand size={32} wordmark={false} />
      <h1>{username ? `Sẵn sàng khám phá dữ liệu, ${username}?` : "Sẵn sàng khám phá dữ liệu?"}</h1>
      <div className="home-ask">
        <textarea aria-label="Câu hỏi" rows={2} placeholder="Hỏi về dữ liệu của bạn, ví dụ: Doanh thu tháng này theo chi nhánh?" value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={onKeyDown} />
        <div className="home-ask-row">
          <div className="home-picker" ref={picker}>
            <button type="button" className="home-pill" aria-haspopup="menu" aria-expanded={pickerOpen} onClick={() => { setPickerOpen(!pickerOpen); setPickerQuery(""); }}>
              <Database size={14} strokeWidth={1.75} aria-hidden /><span>{current ? label(current) : "Chọn workspace"}</span><ChevronDown size={14} strokeWidth={1.75} aria-hidden />
            </button>
            {pickerOpen && <div className="home-pop" role="menu" aria-label="Chọn workspace">
              {items.length > PICKER_SEARCH_MIN && <input type="search" aria-label="Tìm trong danh sách workspace" placeholder="Tìm workspace…" value={pickerQuery} onChange={(event) => setPickerQuery(event.target.value)} />}
              <div className="home-pop-list">
                {pickerItems.map((item) => <button key={item.id} type="button" role="menuitem" className={item.id === currentId ? "selected" : undefined} onClick={() => { setChosen(item.id); setPickerOpen(false); }}><span>{label(item)}</span>{item.id === currentId && <Check size={14} strokeWidth={1.75} aria-hidden />}</button>)}
                {pickerKeyword && pickerItems.length === 0 && <p className="muted">Không có workspace nào khớp.</p>}
              </div>
              <button type="button" role="menuitem" className="home-pop-create" onClick={openCreate}><Plus size={14} strokeWidth={1.75} aria-hidden />Tạo workspace mới</button>
            </div>}
          </div>
          <div className="home-ask-right">
            <select aria-label="Mô hình" value={selectedModel} onChange={(event) => { setModelChoice(event.target.value); storageSet(localStorage, "viqa.model", event.target.value); }}>
              {models.length === 0 && <option value="">Mô hình</option>}
              {models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>{model.label}</option>)}
            </select>
            <button type="button" className="home-send" aria-label="Gửi câu hỏi" title="Gửi câu hỏi" disabled={!canSend} onClick={send}><ArrowUp size={16} strokeWidth={1.75} aria-hidden /></button>
          </div>
        </div>
      </div>
    </section>

    <section className="home-recent" aria-label="Tiếp tục làm việc">
      <header className="home-recent-head">
        <h2>Tiếp tục làm việc</h2>
        <button type="button" className="home-link" onClick={() => { setShowAll(!showAll); setQuery(""); }}>{showAll ? "Thu gọn" : "Xem tất cả"}<ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button>
      </header>
      {showAll && <label className="search-box home-search"><Search size={16} strokeWidth={1.75} aria-hidden /><input type="search" aria-label="Tìm workspace" placeholder="Tìm workspace…" value={query} onChange={(event) => setQuery(event.target.value)} /></label>}
      {error && <div className="notice error">{error}<button type="button" onClick={() => void load()}>Thử lại</button></div>}
      {!loaded && <p className="muted">Đang tải…</p>}
      {loaded && !error && items.length === 0 && <p className="muted">Chưa có workspace nào. Tạo workspace đầu tiên để bắt đầu.</p>}
      {keyword && showAll && visible.length === 0 && <p className="muted">Không có workspace nào khớp “{keyword}”.</p>}
      {loaded && <ul className="home-grid">
        {visible.map((item) => <li className="home-row" key={item.id}>
          <span className="home-row-icon" style={{ background: iconColor(item.name) }} aria-hidden />
          {editing === item.id
            ? <span className="home-edit"><input aria-label="Tên workspace" autoFocus value={name} onChange={(event) => setName(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void rename(item); else if (event.key === "Escape") { event.stopPropagation(); setEditing(""); setMenu(""); } }} /><button type="button" className="icon-button" aria-label="Lưu tên" title="Lưu tên" onClick={() => void rename(item)}><Check size={14} strokeWidth={1.75} /></button></span>
            : <a className="home-row-link" href={`#/w/${encodeURIComponent(item.id)}`}>{label(item)}</a>}
          {showAll && editing !== item.id && <span className="home-row-meta">{item.table_count} bảng{item.created_at ? ` · tạo ${dateLabel(item.created_at)}` : ""}</span>}
          {item.origin === "sample" && <span className="badge">Mẫu</span>}
          {item.origin !== "sample" && editing !== item.id && <button className="menu-button icon-button" type="button" aria-label="Tùy chọn" title="Tùy chọn" aria-expanded={menu === item.id} onClick={() => setMenu(menu === item.id ? "" : item.id)}><MoreHorizontal size={16} strokeWidth={1.75} /></button>}
          {menu === item.id && editing !== item.id && <div className="card-menu"><button type="button" onClick={() => { setEditing(item.id); setName(item.name); }}><Pencil size={14} strokeWidth={1.75} aria-hidden />Đổi tên</button><button className="danger-button" type="button" onClick={() => void remove(item)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button></div>}
        </li>)}
        {!keyword && <li className="home-row home-row-create"><button type="button" onClick={openCreate}><Plus size={16} strokeWidth={1.75} aria-hidden />Tạo workspace mới</button></li>}
      </ul>}
    </section>

    {createOpen && <div className="dialog-backdrop"><section className="create-dialog" role="dialog" aria-modal="true" aria-labelledby="create-dialog-title">
      <header><h2 id="create-dialog-title">Tạo workspace mới</h2><button type="button" className="icon-button" aria-label="Đóng" title="Đóng" onClick={onCloseCreate}><X size={16} strokeWidth={1.75} /></button></header>
      <DataLoader embedded onCancel={onCloseCreate} models={models} selectedModel={selectedModel} />
    </section></div>}
  </main>;
}
