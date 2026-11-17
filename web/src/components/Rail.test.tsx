import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuthMe } from "../api/types";
import { thumbnailCache } from "../chart/thumbnailCache";
import { makeStore } from "../store";
import { authResolved, sessionLoaded } from "../store/appSlice";
import { Rail } from "./Rail";

function renderRail(props: Parameters<typeof Rail>[0] = {}, me?: AuthMe) {
  const store = makeStore();
  if (me) store.dispatch(authResolved(me));
  return { store, ...render(<Provider store={store}><Rail {...props} /></Provider>) };
}
const asUser = (username: string, role: "admin" | "user"): AuthMe => ({ username, role, auth: true });

describe("Rail", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows exactly the six specified destinations", () => {
    renderRail({ wid: "a", screen: "data" });

    for (const name of ["ViSight", "Workspace mới", "Dữ liệu", "Mô hình", "Tổng quan", "Tri thức"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.queryByLabelText("Đánh giá")).not.toBeInTheDocument();
  });

  it("shows a text label under each navigation icon", () => {
    renderRail({ wid: "a", screen: "data" });
    for (const text of ["Dữ liệu", "Mô hình", "Tổng quan", "Tri thức"]) expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dữ liệu" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Tổng quan" })).not.toHaveAttribute("aria-current");
  });

  it("preserves the session in screen links and marks the current screen", () => {
    renderRail({ wid: "a", sid: "b", screen: "model" });

    expect(screen.getByRole("link", { name: "Mô hình" })).toHaveAttribute("href", "#/w/a/s/b/model");
    expect(screen.getByRole("link", { name: "Mô hình" })).toHaveAttribute("aria-current", "page");
  });

  it("disables workspace screens when there is no workspace", () => {
    renderRail();

    for (const name of ["Dữ liệu", "Mô hình", "Tổng quan", "Tri thức"]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }
  });

  it("has no account button when login is off or nobody is signed in", () => {
    renderRail({}, { username: null, role: "admin", auth: false });
    expect(screen.queryByRole("button", { name: /Tài khoản/ })).not.toBeInTheDocument();
  });

  it("offers user management to an admin only", () => {
    renderRail({}, asUser("boss", "admin"));
    fireEvent.click(screen.getByRole("button", { name: "Tài khoản boss" }));
    expect(screen.getByText("Quản trị viên")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Quản lý người dùng" })).toHaveAttribute("href", "#/users");
  });

  it("hides user management from an ordinary user", () => {
    renderRail({}, asUser("an.user", "user"));
    fireEvent.click(screen.getByRole("button", { name: "Tài khoản an.user" }));
    expect(screen.getByText("Người dùng")).toBeInTheDocument();
    expect(screen.queryByText("Quản lý người dùng")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Đăng xuất" })).toBeInTheDocument();
  });

  it("closes the menu on Escape and on an outside click", () => {
    renderRail({}, asUser("an.user", "user"));
    const open = () => fireEvent.click(screen.getByRole("button", { name: "Tài khoản an.user" }));
    open(); fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("button", { name: "Đăng xuất" })).not.toBeInTheDocument();
    open(); fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("button", { name: "Đăng xuất" })).not.toBeInTheDocument();
  });

  it("signs out through POST /api/auth/logout, wipes the state and goes to #/", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(null, { status: 204 }));
    window.history.replaceState(null, "", "#/w/a");
    const { store } = renderRail({ wid: "a" }, asUser("an.user", "user"));
    store.dispatch(sessionLoaded({ sid: "s1", results: [] }));
    thumbnailCache.set("s1/kq_1", "data:a");
    fireEvent.click(screen.getByRole("button", { name: "Tài khoản an.user" }));
    fireEvent.click(screen.getByRole("button", { name: "Đăng xuất" }));
    await waitFor(() => expect(store.getState().app.auth.status).toBe("anonymous"));
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", expect.objectContaining({ method: "POST" }));
    expect(store.getState().app.session.sid).toBe("");
    expect(thumbnailCache.get("s1/kq_1")).toBeUndefined();
    expect(window.location.hash).toBe("#/");
  });

  it("still signs out when the network fails", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    const { store } = renderRail({}, asUser("an.user", "user"));
    fireEvent.click(screen.getByRole("button", { name: "Tài khoản an.user" }));
    fireEvent.click(screen.getByRole("button", { name: "Đăng xuất" }));
    await waitFor(() => expect(store.getState().app.auth.status).toBe("anonymous"));
  });

  it("labels the four screens in Vietnamese on both the visible label and the link title (T49)", () => {
    renderRail({ wid: "a", screen: "data" });
    for (const name of ["Dữ liệu", "Mô hình", "Tổng quan", "Tri thức"]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("title", name);
      expect(screen.getByText(name, { selector: ".rail-label" })).toBeInTheDocument();
    }
  });
});
