import { useCallback, useEffect, useState } from "react";
import { KeyRound, Trash2 } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { UserRole, UserRow } from "../api/types";
import { useAppDispatch, useAppSelector } from "../store";
import { authLost, pendingUsersSet } from "../store/appSlice";

const NAME_PATTERN = /^[a-z0-9_.-]{3,32}$/;
const two = (value: number) => String(value).padStart(2, "0");
const dateLabel = (iso: string) => { const date = new Date(iso); return Number.isNaN(date.getTime()) ? "" : `${two(date.getDate())}/${two(date.getMonth() + 1)}/${date.getFullYear()}`; };
const timeLabel = (iso: string) => { const date = new Date(iso); return Number.isNaN(date.getTime()) ? "" : `${dateLabel(iso)} ${two(date.getHours())}:${two(date.getMinutes())}`; };
const messageOf = (caught: unknown, fallback: string) => caught instanceof ApiError ? caught.detail : caught instanceof Error ? caught.message : fallback;

export function UsersScreen() {
  const dispatch = useAppDispatch(); const me = useAppSelector((state) => state.app.auth.username);
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [loadError, setLoadError] = useState(""); const [error, setError] = useState("");
  const [name, setName] = useState(""); const [password, setPassword] = useState(""); const [role, setRole] = useState<UserRole>("user");
  const [formError, setFormError] = useState(""); const [adding, setAdding] = useState(false);
  const [resetting, setResetting] = useState(""); const [newPassword, setNewPassword] = useState("");
  const load = useCallback(async () => {
    try { const rows = await api.users(); setUsers(rows); setLoadError(""); dispatch(pendingUsersSet(rows.filter((row) => row.status === "pending" || row.reset_requested_at).length)); }
    catch (caught) { setLoadError(messageOf(caught, "Không thể tải danh sách người dùng")); }
  }, [dispatch]);
  useEffect(() => { void load(); }, [load]);
  const username = name.trim().toLowerCase();
  const nameOk = NAME_PATTERN.test(username); const passwordOk = password.length >= 8 && password.length <= 200;
  const add = async () => {
    setAdding(true); setFormError("");
    try { await api.createUser({ username, password, role }); setName(""); setPassword(""); setRole("user"); await load(); }
    catch (caught) { setFormError(messageOf(caught, "Không thể thêm người dùng")); }
    finally { setAdding(false); }
  };
  const act = async (task: () => Promise<unknown>, fallback: string) => {
    setError("");
    try { await task(); await load(); return true; } catch (caught) { setError(messageOf(caught, fallback)); return false; }
  };
  const savePassword = async (user: UserRow) => {
    if (user.username === me) {
      // The backend ends this person's own logins when the password changes, so reloading the list would only answer 401.
      setError("");
      try { await api.updateUser(user.id, { password: newPassword }); } catch (caught) { setError(messageOf(caught, "Không thể đặt lại mật khẩu")); return; }
      dispatch(authLost("Đã đổi mật khẩu. Vui lòng đăng nhập lại.")); return;
    }
    if (await act(() => api.updateUser(user.id, { password: newPassword }), "Không thể đặt lại mật khẩu")) { setResetting(""); setNewPassword(""); }
  };
  const remove = (user: UserRow) => { if (window.confirm(`Xóa người dùng “${user.username}”?`)) void act(() => api.deleteUser(user.id), "Không thể xóa người dùng"); };
  const waiting = users?.filter((user) => user.status === "pending") ?? []; const resets = users?.filter((user) => user.status === "active" && user.reset_requested_at) ?? [];
  const reject = (user: UserRow) => { if (window.confirm(`Từ chối và xóa yêu cầu của “${user.username}”?`)) void act(() => api.deleteUser(user.id), "Không thể từ chối yêu cầu"); };
  return <main className="users-page">
    <header className="users-head"><h1>Người dùng</h1><p className="users-sub">Quản lý tài khoản, vai trò và các yêu cầu đang chờ xử lý.</p></header>
    <form className="user-add" onSubmit={(event) => { event.preventDefault(); if (nameOk && passwordOk && !adding) void add(); }}>
      <div className="user-add-row">
        <div className="user-add-field"><input aria-label="Tên đăng nhập" placeholder="Tên đăng nhập" autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
          {name && !nameOk && <small>Tên gồm 3–32 ký tự: chữ thường, số, _ . -</small>}</div>
        <div className="user-add-field"><input aria-label="Mật khẩu" placeholder="Mật khẩu" type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} />
          {password && !passwordOk && <small>Mật khẩu gồm 8–200 ký tự</small>}</div>
        <select aria-label="Vai trò" value={role} onChange={(event) => setRole(event.target.value as UserRole)}><option value="user">Người dùng</option><option value="admin">Quản trị viên</option></select>
        <button type="submit" disabled={!nameOk || !passwordOk || adding}>Thêm</button>
      </div>
      {formError && <div className="notice error" role="alert">{formError}</div>}
    </form>
    {error && <div className="notice error" role="alert">{error}</div>}
    {loadError && <div className="notice error" role="alert">{loadError}<button type="button" onClick={() => void load()}>Thử lại</button></div>}
    {(waiting.length > 0 || resets.length > 0) && <section className="pending-box" aria-label="Chờ xử lý">
      <h2>Chờ xử lý</h2>
      {waiting.map((user) => <div className="pending-row" key={user.id}><span><span className="mono">{user.username}</span><span className="tag-small">Chờ duyệt</span><span className="muted"> · đăng ký {dateLabel(user.created_at)}</span></span>
        <div className="user-actions"><button type="button" onClick={() => void act(() => api.updateUser(user.id, { status: "active" }), "Không thể duyệt tài khoản")}>Duyệt</button><button className="danger-button" type="button" onClick={() => reject(user)}>Từ chối</button></div></div>)}
      {resets.map((user) => <div className="pending-row" key={user.id}><span><span className="mono">{user.username}</span><span className="tag-small">Yêu cầu đặt lại mật khẩu</span><span className="muted"> · lúc {timeLabel(user.reset_requested_at ?? "")}</span></span>
        <div className="user-actions"><button type="button" onClick={() => { setResetting(user.id); setNewPassword(""); }}>Đặt mật khẩu mới</button></div></div>)}
      <p className="pending-note">Báo mật khẩu mới cho người dùng qua kênh nội bộ.</p>
    </section>}
    {users === null && !loadError ? <p className="loading-page">Đang tải…</p> : users && <table className="users-table">
      <thead><tr><th>Tên đăng nhập</th><th>Vai trò</th><th>Ngày tạo</th><th>Hành động</th></tr></thead>
      <tbody>{users.filter((user) => user.status === "active").map((user) => { const self = user.username === me; return <tr key={user.id}>
        <td><span className="mono">{user.username}</span>{self && <span className="muted"> (bạn)</span>}{user.reset_requested_at && <span className="tag-small">Yêu cầu đặt lại</span>}</td>
        <td><select aria-label={`Vai trò của ${user.username}`} value={user.role} disabled={self} onChange={(event) => void act(() => api.updateUser(user.id, { role: event.target.value as UserRole }), "Không thể đổi vai trò")}><option value="admin">Quản trị viên</option><option value="user">Người dùng</option></select></td>
        <td>{dateLabel(user.created_at)}</td>
        <td><div className="user-actions">{resetting === user.id
          ? <><input type="password" aria-label={`Mật khẩu mới của ${user.username}`} autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
            <button type="button" disabled={!newPassword} onClick={() => void savePassword(user)}>Lưu</button><button type="button" onClick={() => { setResetting(""); setNewPassword(""); }}>Hủy</button></>
          : <button type="button" onClick={() => { setResetting(user.id); setNewPassword(""); }}><KeyRound size={14} strokeWidth={1.75} aria-hidden />Đặt lại mật khẩu</button>}
          {!self && <button className="danger-button" type="button" onClick={() => remove(user)}><Trash2 size={14} strokeWidth={1.75} aria-hidden />Xóa</button>}</div></td>
      </tr>; })}</tbody>
    </table>}
  </main>;
}
