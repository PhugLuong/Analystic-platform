import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setUnauthorizedHandler } from "../api/client";
import type { UserRow } from "../api/types";
import { makeStore } from "../store";
import { authLost, authResolved } from "../store/appSlice";
import { jsonResponse } from "../test/auth";
import { UsersScreen } from "./UsersScreen";

const rows: UserRow[] = [
  { id: "u1", username: "boss", role: "admin", created_at: "2026-11-02T10:00:00", status: "active", reset_requested_at: null },
  { id: "u2", username: "an.user", role: "user", created_at: "2026-11-05T10:00:00", status: "active", reset_requested_at: null },
];

let lastStore = makeStore();
function setup(failWith?: { status: number; detail: string }, revokeAfterPatch = false, listing: UserRow[] = rows) {
  let revoked = false;
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const method = init?.method ?? "GET"; const url = String(input);
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (revoked) return jsonResponse({ detail: "Chưa đăng nhập" }, 401);
    if (method !== "GET" && failWith) return jsonResponse({ detail: failWith.detail }, failWith.status);
    if (method === "DELETE") return new Response(null, { status: 204 });
    if (method === "POST") return jsonResponse({ id: "u3", username: "binh", role: "user", created_at: "2026-11-14T10:00:00", status: "active", reset_requested_at: null }, 201);
    if (method === "PATCH") { revoked = revokeAfterPatch; return jsonResponse(rows[1]); }
    return jsonResponse(listing);
  });
  const store = makeStore(); store.dispatch(authResolved({ username: "boss", role: "admin", auth: true }));
  render(<Provider store={store}><UsersScreen /></Provider>);
  lastStore = store;
  setUnauthorizedHandler(() => store.dispatch(authLost("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.")));
  return calls;
}
const writes = (calls: ReturnType<typeof setup>) => calls.filter((call) => call.method !== "GET");

