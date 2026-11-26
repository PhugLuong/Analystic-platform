import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeStore } from "../store";
import { authResolved } from "../store/appSlice";
import { HomeScreen } from "./HomeScreen";

const sample = { id: "olist", name: "olist", display_name: "Olist — thương mại điện tử Brazil", origin: "sample" as const, readonly: true, table_count: 8, row_count: 1_100_000, created_at: null, has_conventions: false };
const mine = { id: "ws_x", name: "Bán hàng Q3", origin: "upload" as const, readonly: false, table_count: 3, row_count: 12_400, created_at: "2026-11-10T00:00:00Z", has_conventions: false };
const items = [sample, mine];
const models = [{ id: "m1", label: "Mô hình A", available: true, default: true, hosting: "cloud" as const }, { id: "m2", label: "Mô hình B", available: false, default: false, hosting: "self_hosted" as const }];
const many = (count: number) => Array.from({ length: count }, (_, i) => ({ ...mine, id: `ws_${i}`, name: `Kho ${i}` }));

function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
function mockServer(list: unknown[] = items, extra?: (url: string, init?: RequestInit) => Response | undefined) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const custom = extra?.(url, init); if (custom) return custom;
    if (url === "/api/workspaces") return json(list);
    if (url === "/api/models") return json(models);
    throw new Error(`Unexpected fetch ${url}`);
  });
}
function renderHome(props: Parameters<typeof HomeScreen>[0] = {}, username?: string) {
  const store = makeStore();
  if (username) store.dispatch(authResolved({ username, role: "user", auth: true }));
  return render(<Provider store={store}><HomeScreen {...props} /></Provider>);
}
const recentLinks = () => screen.getAllByRole("link").filter((link) => link.closest(".home-grid"));

