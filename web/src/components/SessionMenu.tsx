import { useState } from "react";
import { Check, ChevronDown, Pencil, Plus, Trash2 } from "lucide-react";

import { api } from "../api/client";
import type { SessionSummary } from "../api/types";
import { routeHref, type Screen } from "../routing";

function sessionHref(wid: string, sid: string, screen: Screen = "data") {
  return routeHref({ kind: "session", wid, sid, screen });
}

function updatedLabel(value: string) {
  const elapsed = Date.now() - new Date(value).getTime();
  const minutes = Math.max(0, Math.floor(elapsed / 60_000));
  if (minutes < 60) return `${minutes} phút trước`;
  return new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(value));
}

export function SessionMenu({ wid, sid, screen, sessions: initial }: { wid: string; sid: string; screen?: Screen; sessions: SessionSummary[] }) {
  const [sessions, setSessions] = useState(initial);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState("");
  const current = sessions.find((session) => session.id === sid);

  const create = async () => {
    const created = await api.createSession(wid);
    setOpen(false);
    window.location.hash = sessionHref(wid, created.session_id, screen);
  };
  const rename = async () => {
    const value = title.trim();
    if (!current || !value) return;
    const updated = await api.renameSession(current.id, value);
    setSessions((items) => items.map((item) => item.id === updated.id ? updated : item));
    setEditing(false); setOpen(false);
  };
  const remove = async () => {
    if (!current || !window.confirm(`Xóa phiên “${current.title}”?`)) return;
    await api.deleteSession(current.id);
    const remaining = sessions.filter((session) => session.id !== current.id);
    setSessions(remaining); setOpen(false);
    if (remaining[0]) window.location.hash = sessionHref(wid, remaining[0].id, screen);
    else await create();
  };

  return <div className="session-picker">
    <button type="button" className="session-trigger" aria-label={`Phiên: ${current?.title ?? "Phiên mới"}`} title={current?.title} aria-expanded={open} onClick={() => { setOpen(!open); setEditing(false); }}>
      <span>{current?.title ?? "Phiên mới"}</span><ChevronDown size={16} strokeWidth={1.75} aria-hidden />
    </button>
    {open && <div className="session-menu">
      <div className="session-list">{sessions.map((session) => <button type="button" key={session.id} className={session.id === sid ? "active" : ""} onClick={() => { window.location.hash = sessionHref(wid, session.id, screen); setOpen(false); }}>
        <span><strong>{session.title}</strong><small>{session.result_count} kết quả · {updatedLabel(session.updated_at)}</small></span>
        {session.id === sid && <Check size={14} strokeWidth={1.75} aria-hidden />}
      </button>)}</div>
      {editing ? <div className="session-rename"><label htmlFor="session-title">Tên phiên</label><div><input id="session-title" value={title} maxLength={80} onChange={(event) => setTitle(event.target.value)} /><button type="button" className="icon-button" aria-label="Lưu tên phiên" title="Lưu tên phiên" onClick={() => void rename()}><Check size={14} strokeWidth={1.75} /></button></div></div> : <div className="session-actions">
        <button type="button" onClick={() => void create()}><Plus size={14} strokeWidth={1.75} aria-hidden />Phiên mới</button>
        <button type="button" onClick={() => { setTitle(current?.title ?? ""); setEditing(true); }}><Pencil size={14} strokeWidth={1.75} aria-hidden />Đổi tên</button>
        <button type="button" className="danger-button" onClick={() => void remove()}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa phiên</button>
      </div>}
    </div>}
  </div>;
}
