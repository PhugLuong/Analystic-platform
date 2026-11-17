import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { makeStore } from "./store";
import { authOff, jsonResponse } from "./test/auth";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const workspaces = [{ id: "olist", name: "Olist", origin: "sample", table_count: 1, row_count: 3 }];
const me = (username: string, role: "admin" | "user" = "user") => ({ username, role, auth: true });
const unauthorized = () => jsonResponse({ detail: "Chưa đăng nhập" }, 401);

function mockServer(handler: (url: string, init?: RequestInit) => Response | undefined) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const custom = handler(url, init); if (custom) return custom;
    if (url === "/api/workspaces") return jsonResponse(workspaces);
    throw new Error(`Unexpected fetch ${url}`);
  });
}
function renderApp(hash = "#/") { window.history.replaceState(null, "", hash); return render(<Provider store={makeStore()}><App /></Provider>); }
const signIn = (username: string, password: string) => {
  fireEvent.change(screen.getByLabelText("Tên đăng nhập"), { target: { value: username } });
  fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
};

describe("App sign-in", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); });

  it("shows only a loading line, then the sign-in form when me answers 401", async () => {
    const fetchMock = mockServer((url) => url === "/api/auth/me" ? unauthorized() : undefined);
    renderApp();
    expect(screen.getByText("Đang tải…")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
    expect(screen.getByText("Hỏi đáp dữ liệu bán lẻ bằng tiếng Việt")).toBeInTheDocument();
    expect(screen.getByLabelText("Mật khẩu")).toHaveAttribute("type", "password");
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual(["/api/auth/me"]);
    expect(JSON.stringify(Object.entries(localStorage))).not.toMatch(/mat-khau|password/i);
  });

  it("offers a retry when the server cannot be reached", async () => {
    let up = false;
    mockServer((url) => { if (url === "/api/auth/me") { if (!up) throw new TypeError("Failed to fetch"); return authOff(); } return undefined; });
    renderApp();
    expect(await screen.findByText("Không kết nối được máy chủ.")).toBeInTheDocument();
    up = true; fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
  });

  it("signs in with the right password and shows the workspace list", async () => {
    let signedIn = false;
    const fetchMock = mockServer((url, init) => {
      if (url === "/api/auth/me") return signedIn ? jsonResponse(me("an.user")) : unauthorized();
      if (url === "/api/auth/login" && init?.method === "POST") { signedIn = true; return jsonResponse(me("an.user")); }
      return undefined;
    });
    renderApp();
    await screen.findByRole("button", { name: "Đăng nhập" });
    signIn("an.user", "pass-1234");
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/login", expect.objectContaining({ body: JSON.stringify({ username: "an.user", password: "pass-1234" }) }));
    expect(screen.getByRole("button", { name: "Tài khoản an.user" })).toHaveTextContent("A");
  });

  it("keeps the hash the user was on when signing in", async () => {
    mockServer((url) => url === "/api/auth/me" ? unauthorized() : url === "/api/auth/login" ? jsonResponse(me("boss", "admin")) : url === "/api/users" ? jsonResponse([]) : undefined);
    renderApp("#/users");
    await screen.findByRole("button", { name: "Đăng nhập" });
    signIn("boss", "boss-pass-1");
    expect(await screen.findByRole("heading", { name: "Người dùng" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/users");
  });

  it("shows the server's message and clears the password after a wrong sign-in", async () => {
    mockServer((url) => url === "/api/auth/me" ? unauthorized() : url === "/api/auth/login" ? jsonResponse({ detail: "Sai tên đăng nhập hoặc mật khẩu" }, 401) : undefined);
    renderApp();
    await screen.findByRole("button", { name: "Đăng nhập" });
    signIn("an.user", "sai-roi");
    expect(await screen.findByRole("alert")).toHaveTextContent("Sai tên đăng nhập hoặc mật khẩu");
    expect(screen.getByLabelText("Mật khẩu")).toHaveValue("");
    expect(screen.getByLabelText("Tên đăng nhập")).toHaveValue("an.user");
  });

  it("runs without an account menu when login is off", async () => {
    mockServer((url) => url === "/api/auth/me" ? authOff() : undefined);
    renderApp();
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Tài khoản/ })).not.toBeInTheDocument();
  });

  it("returns to the form with the expiry notice when a request answers 401 mid-session", async () => {
    mockServer((url) => url === "/api/auth/me" ? jsonResponse(me("an.user")) : url === "/api/workspaces" ? unauthorized() : undefined);
    renderApp();
    expect(await screen.findByText("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
  });

  it("signs out from the rail menu and signs in again in the same tab with Enter", async () => {
    let signedIn = true;
    mockServer((url, init) => {
      if (url === "/api/auth/me") return signedIn ? jsonResponse(me("an.user")) : unauthorized();
      if (url === "/api/auth/logout") { signedIn = false; return new Response(null, { status: 204 }); }
      if (url === "/api/auth/login" && init?.method === "POST") { signedIn = true; return jsonResponse(me("an.user")); }
      return undefined;
    });
    renderApp();
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tài khoản an.user" }));
    fireEvent.click(screen.getByRole("button", { name: "Đăng xuất" }));
    expect(await screen.findByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
    expect(screen.queryByText(/hết hạn/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Tên đăng nhập"), { target: { value: "an.user" } });
    const password = screen.getByLabelText("Mật khẩu");
    fireEvent.change(password, { target: { value: "pass-1234" } });
    // jsdom has no implicit submission: Enter is the key event plus the form submit a browser would then fire.
    fireEvent.keyDown(password, { key: "Enter" }); fireEvent.submit(password.closest("form")!);
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tài khoản an.user" })).toBeInTheDocument();
  });

  it("sends a signed-in user without the admin role away from #/users with a notice", async () => {
    mockServer((url) => url === "/api/auth/me" ? jsonResponse(me("an.user")) : undefined);
    renderApp("#/users");
    expect(await screen.findByText("Cần quyền quản trị viên.")).toBeInTheDocument();
    expect(window.location.hash).toBe("#/");
  });

  it("sends everyone away from #/users when login is off, without a notice", async () => {
    mockServer((url) => url === "/api/auth/me" ? authOff() : undefined);
    renderApp("#/users");
    await waitFor(() => expect(window.location.hash).toBe("#/"));
    expect(await screen.findByRole("link", { name: "Olist" })).toBeInTheDocument();
    expect(screen.queryByText("Cần quyền quản trị viên.")).not.toBeInTheDocument();
  });
});