describe("HomeScreen", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); window.location.hash = "#/"; });

  it("greets the signed-in user, has an ask box and a disabled send button while empty", async () => {
    mockServer();
    renderHome({}, "Lan");
    expect(screen.getByRole("heading", { level: 1, name: "Sẵn sàng khám phá dữ liệu, Lan?" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Câu hỏi" })).toHaveAttribute("placeholder", expect.stringContaining("Hỏi về dữ liệu của bạn"));
    await screen.findByText("Bán hàng Q3");
    expect(screen.getByRole("button", { name: "Gửi câu hỏi" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Câu hỏi" }), { target: { value: "Doanh thu?" } });
    expect(screen.getByRole("button", { name: "Gửi câu hỏi" })).toBeEnabled();
  });

  it("greets without a name when login is off", () => {
    mockServer();
    renderHome();
    expect(screen.getByRole("heading", { level: 1, name: "Sẵn sàng khám phá dữ liệu?" })).toBeInTheDocument();
  });

  it("picks a workspace from the list and sends: pending ask stored, hash changes", async () => {
    mockServer();
    renderHome();
    await screen.findByText("Bán hàng Q3");
    expect(screen.getByRole("button", { name: /Olist/ })).toBeInTheDocument(); // default: first item
    fireEvent.click(screen.getByRole("button", { name: /Olist/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Bán hàng Q3" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Câu hỏi" }), { target: { value: "  Doanh thu tháng này?  " } });
    fireEvent.click(screen.getByRole("button", { name: "Gửi câu hỏi" }));
    const pending = JSON.parse(sessionStorage.getItem("viqa.pending-ask") ?? "null") as { wid: string; question: string; at: number };
    expect(pending).toMatchObject({ wid: "ws_x", question: "Doanh thu tháng này?" });
    expect(Math.abs(Date.now() - pending.at)).toBeLessThan(5000);
    expect(window.location.hash).toBe("#/w/ws_x");
  });

  it("sends on Enter, not on Shift+Enter, and defaults to the last opened workspace", async () => {
    localStorage.setItem("viqa.last-workspace", "ws_x");
    mockServer();
    renderHome();
    await screen.findByRole("link", { name: "Bán hàng Q3" });
    expect(screen.getByRole("button", { name: /Bán hàng Q3/ })).toHaveAttribute("aria-haspopup", "menu");
    const box = screen.getByRole("textbox", { name: "Câu hỏi" });
    fireEvent.change(box, { target: { value: "Câu hỏi" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(sessionStorage.getItem("viqa.pending-ask")).toBeNull();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(JSON.parse(sessionStorage.getItem("viqa.pending-ask") ?? "{}")).toMatchObject({ wid: "ws_x", question: "Câu hỏi" });
    expect(window.location.hash).toBe("#/w/ws_x");
  });

  it("does not send without a workspace", async () => {
    mockServer([]);
    renderHome();
    await screen.findByText(/Chưa có workspace nào/);
    fireEvent.change(screen.getByRole("textbox", { name: "Câu hỏi" }), { target: { value: "Hỏi" } });
    expect(screen.getByRole("button", { name: "Gửi câu hỏi" })).toBeDisabled();
  });

  it("offers only available models and remembers the choice", async () => {
    mockServer();
    renderHome();
    await screen.findByText("Bán hàng Q3");
    await waitFor(() => expect(screen.getByRole("option", { name: "Mô hình B" })).toBeDisabled());
    expect(screen.getByRole("combobox", { name: "Mô hình" })).toHaveValue("m1");
  });

  it("shows at most 8 recent items; View all shows everything with a search box", async () => {
    mockServer(many(10));
    renderHome();
    await screen.findByRole("link", { name: "Kho 0" });
    expect(recentLinks().filter((link) => link.className.includes("home-row-link"))).toHaveLength(8);
    expect(screen.queryByRole("searchbox", { name: "Tìm workspace" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Xem tất cả/ }));
    expect(recentLinks().filter((link) => link.className.includes("home-row-link"))).toHaveLength(10);
    expect(screen.getByRole("searchbox", { name: "Tìm workspace" })).toBeInTheDocument();
    expect(screen.getAllByText(/3 bảng · tạo 10\/11\/2026/)).toHaveLength(10);
  });

  describe("search in View all", () => {
    const withAccent = [...items, { ...mine, id: "ws_cua", name: "Cửa hàng", created_at: null }];
    const search = async () => {
      mockServer(withAccent);
      renderHome();
      await screen.findByText("Cửa hàng");
      fireEvent.click(screen.getByRole("button", { name: /Xem tất cả/ }));
      return screen.getByRole("searchbox", { name: "Tìm workspace" });
    };

    it("matches accented names with unaccented input", async () => {
      fireEvent.change(await search(), { target: { value: "cua hang" } });
      expect(screen.getByText("Cửa hàng")).toBeInTheDocument();
      expect(screen.queryByText("Bán hàng Q3")).not.toBeInTheDocument();
    });

    it("shows an empty message and hides the create cell while searching", async () => {
      const box = await search();
      expect(screen.getByRole("button", { name: "Tạo workspace mới" })).toBeInTheDocument();
      fireEvent.change(box, { target: { value: "zzz" } });
      expect(screen.getByText(/Không có workspace nào khớp/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Tạo workspace mới" })).not.toBeInTheDocument();
    });
  });

  it("filters the workspace picker once there are more than 6 items", async () => {
    mockServer([...many(6), sample]);
    renderHome();
    await screen.findByRole("link", { name: "Kho 0" });
    fireEvent.click(screen.getByRole("button", { name: /Kho 0/ }));
    const box = screen.getByRole("searchbox", { name: "Tìm trong danh sách workspace" });
    fireEvent.change(box, { target: { value: "olist" } });
    const menu = screen.getByRole("menu", { name: "Chọn workspace" });
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Olist — thương mại điện tử Brazil", "Tạo workspace mới"]);
  });

  it("opens #/new from the picker and from the last grid cell", async () => {
    mockServer();
    renderHome();
    await screen.findByText("Bán hàng Q3");
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace mới" }));
    expect(window.location.hash).toBe("#/new");
    window.location.hash = "#/";
    fireEvent.click(screen.getByRole("button", { name: /Olist/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Tạo workspace mới" }));
    expect(window.location.hash).toBe("#/new");
  });

  it("renames with PATCH (Enter saves, Escape cancels) and deletes with confirmation", async () => {
    const fetchMock = mockServer(items, (url, init) => {
      if (init?.method === "PATCH") return json({ ...mine, name: "Tên mới" });
      if (init?.method === "DELETE") return new Response(null, { status: 204 });
      return undefined;
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderHome();
    fireEvent.click(await screen.findByRole("button", { name: "Tùy chọn" }));
    fireEvent.click(screen.getByRole("button", { name: "Đổi tên" }));
    const input = screen.getByRole("textbox", { name: "Tên workspace" });
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "Tên workspace" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn" }));
    fireEvent.click(screen.getByRole("button", { name: "Đổi tên" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tên workspace" }), { target: { value: "Tên mới" } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Tên workspace" }), { key: "Enter" });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/workspaces/ws_x", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ name: "Tên mới" }) })));
    await screen.findAllByText("Tên mới");
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn" }));
    fireEvent.click(screen.getByRole("button", { name: "Xóa" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/workspaces/ws_x", expect.objectContaining({ method: "DELETE" })));
    await waitFor(() => expect(screen.queryByText("Tên mới")).not.toBeInTheDocument());
  });

  it("gives the sample workspace no badge and no three-dot menu", async () => {
    mockServer([sample]);
    renderHome();
    await screen.findAllByText("Olist — thương mại điện tử Brazil");
    expect(screen.queryByText("Mẫu")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tùy chọn" })).not.toBeInTheDocument();
  });

  it("shows a retry button on a load error", async () => {
    let fail = true;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/models") return json(models);
      if (fail) return json({ detail: "Máy chủ lỗi" }, 500);
      return json(items);
    });
    renderHome();
    expect(await screen.findByText("Máy chủ lỗi")).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(await screen.findByText("Bán hàng Q3")).toBeInTheDocument();
  });

  describe("create dialog", () => {
    it("is hidden by default and opens as a modal dialog without the back link", async () => {
      mockServer();
      const { rerender } = renderHome();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      rerender(<Provider store={makeStore()}><HomeScreen createOpen /></Provider>);
      const dialog = screen.getByRole("dialog", { name: "Tạo workspace mới" });
      expect(dialog).toHaveAttribute("aria-modal", "true");
      expect(within(dialog).queryByText("Quay lại")).not.toBeInTheDocument();
      expect(within(dialog).getByLabelText("Tên workspace")).toBeInTheDocument();
    });

    it("closes on Escape, on X and on Hủy", async () => {
      mockServer();
      const close = vi.fn();
      renderHome({ createOpen: true, onCloseCreate: close });
      fireEvent.keyDown(document, { key: "Escape" });
      expect(close).toHaveBeenCalledTimes(1);
      fireEvent.click(screen.getByRole("button", { name: "Đóng" }));
      expect(close).toHaveBeenCalledTimes(2);
      fireEvent.click(screen.getByRole("button", { name: "Hủy" }));
      expect(close).toHaveBeenCalledTimes(3);
    });
  });
});
