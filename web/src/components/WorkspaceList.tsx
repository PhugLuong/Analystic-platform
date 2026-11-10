import { useCallback, useEffect, useState } from "react";
import { MoreHorizontal, Pencil, Plus, Trash2 } from "lucide-react";

import { api, ApiError } from "../api/client";
import type { WorkspaceSummary } from "../api/types";
import { formatNumber } from "../format";

const rowLabel = (value: number) => value >= 1_000_000
  ? `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(value / 1_000_000)} triệu`
  : formatNumber(value);

export function WorkspaceList() {
  const [items, setItems] = useState<WorkspaceSummary[]>([]);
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
      const response = await fetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      if (!response.ok) throw new ApiError(response.status, (await response.json() as { detail?: string }).detail ?? "Không thể đổi tên");
      setItems((values) => values.map((value) => value.id === item.id ? { ...value, name } : value)); setEditing(""); setMenu("");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể đổi tên"); }
  };
  const remove = async (item: WorkspaceSummary) => {
    if (!window.confirm(`Xóa workspace “${item.name}” gồm ${item.table_count} bảng?`)) return;
    try {
      const response = await fetch(`/api/workspaces/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      if (!response.ok) throw new Error("Không thể xóa workspace");
      setItems((values) => values.filter((value) => value.id !== item.id));
      sessionStorage.removeItem(`viqa.sid.${item.id}`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Không thể xóa workspace"); }
  };
  return <main className="workspace-list-page">
    <header className="welcome"><div><strong>ViSight</strong><span> · Hỏi dữ liệu – thấy câu chuyện</span></div></header>
    {error && <div className="notice error">{error}<button type="button" onClick={() => void load()}>Thử lại</button></div>}
    <section className="workspace-grid">
      <a className="workspace-card create-card" href="#/new"><strong><Plus size={16} strokeWidth={1.75} aria-hidden />Tạo workspace mới</strong><span>Tải CSV, Excel, JSON hoặc dán dữ liệu</span></a>
      {items.map((item) => <article className="workspace-card" key={item.id}>
        {editing === item.id ? <div className="inline-edit"><label>Tên workspace<input aria-label="Tên workspace" value={name} onChange={(event) => setName(event.target.value)} /></label><button type="button" onClick={() => void rename(item)}>Lưu tên</button></div> : <a href={`#/w/${encodeURIComponent(item.id)}`}><strong>{item.display_name ?? item.name}</strong></a>}
        {item.origin === "sample" ? <span className="badge">Mẫu</span> : <button className="menu-button icon-button" type="button" aria-label="Tùy chọn" title="Tùy chọn" onClick={() => setMenu(menu === item.id ? "" : item.id)}><MoreHorizontal size={16} strokeWidth={1.75} /></button>}
        {menu === item.id && <div className="card-menu"><button type="button" onClick={() => { setEditing(item.id); setName(item.name); }}><Pencil size={14} strokeWidth={1.75} aria-hidden />Đổi tên</button><button className="danger-button" type="button" onClick={() => void remove(item)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button></div>}
        <span>{item.table_count} bảng · {rowLabel(item.row_count)} dòng</span>
        {item.created_at && <span>Tạo {new Date(item.created_at).toLocaleDateString("vi-VN")}</span>}
      </article>)}
    </section>
  </main>;
}
