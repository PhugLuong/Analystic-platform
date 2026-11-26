import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { ResultRecord } from "./api/types";
import { makeStore } from "./store";
import { authOff, jsonResponse } from "./test/auth";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), toSVG: vi.fn(async () => "<svg />"), finalize: vi.fn() } })) }));

const schema = { dataset: "Olist", workspace_id: "olist", readonly: true, conventions_vi: [], foreign_keys: [], edited: { tables: [], columns: [] }, tables: [{ name: "orders", row_count: 3, description_vi: "Đơn hàng", primary_key: ["id"], columns: [{ name: "status", duckdb_type: "VARCHAR", kind: "str" }] }] };
const models = [{ id: "fake", label: "Fake", available: true, default: true, hosting: "cloud" as const }];
const source: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Số đơn theo trạng thái", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"],
  columns: [{ name: "trang_thai", duckdb_type: "VARCHAR", kind: "str", computed: false }, { name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }],
  rows: [["delivered", 3]], row_count: 1, truncated: false, ordered: true, sql: "SELECT 1", attempts: [], error: null, warnings: [], plan: null, timings_ms: {}, usage: {},
};
const markdown = "# Đơn hàng giao thành công\n\nPhạm vi dữ liệu.\n\n## Đề xuất quyết định\n\n1. **Giữ nhịp** — Căn cứ: 3 đơn. Hành động: theo dõi. Ưu tiên: Cao.";
const report = { format: "markdown", title: "Đơn hàng giao thành công", markdown, charts: [], checked: { kept: 2, replaced: 0, dropped: 0, decisions: 1 }, source: "llm", edited: false, page: null };
const reportRecord: ResultRecord = { ...source, id: "kq_2", question: "Báo cáo từ trang tổng quan", question_type: "report", report } as ResultRecord;

describe("writing a report from the overview (T60c)", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); window.history.replaceState(null, "", "#/w/olist/s/s1/page"); });

  it("opens the analysis screen and shows the text while the stream is still open", async () => {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({ start(value) { controller = value; } });
    const send = (event: string, data: unknown) => controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
    let listed: ResultRecord[] = [source];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return jsonResponse({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
      if (url === "/api/workspaces/olist/schema") return jsonResponse(schema);
      if (url === "/api/models") return jsonResponse(models);
      if (url === "/api/sessions?workspace_id=olist") return jsonResponse([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 1 }]);
      if (url === "/api/sessions/s1/results") return jsonResponse(listed);
      if (url === "/api/workspaces/olist/pages") return jsonResponse({ pages: [{ id: "p1", title: "Trang tổng quan", position: 0, cards: 0, updated_at: null }] });
      if (url === "/api/workspaces/olist/pages/p1") return jsonResponse({ id: "p1", title: "Trang tổng quan", subtitle: "", updated_at: null, items: [{ id: "c1", kind: "table", width: 3, session_id: "s1", result_id: "kq_1", encoding: { chartKind: "table", channels: {}, ordered: false }, missing: false, result: source }] });
      if (url.includes("/preview")) return jsonResponse({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
      if (url === "/api/sessions/s1/report") return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
      throw new Error(`Unexpected fetch ${url}`);
    });
    render(<Provider store={makeStore()}><App /></Provider>);

    fireEvent.click(await screen.findByRole("button", { name: "Viết báo cáo" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Viết báo cáo" })).getByRole("button", { name: "Viết báo cáo" }));
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url) === "/api/sessions/s1/report")).toBe(true));
    expect(window.location.hash).toBe("#/w/olist/s/s1/page");

    await send("report_plan", { title: "", questions: [], chosen: 1 });
    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/s1"));
    await send("report_writing", { title: "Đơn hàng", charts: [] });
    await send("report_delta", { text: "# Đơn hàng giao thành công\n\nPhạm vi dữ liệu." });
    expect((await screen.findAllByText("Đang viết báo cáo…", {}, { timeout: 8000 })).length).toBeGreaterThan(0);
    expect(await screen.findByRole("heading", { name: "Đơn hàng giao thành công" }, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sửa" })).toBeDisabled();

    listed = [source, reportRecord];
    await send("report", { title: report.title, sections: 0, markdown, checked: report.checked });
    await send("answer", reportRecord);
    await send("end", {});
    controller.close();
    fireEvent.click(await screen.findByRole("button", { name: "Hiện hết" })); // T60f: the record goes on typing first
    expect(await screen.findByRole("button", { name: "Sao chép nội dung" })).toBeEnabled();
    expect(screen.queryByText("Đang viết báo cáo…")).not.toBeInTheDocument();
    expect(window.location.hash).toBe("#/w/olist/s/s1");
  });
});
