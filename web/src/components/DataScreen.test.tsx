import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ResultRecord, WorkspaceSchema } from "../api/types";
import { makeStore } from "../store";
import { bootstrapped, questionStarted, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { DataScreen } from "./DataScreen";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const columns = [
  { name: "id", duckdb_type: "BIGINT", kind: "num" as const, description_vi: "Mã" },
  { name: "name", duckdb_type: "VARCHAR", kind: "str" as const, description_vi: "Tên" },
];
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] }, foreign_keys: [],
  tables: [
    { name: "orders", row_count: 120, description_vi: "Đơn hàng", primary_key: ["id"], columns },
    { name: "items", row_count: 2, description_vi: "Dòng đơn hàng", primary_key: ["id"], columns },
  ],
};
const result = (overrides: Partial<ResultRecord> = {}): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Số đơn theo trạng thái", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["orders"], columns: [{ name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }], rows: [[42]],
  row_count: 1, truncated: false, ordered: true, sql: "SELECT COUNT(*) FROM orders", attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {}, ...overrides,
});

function setup(origin: "upload" | "sample" = "upload") {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 2, fake_llm: false }, schema, models: [] }));
  const onSource = vi.fn(); const onResult = vi.fn();
  const view = render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} flowOpen={false} onFlowOpenChange={vi.fn()} onSchemaReload={vi.fn()} onSource={onSource} onResult={onResult} /></Provider>);
  return { store, onSource, onResult, ...view };
}

describe("DataScreen", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ name: "orders", row_count: 120, columns, rows: [] }), { headers: { "Content-Type": "application/json" } }));
  });

  it("starts on data, follows result views and running questions, without changing view on a manual tab click", async () => {
    const { store } = setup();
    const dataTab = screen.getByRole("tab", { name: "Dữ liệu" });
    const analysisTab = screen.getByRole("tab", { name: "Phân tích" });
    expect(dataTab).toHaveAttribute("aria-selected", "true");

    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(viewResult("kq_1"));
    await waitFor(() => expect(analysisTab).toHaveAttribute("aria-selected", "true"));

    fireEvent.click(dataTab);
    expect(store.getState().app.view).toEqual({ kind: "result", id: "kq_1" });
    expect(dataTab).toHaveAttribute("aria-selected", "true");

    store.dispatch(questionStarted("Câu hỏi mới"));
    await waitFor(() => expect(analysisTab).toHaveAttribute("aria-selected", "true"));
  });

  it("selects table chips and loads the chosen source", () => {
    const { store, onSource } = setup();
    const chips = screen.getByRole("group", { name: "Bảng dữ liệu" });
    expect(within(chips).getAllByRole("button")).toHaveLength(2);
    expect(within(chips).getByRole("button", { name: "orders · 120" })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(within(chips).getByRole("button", { name: "items · 2" }));
    expect(store.getState().app.view).toEqual({ kind: "source", table: "items" });
    expect(onSource).toHaveBeenCalledWith("items");
    expect(within(chips).getByRole("button", { name: "items · 2" })).toHaveAttribute("aria-pressed", "true");
  });

  it("offers adding data only for uploaded workspaces", () => {
    const upload = setup("upload");
    expect(screen.getByRole("link", { name: "Thêm dữ liệu" })).toHaveAttribute("href", "#/w/ws_x/add");
    upload.unmount();
    setup("sample");
    expect(screen.queryByRole("link", { name: "Thêm dữ liệu" })).not.toBeInTheDocument();
  });
});
