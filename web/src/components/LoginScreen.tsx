import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import type { AuthMe } from "../api/types";
import { Brand } from "./Brand";

type Mode = "login" | "register" | "reset";
const NAME_PATTERN = /^[a-z0-9_.-]{3,32}$/;
const TITLES: Record<Mode, string> = { login: "Đăng nhập", register: "Đăng ký tài khoản", reset: "Quên mật khẩu" };
const REGISTERED = "Đã gửi yêu cầu đăng ký. Bạn có thể đăng nhập sau khi quản trị viên duyệt.";

export function LoginScreen({ notice, onSignedIn }: { notice: string; onSignedIn: (me: AuthMe) => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [username, setUsername] = useState(""); const [password, setPassword] = useState(""); const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [info, setInfo] = useState(""); const [sent, setSent] = useState("");
  const name = username.trim().toLowerCase();
  const nameOk = NAME_PATTERN.test(name); const passwordOk = password.length >= 8 && password.length <= 200; const matches = password === again;
  const registerOk = nameOk && passwordOk && matches;
  const switchTo = (next: Mode) => { setMode(next); setError(""); setInfo(""); setSent(""); setPassword(""); setAgain(""); };
  const fail = (caught: unknown) => { setError(caught instanceof ApiError ? caught.detail : "Không kết nối được máy chủ."); setBusy(false); };
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (busy) return;
    if (mode === "register" && !registerOk) return;
    if (mode === "reset" && !name) return;
    setBusy(true); setError(""); setInfo("");
    try {
      if (mode === "login") onSignedIn(await api.login(username.trim(), password));
      else if (mode === "register") {
        await api.register(name, password);
        setMode("login"); setInfo(REGISTERED); setUsername(name); setPassword(""); setAgain(""); setBusy(false);
      } else { setSent((await api.resetRequest(username.trim())).message); setBusy(false); }
    } catch (caught) { fail(caught); if (mode === "login") setPassword(""); }
  };
  return <main className="auth-page">
    <form className="login-card" onSubmit={(event) => void submit(event)}>
      <h1 className="login-brand"><Brand size={36} /></h1><p className="login-sub">Hỏi đáp dữ liệu bán lẻ bằng tiếng Việt</p>
      <h2 className="login-mode">{TITLES[mode]}</h2>
      {notice && mode === "login" && <p className="login-notice">{notice}</p>}
      {info && <p className="login-ok" role="status">{info}</p>}
      <label>Tên đăng nhập<input name="username" autoComplete="username" autoFocus value={username} onChange={(event) => setUsername(event.target.value)} /></label>
      {mode !== "reset" && <label>Mật khẩu<input name="password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} /></label>}
      {mode === "register" && <label>Nhập lại mật khẩu<input name="password-again" type="password" autoComplete="new-password" value={again} onChange={(event) => setAgain(event.target.value)} /></label>}
      {mode === "register" && username && !nameOk && <p className="login-hint">Tên gồm 3–32 ký tự: chữ thường, số, _ . -</p>}
      {mode === "register" && password && !passwordOk && <p className="login-hint">Mật khẩu gồm 8–200 ký tự</p>}
      {mode === "register" && again && !matches && <p className="login-hint">Hai lần nhập mật khẩu chưa khớp</p>}
      {mode === "login" && <button className="login-submit" type="submit" disabled={busy}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>}
      {mode === "register" && <button className="login-submit" type="submit" disabled={busy || !registerOk}>{busy ? "Đang gửi…" : "Gửi đăng ký"}</button>}
      {mode === "reset" && <button className="login-submit" type="submit" disabled={busy || !name}>{busy ? "Đang gửi…" : "Gửi yêu cầu"}</button>}
      {sent && <div className="login-ok" role="status"><p>{sent}</p><p>Quản trị viên sẽ đặt mật khẩu mới và báo lại cho bạn.</p></div>}
      {error && <div className="notice error" role="alert">{error}</div>}
      <div className="login-links">{mode === "login"
        ? <><button className="link-button" type="button" onClick={() => switchTo("register")}>Đăng ký tài khoản</button><button className="link-button" type="button" onClick={() => switchTo("reset")}>Quên mật khẩu?</button></>
        : <button className="link-button" type="button" onClick={() => switchTo("login")}>Quay lại đăng nhập</button>}</div>
      <p className="login-foot">© ViSight · Đồ án tốt nghiệp</p>
    </form>
  </main>;
}
