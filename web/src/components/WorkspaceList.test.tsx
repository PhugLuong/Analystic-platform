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
    const cards = await screen.findAllByRole("link");
    expect(cards[0]).toHaveTextContent("Tạo workspace mới");
    expect(screen.getByText("Mẫu")).toBeInTheDocument();
    expect(screen.getByText("Olist — thương mại điện tử Brazil")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Tùy chọn" })).toHaveLength(1);
  });

  it("renames with PATCH and deletes with confirmation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      if (init?.method === "PATCH") return json({ ...items[1], name: "Tên mới" });
      if (init?.method === "DELETE") return new Response(null, { status: 204 });
      return json(items);
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    sessionStorage.setItem("viqa.sid.ws_x", "sid");
    render(<WorkspaceList />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Tùy chọn" }))[0]);
    fireEvent.click(screen.getByRole("button", { name: "Đổi tên" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tên workspace" }), { target: { value: "Tên mới" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu tên" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/workspaces/ws_x", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ name: "Tên mới" }) })));
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn" }));
    fireEvent.click(screen.getByRole("button", { name: "Xóa" }));
    await waitFor(() => expect(screen.queryByText("Tên mới")).not.toBeInTheDocument());
    expect(sessionStorage.getItem("viqa.sid.ws_x")).toBeNull();
  });
});
