import { afterEach, describe, expect, it, vi } from "vitest";

import { api, apiFetch, setUnauthorizedHandler } from "./client";
import { jsonResponse } from "../test/auth";

describe("apiFetch and the global 401", () => {
  afterEach(() => { setUnauthorizedHandler(null); vi.restoreAllMocks(); });
  const answer401 = () => vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResponse({ detail: "Chưa đăng nhập" }, 401));

  it("reports a 401 from an ordinary endpoint and still hands the response back", async () => {
    const handler = vi.fn(); setUnauthorizedHandler(handler); answer401();
    const response = await apiFetch("/api/workspaces");
    expect(response.status).toBe(401);
    expect(handler).toHaveBeenCalledTimes(1);
    await expect(api.workspaces()).rejects.toMatchObject({ status: 401, detail: "Chưa đăng nhập" });
    expect(handler).toHaveBeenCalledTimes(2);
  });

  it("does not report a 401 from login or me, which the login screen handles itself", async () => {
    const handler = vi.fn(); setUnauthorizedHandler(handler); answer401();
    await expect(api.login("an", "sai-mat-khau")).rejects.toMatchObject({ status: 401 });
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    await apiFetch("/api/auth/me?x=1");
    expect(handler).not.toHaveBeenCalled();
  });

  it("does not report other failures", async () => {
    const handler = vi.fn(); setUnauthorizedHandler(handler);
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResponse({ detail: "Cần quyền quản trị viên" }, 403));
    await expect(api.users()).rejects.toMatchObject({ status: 403 });
    expect(handler).not.toHaveBeenCalled();
  });
});
