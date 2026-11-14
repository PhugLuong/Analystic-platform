import { useCallback, useEffect, useState } from "react";
import { Database, MoreHorizontal, Pencil, Plus, Search, Trash2 } from "lucide-react";

import { api, apiFetch, ApiError } from "../api/client";
import type { WorkspaceSummary } from "../api/types";
import { formatNumber } from "../format";

const rowLabel = (value: number) => value >= 1_000_000
  ? `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(value / 1_000_000)} triệu`
  : formatNumber(value);

const fold = (value: string) => value.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();

export function WorkspaceList() {
  const [items, setItems] = useState<WorkspaceSummary[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [menu, setMenu] = useState("");
  const [editing, setEditing] = useState("");
  const [name, setName] = useState("");
  const load = useCallback(async () => {
    try { setItems(await api.workspaces()); setError(""); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể tải danh sách workspace"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const rename = async (item: WorkspaceSummary) => {
    try {
      const response = await apiFetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      if (!response.ok) throw new ApiError(response.status, (await response.json() as { detail?: string }).detail ?? "Không thể đổi tên");
      setItems((values) => values.map((value) => value.id === item.id ? { ...value, name } : value)); setEditing(""); setMenu("");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể đổi tên"); }
  };
  const remove = async (item: WorkspaceSummary) => {
    if (!window.confirm(`Xóa workspace “${item.name}” gồm ${item.table_count} bảng?`)) return;
    try {
      const response = await apiFetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      if (!response.ok) throw new Error("Không thể xóa workspace");
      setItems((values) => values.filter((value) => value.id !== item.id));
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể xóa workspace"); }
  };
  const keyword = query.trim();
  const visible = keyword ? items.filter((item) => fold(item.display_name ?? item.name).includes(fold(keyword))) : items;
  return <main className="workspace-list-page">
    <header className="list-head">
      <div className="list-title"><h1>Workspace</h1><p>Chọn một workspace để hỏi dữ liệu, hoặc tạo workspace mới.</p></div>
      <div className="list-actions">
        <label className="search-box"><Search size={16} strokeWidth={1.75} aria-hidden /><input type="search" aria-label="Tìm workspace" placeholder="Tìm workspace…" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <a className="primary-link" href="#/new"><Plus size={16} strokeWidth={1.75} aria-hidden />Tạo workspace</a>
      </div>
    </header>
    {error && <div className="notice error">{error}<button type="button" onClick={() => void load()}>Thử lại</button></div>}
    {keyword && visible.length === 0 && <p className="muted">Không có workspace nào khớp “{keyword}”.</p>}
    <section className="workspace-grid">
      {!keyword && <a className="workspace-card create-card" href="#/new"><strong><Plus size={16} strokeWidth={1.75} aria-hidden />Tạo workspace mới</strong><span>Tải CSV, Excel, JSON hoặc dán dữ liệu</span></a>}
      {visible.map((item) => <article className="workspace-card" key={item.id}>
        <div className="card-head">
          <span className="card-icon"><Database size={18} strokeWidth={1.75} aria-hidden /></span>
          {editing === item.id ? <div className="inline-edit"><label>Tên workspace<input aria-label="Tên workspace" value={name} onChange={(event) => setName(event.target.value)} /></label><button type="button" onClick={() => void rename(item)}>Lưu tên</button></div> : <a className="card-link" href={`#/w/${encodeURIComponent(item.id)}`}><strong>{item.display_name ?? item.name}</strong></a>}
          {item.origin === "sample" ? <span className="badge">Mẫu</span> : <button className="menu-button icon-button" type="button" aria-label="Tùy chọn" title="Tùy chọn" onClick={() => setMenu(menu === item.id ? "" : item.id)}><MoreHorizontal size={16} strokeWidth={1.75} /></button>}
        </div>
        {menu === item.id && <div className="card-menu"><button type="button" onClick={() => { setEditing(item.id); setName(item.name); }}><Pencil size={14} strokeWidth={1.75} aria-hidden />Đổi tên</button><button className="danger-button" type="button" onClick={() => void remove(item)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button></div>}
        <span className="card-meta">{item.table_count} bảng · {rowLabel(item.row_count)} dòng</span>
        {item.created_at && <span className="card-meta">Tạo {new Date(item.created_at).toLocaleDateString("vi-VN")}</span>}
      </article>)}
    </section>
  </main>;
}
