import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { makeStore } from "./store";
import { authOff, jsonResponse } from "./test/auth";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const schema = { dataset: "Olist", workspace_id: "olist", readonly: true, conventions_vi: [], foreign_keys: [], edited: { tables: [], columns: [] }, tables: [{ name: "orders", row_count: 3, description_vi: "Đơn hàng", primary_key: ["id"], columns: [{ name: "status", duckdb_type: "VARCHAR", kind: "str" }] }] };
const models = [{ id: "fake", label: "Fake", available: true, default: true, hosting: "cloud" as const }];
const summary = { id: "olist", name: "Olist", origin: "sample", readonly: true, table_count: 1, row_count: 3, created_at: null, has_conventions: false };
const emptyAnswer = `event: end\ndata: {}\n\n`;

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url === "/api/auth/me") return authOff();
    if (url === "/api/health") return jsonResponse({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
    if (url === "/api/workspaces") return jsonResponse([summary]);
    if (url === "/api/workspaces/olist/schema") return jsonResponse(schema);
    if (url === "/api/models") return jsonResponse(models);
    if (url === "/api/workspaces/olist/page") return jsonResponse({ cards: [], layout: [] });
    if (url === "/api/sessions?workspace_id=olist") return jsonResponse([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 0 }]);
    if (url === "/api/sessions" && init?.method === "POST") return jsonResponse({ session_id: "s1" });
    if (url.includes("/preview")) return jsonResponse({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
    if (url.endsWith("/ask")) return new Response(emptyAnswer, { headers: { "Content-Type": "text/event-stream" } });
    if (url.includes("/results")) return jsonResponse([]);
    throw new Error(`Unexpected fetch ${url}`);
  });
}
function renderApp(hash: string) { window.history.replaceState(null, "", hash); return render(<Provider store={makeStore()}><App /></Provider>); }
const asks = (fetchMock: ReturnType<typeof mockApi>) => fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/ask"));
const pend = (value: Record<string, unknown>) => sessionStorage.setItem("viqa.pending-ask", JSON.stringify(value));

describe("App home and pending ask", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); window.history.replaceState(null, "", "#/"); });

  it("asks the pending question exactly once, even after a re-render, and clears the key", async () => {
    const fetchMock = mockApi();
    pend({ wid: "olist", question: "Số đơn theo trạng thái?", at: Date.now() });
    renderApp("#/w/olist");
    await waitFor(() => expect(asks(fetchMock)).toHaveLength(1));
    expect(JSON.parse(String(asks(fetchMock)[0][1]?.body))).toMatchObject({ question: "Số đơn theo trạng thái?", model_id: "fake" });
    expect(sessionStorage.getItem("viqa.pending-ask")).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(asks(fetchMock)).toHaveLength(1);
    expect(localStorage.getItem("viqa.last-workspace")).toBe("olist");
  });

  it("drops a pending ask for another workspace without asking", async () => {
    const fetchMock = mockApi();
    pend({ wid: "ws_other", question: "Không hỏi", at: Date.now() });
    renderApp("#/w/olist");
    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/s1"));
    await waitFor(() => expect(sessionStorage.getItem("viqa.pending-ask")).toBeNull());
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(asks(fetchMock)).toHaveLength(0);
  });

  it("drops a pending ask older than 2 minutes without asking", async () => {
    const fetchMock = mockApi();
    pend({ wid: "olist", question: "Quá hạn", at: Date.now() - 3 * 60 * 1000 });
    renderApp("#/w/olist");
    await waitFor(() => expect(sessionStorage.getItem("viqa.pending-ask")).toBeNull());
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(asks(fetchMock)).toHaveLength(0);
  });

  it("goes from the home page to the workspace and asks the typed question", async () => {
    const fetchMock = mockApi();
    renderApp("#/");
    await screen.findByRole("link", { name: "Olist" });
    fireEvent.change(screen.getByRole("textbox", { name: "Câu hỏi" }), { target: { value: "Doanh thu?" } });
    fireEvent.click(screen.getByRole("button", { name: "Gửi câu hỏi" }));
    await waitFor(() => expect(asks(fetchMock)).toHaveLength(1));
    expect(JSON.parse(String(asks(fetchMock)[0][1]?.body)).question).toBe("Doanh thu?");
  });

  it("#/new shows the home page with the create dialog; Escape closes it and returns to #/", async () => {
    mockApi();
    renderApp("#/new");
    expect(await screen.findByRole("dialog", { name: "Tạo workspace mới" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Sẵn sàng khám phá dữ liệu");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(window.location.hash).toBe("#/"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});
