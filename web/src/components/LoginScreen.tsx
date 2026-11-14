import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import type { AuthMe } from "../api/types";

export function LoginScreen({ notice, onSignedIn }: { notice: string; onSignedIn: (me: AuthMe) => void }) {
  const [username, setUsername] = useState(""); const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (busy) return;
    setBusy(true); setError("");
    try { onSignedIn(await api.login(username.trim(), password)); }
    catch (caught) { setError(caught instanceof ApiError ? caught.detail : "Không kết nối được máy chủ."); setPassword(""); setBusy(false); }
  };
  return <main className="auth-page">
    <form className="login-card" onSubmit={(event) => void submit(event)}>
      <h1>ViSight</h1><p className="login-sub">Hỏi đáp dữ liệu bán lẻ bằng tiếng Việt</p>
      {notice && <p className="login-notice">{notice}</p>}
      <label>Tên đăng nhập<input name="username" autoComplete="username" autoFocus value={username} onChange={(event) => setUsername(event.target.value)} /></label>
      <label>Mật khẩu<input name="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>
      <button className="login-submit" type="submit" disabled={busy}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>
      {error && <div className="notice error" role="alert">{error}</div>}
    </form>
  </main>;
}
