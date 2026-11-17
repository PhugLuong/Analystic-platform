import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { jsonResponse } from "../test/auth";
import { LoginScreen } from "./LoginScreen";

function setup(handler: (url: string, body: unknown) => Response = () => jsonResponse({})) {
  const calls: Array<{ url: string; body: unknown }> = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined; calls.push({ url: String(input), body });
    return handler(String(input), body);
  });
  const onSignedIn = vi.fn();
  render(<LoginScreen notice="" onSignedIn={onSignedIn} />);
  return { calls, onSignedIn };
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("LoginScreen modes", () => {
  afterEach(() => vi.restoreAllMocks());

  it("switches between sign-in, sign-up and forgot-password and back", () => {
    setup();
    expect(screen.getByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đăng ký tài khoản" }));
    expect(screen.getByLabelText("Nhập lại mật khẩu")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gửi đăng ký" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Quay lại đăng nhập" }));
    fireEvent.click(screen.getByRole("button", { name: "Quên mật khẩu?" }));
    expect(screen.getByRole("button", { name: "Gửi yêu cầu" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Mật khẩu")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Quay lại đăng nhập" }));
    expect(screen.getByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
  });

  it("checks the sign-up form on the spot", () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Đăng ký tài khoản" }));
    const send = screen.getByRole("button", { name: "Gửi đăng ký" });
    type("Tên đăng nhập", "Binh"); type("Mật khẩu", "pass-1234"); type("Nhập lại mật khẩu", "pass-12345");
    expect(send).toBeDisabled();
    expect(screen.getByText("Hai lần nhập mật khẩu chưa khớp")).toBeInTheDocument();
    type("Nhập lại mật khẩu", "pass-1234");
    expect(send).toBeEnabled();
    type("Mật khẩu", "ngan"); type("Nhập lại mật khẩu", "ngan");
    expect(send).toBeDisabled();
    expect(screen.getByText("Mật khẩu gồm 8–200 ký tự")).toBeInTheDocument();
    type("Tên đăng nhập", "Có Dấu");
    expect(screen.getByText(/Tên gồm 3–32 ký tự/)).toBeInTheDocument();
  });

  it("sends the normalised name and password, then returns to sign-in with the name and a notice", async () => {
    const { calls } = setup(() => jsonResponse({ username: "binh", status: "pending" }, 201));
    fireEvent.click(screen.getByRole("button", { name: "Đăng ký tài khoản" }));
    type("Tên đăng nhập", " Binh "); type("Mật khẩu", "pass-1234"); type("Nhập lại mật khẩu", "pass-1234");
    fireEvent.click(screen.getByRole("button", { name: "Gửi đăng ký" }));
    expect(await screen.findByText("Đã gửi yêu cầu đăng ký. Bạn có thể đăng nhập sau khi quản trị viên duyệt.")).toBeInTheDocument();
    expect(calls).toEqual([{ url: "/api/auth/register", body: { username: "binh", password: "pass-1234" } }]);
    expect(screen.getByLabelText("Tên đăng nhập")).toHaveValue("binh");
    expect(screen.getByRole("button", { name: "Đăng nhập" })).toBeInTheDocument();
  });

  it("shows the server's refusal of a sign-up", async () => {
    setup(() => jsonResponse({ detail: "Tên đăng nhập đã tồn tại" }, 409));
    fireEvent.click(screen.getByRole("button", { name: "Đăng ký tài khoản" }));
    type("Tên đăng nhập", "binh"); type("Mật khẩu", "pass-1234"); type("Nhập lại mật khẩu", "pass-1234");
    fireEvent.click(screen.getByRole("button", { name: "Gửi đăng ký" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tên đăng nhập đã tồn tại");
  });

  it("shows exactly the server's message after a reset request", async () => {
    const message = "Nếu tên đăng nhập tồn tại, yêu cầu đã được gửi tới quản trị viên.";
    const { calls } = setup(() => jsonResponse({ message }, 202));
    fireEvent.click(screen.getByRole("button", { name: "Quên mật khẩu?" }));
    type("Tên đăng nhập", "an.user");
    fireEvent.click(screen.getByRole("button", { name: "Gửi yêu cầu" }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getByText("Quản trị viên sẽ đặt mật khẩu mới và báo lại cho bạn.")).toBeInTheDocument();
    expect(calls).toEqual([{ url: "/api/auth/reset-request", body: { username: "an.user" } }]);
  });

  it("shows the 403 detail of a pending account on sign-in", async () => {
    const { onSignedIn } = setup(() => jsonResponse({ detail: "Tài khoản đang chờ quản trị viên duyệt" }, 403));
    type("Tên đăng nhập", "binh"); type("Mật khẩu", "pass-1234");
    fireEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Tài khoản đang chờ quản trị viên duyệt"));
    expect(onSignedIn).not.toHaveBeenCalled();
  });

  it("shows the brand and a mode heading that follows the mode", () => {
    setup();
    expect(screen.getByRole("heading", { level: 1, name: "ViSight" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Đăng nhập" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đăng ký tài khoản" }));
    expect(screen.getByRole("heading", { level: 2, name: "Đăng ký tài khoản" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Quay lại đăng nhập" }));
    fireEvent.click(screen.getByRole("button", { name: "Quên mật khẩu?" }));
    expect(screen.getByRole("heading", { level: 2, name: "Quên mật khẩu" })).toBeInTheDocument();
  });
});