describe("UsersScreen", () => {
  afterEach(() => { vi.restoreAllMocks(); setUnauthorizedHandler(null); });

  it("lists the accounts, marks your own row and has no delete or role change for it", async () => {
    setup();
    const mine = (await screen.findByText("boss")).closest("tr")!;
    expect(within(mine).getByText("(bạn)")).toBeInTheDocument();
    expect(within(mine).getByRole("combobox")).toBeDisabled();
    expect(within(mine).queryByRole("button", { name: "Xóa" })).not.toBeInTheDocument();
    const other = screen.getByText("an.user").closest("tr")!;
    expect(within(other).getByText("05/11/2026")).toBeInTheDocument();
    expect(within(other).getByRole("combobox")).toHaveValue("user");
    expect(within(other).getByRole("button", { name: "Xóa" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/scrypt|hash/i);
  });

  it("adds a user with the normalised name and clears the form", async () => {
    const calls = setup();
    await screen.findByText("boss");
    fireEvent.change(screen.getByRole("textbox", { name: "Tên đăng nhập" }), { target: { value: " Binh " } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "pass-1234" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Vai trò" }), { target: { value: "admin" } });
    fireEvent.click(screen.getByRole("button", { name: "Thêm" }));
    await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users", method: "POST", body: { username: "binh", password: "pass-1234", role: "admin" } }]));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Tên đăng nhập" })).toHaveValue(""));
    expect(calls.filter((call) => call.method === "GET").length).toBe(2);
  });

  it("disables Thêm and explains when the name or the password is wrong", async () => {
    setup();
    await screen.findByText("boss");
    const add = screen.getByRole("button", { name: "Thêm" });
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Tên đăng nhập" }), { target: { value: "Có Dấu" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "pass-1234" } });
    expect(add).toBeDisabled();
    expect(screen.getByText(/Tên gồm 3–32 ký tự/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Tên đăng nhập" }), { target: { value: "binh" } });
    expect(add).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "ngan" } });
    expect(add).toBeDisabled();
    expect(screen.getByText("Mật khẩu gồm 8–200 ký tự")).toBeInTheDocument();
  });

  it("shows the server's refusal of a new user", async () => {
    setup({ status: 409, detail: "Tên đăng nhập đã tồn tại" });
    await screen.findByText("boss");
    fireEvent.change(screen.getByRole("textbox", { name: "Tên đăng nhập" }), { target: { value: "boss" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "pass-1234" } });
    fireEvent.click(screen.getByRole("button", { name: "Thêm" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tên đăng nhập đã tồn tại");
  });

  it("changes a role with PATCH {role}", async () => {
    const calls = setup();
    fireEvent.change(await screen.findByRole("combobox", { name: "Vai trò của an.user" }), { target: { value: "admin" } });
    await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users/u2", method: "PATCH", body: { role: "admin" } }]));
  });

  it("resets a password in the row with PATCH {password}, and Hủy sends nothing", async () => {
    const calls = setup();
    const row = (await screen.findByText("an.user")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Đặt lại mật khẩu" }));
    fireEvent.click(within(row).getByRole("button", { name: "Hủy" }));
    expect(writes(calls)).toEqual([]);
    fireEvent.click(within(row).getByRole("button", { name: "Đặt lại mật khẩu" }));
    fireEvent.change(within(row).getByLabelText("Mật khẩu mới của an.user"), { target: { value: "mat-khau-moi" } });
    fireEvent.click(within(row).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users/u2", method: "PATCH", body: { password: "mat-khau-moi" } }]));
    await waitFor(() => expect(screen.queryByLabelText("Mật khẩu mới của an.user")).not.toBeInTheDocument());
  });

  it("sends you to the sign-in form with a clear notice after you reset your own password", async () => {
    setup(undefined, true); // the backend revokes your tokens, so every later call answers 401
    const row = (await screen.findByText("boss")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Đặt lại mật khẩu" }));
    fireEvent.change(within(row).getByLabelText("Mật khẩu mới của boss"), { target: { value: "mat-khau-moi" } });
    fireEvent.click(within(row).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(lastStore.getState().app.auth).toMatchObject({ status: "anonymous", notice: "Đã đổi mật khẩu. Vui lòng đăng nhập lại." }));
  });

  it("does not sign you out when you reset someone else's password", async () => {
    setup();
    const row = (await screen.findByText("an.user")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Đặt lại mật khẩu" }));
    fireEvent.change(within(row).getByLabelText("Mật khẩu mới của an.user"), { target: { value: "mat-khau-moi" } });
    fireEvent.click(within(row).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(screen.queryByLabelText("Mật khẩu mới của an.user")).not.toBeInTheDocument());
    expect(lastStore.getState().app.auth.status).toBe("signed_in");
  });

  it("asks before deleting and then sends DELETE", async () => {
    const calls = setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const row = (await screen.findByText("an.user")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Xóa" }));
    expect(writes(calls)).toEqual([]);
    fireEvent.click(within(row).getByRole("button", { name: "Xóa" }));
    await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users/u2", method: "DELETE", body: undefined }]));
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it("shows a 400 as an alert and puts the role back", async () => {
    setup({ status: 400, detail: "Hệ thống cần ít nhất một quản trị viên" });
    const select = await screen.findByRole("combobox", { name: "Vai trò của an.user" });
    fireEvent.change(select, { target: { value: "admin" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Hệ thống cần ít nhất một quản trị viên");
    await waitFor(() => expect(select).toHaveValue("user"));
  });

  describe("pending work", () => {
    const queue: UserRow[] = [...rows,
      { id: "u4", username: "cho.duyet", role: "user", created_at: "2026-11-13T10:00:00", status: "pending", reset_requested_at: null },
      { id: "u5", username: "quen.mk", role: "user", created_at: "2026-11-01T10:00:00", status: "active", reset_requested_at: "2026-11-14T09:05:00" }];

    it("lists pending sign-ups and reset requests above the table, and keeps pending accounts out of the table", async () => {
      setup(undefined, false, queue);
      const box = await screen.findByRole("region", { name: "Chờ xử lý" });
      expect(within(box).getByText("cho.duyet")).toBeInTheDocument();
      expect(within(box).getByText("Chờ duyệt")).toBeInTheDocument();
      expect(within(box).getByText("Yêu cầu đặt lại mật khẩu")).toBeInTheDocument();
      expect(within(box).getByText(/14\/11\/2026 09:05/)).toBeInTheDocument();
      expect(within(box).getByText("Báo mật khẩu mới cho người dùng qua kênh nội bộ.")).toBeInTheDocument();
      const table = screen.getByRole("table");
      expect(within(table).queryByText("cho.duyet")).not.toBeInTheDocument();
      expect(within(within(table).getByText("quen.mk").closest("tr")!).getByText("Yêu cầu đặt lại")).toBeInTheDocument();
      await waitFor(() => expect(lastStore.getState().app.pendingUsers).toBe(2));
    });

    it("has no pending block when nothing waits", async () => {
      setup();
      await screen.findByText("boss");
      expect(screen.queryByRole("region", { name: "Chờ xử lý" })).not.toBeInTheDocument();
    });

    it("approves with PATCH {status: active}", async () => {
      const calls = setup(undefined, false, queue);
      const box = await screen.findByRole("region", { name: "Chờ xử lý" });
      fireEvent.click(within(box).getByRole("button", { name: "Duyệt" }));
      await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users/u4", method: "PATCH", body: { status: "active" } }]));
    });

    it("asks before rejecting and then sends DELETE", async () => {
      const calls = setup(undefined, false, queue);
      const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
      const box = await screen.findByRole("region", { name: "Chờ xử lý" });
      fireEvent.click(within(box).getByRole("button", { name: "Từ chối" }));
      expect(writes(calls)).toEqual([]);
      fireEvent.click(within(box).getByRole("button", { name: "Từ chối" }));
      await waitFor(() => expect(writes(calls)).toEqual([{ url: "/api/users/u4", method: "DELETE", body: undefined }]));
      expect(confirm).toHaveBeenCalledTimes(2);
    });

    it("opens the row's password field from Đặt mật khẩu mới", async () => {
      setup(undefined, false, queue);
      const box = await screen.findByRole("region", { name: "Chờ xử lý" });
      fireEvent.click(within(box).getByRole("button", { name: "Đặt mật khẩu mới" }));
      expect(screen.getByLabelText("Mật khẩu mới của quen.mk")).toBeInTheDocument();
    });
  });
});
