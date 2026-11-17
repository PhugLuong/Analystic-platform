import { useEffect, useRef, useState } from "react";
import { BookOpen, Database, LayoutDashboard, LogOut, Network, Plus, Users } from "lucide-react";

import { api } from "../api/client";
import { thumbnailCache } from "../chart/thumbnailCache";
import { Brand } from "./Brand";
import { routeHref, type Screen } from "../routing";
import { useAppDispatch, useAppSelector } from "../store";
import { signedOut } from "../store/appSlice";

const destinations: Array<{ screen: Screen; label: string; short: string; icon: typeof Database }> = [
  { screen: "data", label: "Nguồn dữ liệu", short: "Dữ liệu", icon: Database },
  { screen: "model", label: "Model View", short: "Model", icon: Network },
  { screen: "page", label: "Page View", short: "Page", icon: LayoutDashboard },
  { screen: "catalog", label: "Tri thức", short: "Tri thức", icon: BookOpen },
];

function UserMenu() {
  const dispatch = useAppDispatch(); const auth = useAppSelector((state) => state.app.auth); const pending = useAppSelector((state) => state.app.pendingUsers);
  const [open, setOpen] = useState(false); const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => { if (!box.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", outside); document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  if (auth.status !== "signed_in" || !auth.username) return null;
  const signOut = async () => { try { await api.logout(); } catch { /* leave anyway */ } thumbnailCache.clear(); dispatch(signedOut()); window.location.hash = "#/"; };
  return <div className="rail-user" ref={box}>
    <button className="user-avatar" type="button" aria-label={`Tài khoản ${auth.username}`} aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)}>{auth.username.charAt(0).toUpperCase()}{auth.role === "admin" && pending > 0 && <span className="user-dot" role="status" aria-label="Có việc chờ xử lý" />}</button>
    {open && <div className="user-menu">
      <div className="user-menu-head"><strong>{auth.username}</strong><span className="muted">{auth.role === "admin" ? "Quản trị viên" : "Người dùng"}</span></div>
      {auth.role === "admin" && <a href="#/users" onClick={() => setOpen(false)}><Users size={14} strokeWidth={1.75} aria-hidden />Quản lý người dùng</a>}
      <button type="button" onClick={() => void signOut()}><LogOut size={14} strokeWidth={1.75} aria-hidden />Đăng xuất</button>
    </div>}
  </div>;
}

export function Rail({ wid, sid, screen }: { wid?: string; sid?: string; screen?: Screen }) {
  const isNew = !wid && window.location.hash === "#/new";
  return <nav className="rail" aria-label="Màn hình">
    <a className="rail-logo" href="#/" aria-label="ViSight" title="ViSight"><Brand size={28} wordmark={false} /></a>
    <a className={isNew ? "rail-item rail-plus active" : "rail-item rail-plus"} href="#/new" aria-label="Workspace mới" title="Workspace mới" aria-current={isNew ? "page" : undefined}>
      <Plus size={20} strokeWidth={1.75} aria-hidden />
    </a>
    <span className="rail-divider" aria-hidden />
    {destinations.map(({ screen: destination, label, short, icon: Icon }) => wid
      ? <a key={destination} className={screen === destination ? "rail-item rail-nav active" : "rail-item rail-nav"}
        href={routeHref(sid ? { kind: "session", wid, sid, screen: destination } : { kind: "workspace", wid, screen: destination })}
        aria-label={label} title={label} aria-current={screen === destination ? "page" : undefined}>
        <Icon size={20} strokeWidth={1.75} aria-hidden /><span className="rail-label" aria-hidden>{short}</span>
      </a>
      : <button key={destination} className="rail-item rail-nav" type="button" aria-label={label} title={label} disabled>
        <Icon size={20} strokeWidth={1.75} aria-hidden /><span className="rail-label" aria-hidden>{short}</span>
      </button>)}
    <UserMenu />
  </nav>;
}
