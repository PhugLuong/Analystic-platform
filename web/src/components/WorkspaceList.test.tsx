import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WorkspaceList } from "./WorkspaceList";

const items = [
  { id: "olist", name: "olist", display_name: "Olist — thương mại điện tử Brazil", origin: "sample" as const, readonly: true, table_count: 8, row_count: 1_100_000, created_at: null, has_conventions: false },
  { id: "ws_x", name: "Bán hàng Q3", origin: "upload" as const, readonly: false, table_count: 3, row_count: 12_400, created_at: "2026-11-10T00:00:00Z", has_conventions: false },
];

function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }

describe("WorkspaceList", () => {
  beforeEach(() => { sessionStorage.clear(); vi.restoreAllMocks(); window.location.hash = "#/"; });

  it("puts create first and keeps sample immutable", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(items));
    render(<WorkspaceList />);
    await screen.findByText("Bán hàng Q3");
    const cards = screen.getAllByRole("link").filter((link) => link.closest(".workspace-grid"));
    expect(cards[0]).toHaveTextContent("Tạo workspace mới");
    expect(screen.getByText("Mẫu")).toBeInTheDocument();
    expect(screen.getByText("Olist — thương mại điện tử Brazil")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Tùy chọn" })).toHaveLength(1);
  });

  describe("search", () => {
    const withAccent = [...items, { id: "ws_cua", name: "Cửa hàng", origin: "upload" as const, readonly: false, table_count: 1, row_count: 5, created_at: null, has_conventions: false }];
    const search = async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValue(json(withAccent));
      render(<WorkspaceList />);
      await screen.findByText("Cửa hàng");
      return screen.getByRole("searchbox", { name: "Tìm workspace" });
    };

    it("filters by name, case-insensitively", async () => {
      fireEvent.change(await search(), { target: { value: "olist" } });
      expect(screen.getByText("Olist — thương mại điện tử Brazil")).toBeInTheDocument();
      expect(screen.queryByText("Bán hàng Q3")).not.toBeInTheDocument();
      expect(screen.queryByText("Cửa hàng")).not.toBeInTheDocument();
    });

    it("matches accented names with unaccented input", async () => {
      fireEvent.change(await search(), { target: { value: "cua hang" } });
      expect(screen.getByText("Cửa hàng")).toBeInTheDocument();
      expect(screen.queryByText("Bán hàng Q3")).not.toBeInTheDocument();
    });

    it("shows an empty message when nothing matches", async () => {
      fireEvent.change(await search(), { target: { value: "zzz" } });
      expect(screen.getByText(/Không có workspace nào khớp/)).toBeInTheDocument();
    });

    it("hides the create card while searching", async () => {
      const box = await search();
      expect(screen.getByText("Tạo workspace mới")).toBeInTheDocument();
      fireEvent.change(box, { target: { value: "olist" } });
      expect(screen.queryByText("Tạo workspace mới")).not.toBeInTheDocument();
    });
  });

  it("renames with PATCH and deletes with confirmation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      if (init?.method === "PATCH") return json({ ...items[1], name: "Tên mới" });
      if (init?.method === "DELETE") return new Response(null, { status: 204 });
      return json(items);
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<WorkspaceList />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Tùy chọn" }))[0]);
    fireEvent.click(screen.getByRole("button", { name: "Đổi tên" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tên workspace" }), { target: { value: "Tên mới" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu tên" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/workspaces/ws_x", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ name: "Tên mới" }) })));
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn" }));
    fireEvent.click(screen.getByRole("button", { name: "Xóa" }));
    await waitFor(() => expect(screen.queryByText("Tên mới")).not.toBeInTheDocument());
  });
});
