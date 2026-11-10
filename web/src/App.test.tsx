import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { makeStore } from "./store";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const schema = { dataset: "Olist", conventions_vi: [], foreign_keys: [], tables: [{ name: "orders", row_count: 3, description_vi: "Đơn hàng", primary_key: ["id"], columns: [{ name: "status", duckdb_type: "VARCHAR", kind: "str" }] }] };
const models = [{ id: "fake", label: "Fake", available: true, default: true }, { id: "off", label: "Offline", available: false, default: false }];
const answer = { id: "kq_1", question: "Số đơn theo trạng thái", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"], columns: [{ name: "trang_thai", duckdb_type: "VARCHAR", kind: "str", computed: false }, { name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }], rows: [["delivered", 3]], row_count: 1, truncated: false, ordered: true, sql: "SELECT status, COUNT(*) FROM orders GROUP BY 1", attempts: [], error: null, timings_ms: {}, usage: {} };

function json(data: unknown, status = 200): Response { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
function stream(): Response {
  const text = [
    `event: schema\ndata: {"tables":["orders"]}\n\n`,
    `event: sql\ndata: {"sql":"SELECT","attempt":0}\n\n`,
    `event: result\ndata: {"row_count":1,"elapsed_ms":2}\n\n`,
    `event: answer\ndata: ${JSON.stringify(answer)}\n\n`,
    `event: end\ndata: {}\n\n`,
  ].join("");
  return new Response(text, { headers: { "Content-Type": "text/event-stream" } });
}

function mockApi(ask: () => Response = stream) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
    if (url === "/api/schema") return json(schema);
    if (url === "/api/models") return json(models);
    if (url === "/api/sessions" && init?.method === "POST") return json({ session_id: "new-session" });
    if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
    if (url.endsWith("/ask")) return ask();
    if (url.includes("/results")) return json([]);
    throw new Error(`Unexpected fetch ${url}`);
  });
}

function renderApp() { return render(<Provider store={makeStore()}><App /></Provider>); }

describe("App", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); });

  it("sends a sample, creates kq_1 and changes chart locally", async () => {
    const fetchMock = mockApi();
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect((await screen.findAllByText("kq_1")).length).toBeGreaterThan(0);
    expect(screen.getByText("Sinh SQL và kiểm an toàn")).toBeInTheDocument();
    const calls = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Cột đứng" }));
    expect(fetchMock).toHaveBeenCalledTimes(calls);
  });

  it("disables unavailable models", async () => {
    mockApi(); renderApp();
    const option = await screen.findByRole("option", { name: /Offline.*Chưa cấu hình/ });
    expect(option).toBeDisabled();
  });

  it("shows the specific message for HTTP 409", async () => {
    mockApi(() => json({ detail: "no" }, 409)); renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect(await screen.findByText("Mô hình chưa được cấu hình trên máy chủ")).toBeInTheDocument();
  });

  it("creates a new session when a stored session returns 404", async () => {
    sessionStorage.setItem("viqa.sid", "old");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: false });
      if (url === "/api/schema") return json(schema);
      if (url === "/api/models") return json(models);
      if (url.includes("/api/sessions/old/results")) return json({ detail: "missing" }, 404);
      if (url === "/api/sessions" && init?.method === "POST") return json({ session_id: "replacement" });
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [] });
      throw new Error(url);
    });
    renderApp();
    await waitFor(() => expect(sessionStorage.getItem("viqa.sid")).toBe("replacement"));
    expect(fetchMock).toHaveBeenCalledWith("/api/sessions", { method: "POST" });
  });
});
