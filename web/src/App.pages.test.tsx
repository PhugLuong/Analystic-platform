import { render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { makeStore } from "./store";
import { authOff, jsonResponse } from "./test/auth";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), toSVG: vi.fn(async () => "<svg />"), finalize: vi.fn() } })) }));

const schema = { dataset: "Olist", workspace_id: "olist", readonly: true, conventions_vi: [], foreign_keys: [], edited: { tables: [], columns: [] }, tables: [{ name: "orders", row_count: 3, description_vi: "Đơn hàng", primary_key: ["id"], columns: [{ name: "status", duckdb_type: "VARCHAR", kind: "str" }] }] };
const models = [{ id: "fake", label: "Fake", available: true, default: true, hosting: "cloud" as const }];
const list = [
  { id: "p1", title: "Doanh thu", position: 0, cards: 0, updated_at: null },
  { id: "p2", title: "Khách hàng", position: 1, cards: 0, updated_at: null },
];

describe("opening the remembered page (T60e)", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); window.history.replaceState(null, "", "#/w/olist/s/s1/page"); });

  function mockServer() {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return jsonResponse({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
      if (url === "/api/workspaces/olist/schema") return jsonResponse(schema);
      if (url === "/api/models") return jsonResponse(models);
      if (url === "/api/sessions?workspace_id=olist") return jsonResponse([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 0 }]);
      if (url === "/api/sessions/s1/results") return jsonResponse([]);
      if (url === "/api/workspaces/olist/pages") return jsonResponse({ pages: list });
      const match = /^\/api\/workspaces\/olist\/pages\/(p\d)$/.exec(url);
      if (match) return jsonResponse({ id: match[1], title: list.find((entry) => entry.id === match[1])!.title, subtitle: "", updated_at: null, items: [] });
      if (url.includes("/preview")) return jsonResponse({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
      throw new Error(`Unexpected fetch ${url}`);
    });
  }
  const opened = () => vi.mocked(fetch).mock.calls.map(([url]) => String(url)).filter((url) => /\/pages\/p\d$/.test(url));

  it("opens page 2 when its id is remembered", async () => {
    localStorage.setItem("viqa.active-page.olist", "p2");
    mockServer();
    render(<Provider store={makeStore()}><App /></Provider>);
    const strip = await screen.findByRole("tablist", { name: "Trang tổng quan" });
    await waitFor(() => expect(within(strip).getByRole("tab", { name: "Khách hàng" })).toHaveAttribute("aria-selected", "true"));
    expect(opened()).toEqual(["/api/workspaces/olist/pages/p2"]);
  });

  it("falls back to the first page when the remembered one is gone", async () => {
    localStorage.setItem("viqa.active-page.olist", "p9");
    mockServer();
    render(<Provider store={makeStore()}><App /></Provider>);
    const strip = await screen.findByRole("tablist", { name: "Trang tổng quan" });
    await waitFor(() => expect(within(strip).getByRole("tab", { name: "Doanh thu" })).toHaveAttribute("aria-selected", "true"));
    expect(opened()).toEqual(["/api/workspaces/olist/pages/p1"]);
  });
});
