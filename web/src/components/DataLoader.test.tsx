import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DataLoader } from "./DataLoader";

function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
const file = (name: string, size = 10) => { const value = new File(["x"], name); Object.defineProperty(value, "size", { value: size }); return value; };

const AI_LABEL = "Để AI đề xuất mô tả cột và quy tắc sau khi tải lên";
const models = [{ id: "m1", label: "Mô hình đám mây", available: true, default: true, hosting: "cloud" as const }, { id: "m2", label: "Mô hình cục bộ", available: true, default: false, hosting: "self_hosted" as const }];
function fillAndCreate() {
  fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Cửa hàng" } });
  fireEvent.change(screen.getByLabelText("Chọn file"), { target: { files: [file("a.csv")] } });
  fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
}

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
    expect(screen.getByText("Kéo thả file vào đây")).toBeInTheDocument();
    expect(screen.getByText("chọn file")).toHaveClass("file-choice");
  });

  it("toggles the dragging class on dragOver, dragLeave and drop", () => {
    render(<DataLoader />);
    const zone = screen.getByTestId("drop-zone");
    expect(zone).not.toHaveClass("dragging");
    fireEvent.dragOver(zone);
    expect(zone).toHaveClass("dragging");
    fireEvent.dragLeave(zone);
    expect(zone).not.toHaveClass("dragging");
    fireEvent.dragOver(zone);
    fireEvent.drop(zone, { dataTransfer: { files: [file("a.csv")] } });
    expect(zone).not.toHaveClass("dragging");
  });

  it("marks the selected tab with aria-selected", () => {
    render(<DataLoader />);
    expect(screen.getByRole("tab", { name: "Tải file" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Dán dữ liệu" })).toHaveAttribute("aria-selected", "false");
    fireEvent.click(screen.getByRole("tab", { name: "Dán dữ liệu" }));
    expect(screen.getByRole("tab", { name: "Dán dữ liệu" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Tải file" })).toHaveAttribute("aria-selected", "false");
  });

  it("accepts two dropped files and submits FormData", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ id: "ws_new", tables: [{}, {}] }, 201));
    render(<DataLoader />);
    fireEvent.change(screen.getByLabelText("Tên workspace"), { target: { value: "Cửa hàng" } });
    fireEvent.drop(screen.getByTestId("drop-zone"), { dataTransfer: { files: [file("a.csv"), file("b.json")] } });
    expect(screen.getByText("a.csv")).toBeInTheDocument();
    expect(screen.getByText("b.json")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: AI_LABEL }));
    fireEvent.click(screen.getByRole("button", { name: "Tạo workspace" }));
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_new/model"));
    const init = fetchMock.mock.calls[0][1];
    const body = init?.body as FormData;
    expect(body.get("name")).toBe("Cửa hàng");
    expect(body.getAll("files")).toHaveLength(2);
    expect(sessionStorage.getItem("viqa.workspace-tab.ws_new")).toBeNull();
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
    fireEvent.click(screen.getByRole("tab", { name: "Dán dữ liệu" }));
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

  it("asks the AI after creating when the box is on, then opens the notes tab", async () => {
    sessionStorage.clear();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => String(input).endsWith("/infer") ? json({ created_at: "", model_id: "m1", tables: [], columns: [], conventions: [] }) : json({ id: "ws_ai", tables: [{}] }, 201));
    render(<DataLoader models={models} selectedModel="m1" />);
    expect(screen.getByRole("checkbox", { name: AI_LABEL })).toBeChecked();
    fillAndCreate();
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_ai/catalog"));
    const infer = fetchMock.mock.calls.find((call) => String(call[0]) === "/api/workspaces/ws_ai/infer");
    expect(infer).toBeDefined();
    expect(JSON.parse(infer?.[1]?.body as string)).toEqual({ model_id: "m1" });
    expect(sessionStorage.getItem("viqa.workspace-tab.ws_ai")).toBeNull();
  });

  it("skips the AI call and opens relations when the box is off", async () => {
    sessionStorage.clear();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ id: "ws_off", tables: [{}] }, 201));
    render(<DataLoader models={models} selectedModel="m1" />);
    fireEvent.click(screen.getByRole("checkbox", { name: AI_LABEL }));
    fillAndCreate();
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_off/model"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(sessionStorage.getItem("viqa.workspace-tab.ws_off")).toBeNull();
  });

  it("still navigates to the notes tab when infer fails", async () => {
    sessionStorage.clear();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => String(input).endsWith("/infer") ? json({ detail: "Mô hình lỗi" }, 502) : json({ id: "ws_err", tables: [{}] }, 201));
    render(<DataLoader models={models} selectedModel="m1" />);
    fillAndCreate();
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_err/catalog"));
    expect(sessionStorage.getItem("viqa.workspace-tab.ws_err")).toBeNull();
  });

  it("warns about cloud models and hides the box when adding tables", () => {
    const { rerender } = render(<DataLoader models={models} selectedModel="m1" />);
    expect(screen.getByText("Lược đồ và vài giá trị mẫu sẽ được gửi tới Mô hình đám mây")).toBeInTheDocument();
    rerender(<DataLoader models={models} selectedModel="m2" />);
    expect(screen.queryByText(/sẽ được gửi tới/)).not.toBeInTheDocument();
    rerender(<DataLoader wid="ws_x" models={models} selectedModel="m1" />);
    expect(screen.queryByRole("checkbox", { name: AI_LABEL })).not.toBeInTheDocument();
  });

  it("embedded has no back link or page frame and Hủy calls onCancel instead of history.back", () => {
    const back = vi.spyOn(history, "back").mockImplementation(() => undefined);
    const cancel = vi.fn();
    const { container } = render(<DataLoader embedded onCancel={cancel} />);
    expect(screen.queryByText("Quay lại")).not.toBeInTheDocument();
    expect(container.querySelector("main")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Hủy" }));
    expect(cancel).toHaveBeenCalledTimes(1);
    expect(back).not.toHaveBeenCalled();
  });
});
