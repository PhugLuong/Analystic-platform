import { useEffect, useRef, useState } from "react";
import { History, MoreHorizontal, Pencil, SquarePen, Trash2 } from "lucide-react";

import { api } from "../api/client";
import type { SessionSummary } from "../api/types";
import { routeHref, type Screen } from "../routing";

export const SEARCH_THRESHOLD = 8;

function sessionHref(wid: string, sid: string, screen: Screen = "data") {
  return routeHref({ kind: "session", wid, sid, screen });
}

function navigate(href: string) { window.location.hash = href; }

function updatedLabel(value: string) {
  const elapsed = Date.now() - new Date(value).getTime();
  const minutes = Math.max(0, Math.floor(elapsed / 60_000));
  if (minutes < 60) return `${minutes} phút trước`;
  return new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(value));
}

function newestFirst(items: SessionSummary[]) {
  return [...items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
}

export function ChatSessions({ wid, sid, screen, sessions: initial }: { wid: string; sid: string; screen?: Screen; sessions: SessionSummary[] }) {
  const [sessions, setSessions] = useState(initial);
  const [open, setOpen] = useState(false);
  const [menuId, setMenuId] = useState("");
  const [editingId, setEditingId] = useState("");
  const [title, setTitle] = useState("");
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const current = sessions.find((session) => session.id === sid);

  useEffect(() => { setSessions(initial); }, [initial]);

  useEffect(() => {
    if (!open) return;
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || editingId) return;
      if (menuId) setMenuId(""); else setOpen(false);
    };
    const outside = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) { setOpen(false); setMenuId(""); setEditingId(""); }
    };
    document.addEventListener("keydown", key); document.addEventListener("mousedown", outside);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("mousedown", outside); };
  }, [open, editingId, menuId]);

  const create = async () => {
    setError("");
    try {
      const created = await api.createSession(wid);
      setOpen(false);
      navigate(sessionHref(wid, created.session_id, screen));
    } catch { setError("Không tạo được đoạn chat mới."); }
  };
  const choose = (id: string) => {
    setOpen(false); setMenuId("");
    navigate(sessionHref(wid, id, screen));
  };
  const startRename = (session: SessionSummary) => { setMenuId(""); setTitle(session.title); setEditingId(session.id); setError(""); };
  const saveRename = async (id: string) => {
    const value = title.trim();
    if (!value) return;
    try {
      const updated = await api.renameSession(id, value);
      setSessions((items) => items.map((item) => item.id === updated.id ? updated : item));
      setEditingId("");
    } catch { setError("Không đổi được tên đoạn chat."); }
  };
  const remove = async (session: SessionSummary) => {
    setMenuId("");
    if (!window.confirm(`Xóa đoạn chat “${session.title}”?`)) return;
    try {
      await api.deleteSession(session.id);
      const remaining = newestFirst(sessions.filter((item) => item.id !== session.id));
      setSessions(remaining);
      if (session.id !== sid) return;
      if (remaining[0]) { setOpen(false); navigate(sessionHref(wid, remaining[0].id, screen)); }
      else await create();
    } catch { setError("Không xóa được đoạn chat."); }
  };

  const ordered = newestFirst(sessions);
  const needle = query.trim().toLowerCase();
  const shown = needle ? ordered.filter((session) => session.title.toLowerCase().includes(needle)) : ordered;

  return <div className="chat-sessions" ref={root}>
    <div className="chat-sessions-bar header-band">
      <strong className="chat-sessions-title" title={current?.title}>{current?.title ?? "Đoạn chat mới"}</strong>
      <button type="button" className="chat-sessions-button" aria-label="Lịch sử chat" title="Lịch sử chat" aria-expanded={open} onClick={() => { setOpen((value) => !value); setMenuId(""); setEditingId(""); }}>
        <History size={16} strokeWidth={1.75} aria-hidden /><span className="btn-label">Lịch sử chat</span>
      </button>
      <button type="button" className="chat-sessions-button chat-sessions-new" aria-label="Đoạn chat mới" title="Đoạn chat mới" onClick={() => void create()}>
        <SquarePen size={16} strokeWidth={1.75} aria-hidden /><span className="btn-label">Đoạn chat mới</span>
      </button>
    </div>
    {error && <p className="field-error chat-sessions-error" role="alert">{error}</p>}
    {open && <div className="chat-history" role="region" aria-label="Lịch sử chat">
      {sessions.length > SEARCH_THRESHOLD && <input className="chat-history-search" type="search" aria-label="Tìm đoạn chat" placeholder="Tìm đoạn chat…" value={query} onChange={(event) => setQuery(event.target.value)} />}
      <ul className="chat-history-list">{shown.map((session) => <li key={session.id} className={`chat-history-row${session.id === sid ? " active" : ""}`}>
        {editingId === session.id
          ? <input className="chat-history-rename" aria-label="Tên đoạn chat" value={title} maxLength={80} autoFocus onChange={(event) => setTitle(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") { event.preventDefault(); void saveRename(session.id); }
              else if (event.key === "Escape") { event.preventDefault(); setEditingId(""); }
            }} />
          : <button type="button" className="chat-history-item" onClick={() => choose(session.id)}>
            <strong>{session.title}</strong><small>{session.result_count} kết quả · {updatedLabel(session.updated_at)}</small>
          </button>}
        {editingId !== session.id && <div className="chat-history-more">
          <button type="button" className="icon-button" aria-label={`Tùy chọn: ${session.title}`} title="Tùy chọn" aria-haspopup="menu" aria-expanded={menuId === session.id} onClick={() => setMenuId(menuId === session.id ? "" : session.id)}><MoreHorizontal size={16} strokeWidth={1.75} /></button>
          {menuId === session.id && <div className="chat-history-menu" role="menu">
            <button type="button" role="menuitem" onClick={() => startRename(session)}><Pencil size={14} strokeWidth={1.75} aria-hidden />Đổi tên</button>
            <button type="button" role="menuitem" className="danger-button" onClick={() => void remove(session)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button>
          </div>}
        </div>}
      </li>)}</ul>
      {shown.length === 0 && <p className="muted chat-history-empty">Không có đoạn chat nào.</p>}
    </div>}
  </div>;
}
