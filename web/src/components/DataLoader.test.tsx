import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DataLoader } from "./DataLoader";

function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
const file = (name: string, size = 10) => { const value = new File(["x"], name); Object.defineProperty(value, "size", { value: size }); return value; };

describe("DataLoader", () => {
  beforeEach(() => { vi.restoreAllMocks(); window.location.hash = "#/new"; });

  it("validates extension, count, size and empty name", () => {
    const { rerender } = render(<DataLoader />);
    expect(screen.queryByText("Tên workspace phải từ 1 đến 80 ký tự")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tạo workspace" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Dữ liệu" } });
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("bad.txt")] } });
    expect(screen.getByText('File "bad.txt": chỉ nhận CSV, TSV, JSON hoặc XLSX')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Xóa bad.txt" }));
    rerender(<DataLoader />);
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("large.csv", 51 * 1024 * 1024)] } });
    expect(screen.getByText('File "large.csv" vượt quá 50 MB')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Xóa large.csv" }));
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: Array.from({ length: 11 }, (_, i) => file(`${i}.csv`)) } });
    expect(screen.getByText(/từ 1 đến 10 file/)).toBeInTheDocument();
  });

  it("shows the name error only after interaction or a submit attempt", () => {
    render(<DataLoader />);
    expect(screen.queryByText("Tên workspace phải từ 1 đến 80 ký tự")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("a.csv")] } });
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
    expect(screen.getByText("Tên workspace phải từ 1 đến 80 ký tự")).toBeInTheDocument();
  });

  it("renders the file chooser as the lowercase link text", () => {
    render(<DataLoader />);
    expect(screen.getByText("Kéo thả file vào đây hoặc")).toBeInTheDocument();
    expect(screen.getByText("chọn file")).toHaveClass("file-choice");
  });

  it("accepts two dropped files and submits FormData", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ id: "ws_new", tables: [{}, {}] }, 201));
    render(<DataLoader />);
    fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Cửa hàng" } });
    fireEvent.drop(screen.getByTestId("drop-zone"), { dataTransfer: { files: [file("a.csv"), file("b.json")] } });
    expect(screen.getByText("a.csv")).toBeInTheDocument();
    expect(screen.getByText("b.json")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_new"));
    const init = fetchMock.mock.calls[0][1];
    const body = init?.body as FormData;
    expect(body.get("name")).toBe("Cửa hàng");
    expect(body.getAll("files")).toHaveLength(2);
    expect(sessionStorage.getItem("viqa.workspace-tab.ws_new")).toBe("relations");
  });

  it("submits pasted data and preserves files after a server error", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ detail: "Tên đã tồn tại" }, 409));
    render(<DataLoader />);
    fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Dữ liệu" } });
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("a.csv")] } });
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
    expect(await screen.findByText("Tên đã tồn tại")).toBeInTheDocument();
    expect(screen.getByText("a.csv")).toBeInTheDocument();
  });

  it("sends pasted text and its table name", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ id: "ws_paste", tables: [{}] }, 201));
    render(<DataLoader />);
    fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Dán" } });
    fireEvent.click(screen.getByRole("button", { name: "Dán dữ liệu" }));
    fireEvent.change(screen.getByLabelText("Dữ liệu dán"), { target: { value: "id\tten\n1\tA" } });
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const body = fetchMock.mock.calls[0][1]?.body as FormData;
    expect(body.get("paste_text")).toBe("id\tten\n1\tA");
    expect(body.get("paste_table_name")).toBe("du_lieu_dan");
  });

  it("uses the add-tables endpoint", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ tables: [{}] }, 201));
    render(<DataLoader wid="ws_x" />);
    fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("a.csv")] } });
    fireEvent.click(screen.getByRole("button", { name: "Thêm bảng" }));
    await waitFor(() => expect(fetchMock.mock.calls[0][0]).toBe("/api/workspaces/ws_x/tables"));
  });
});
