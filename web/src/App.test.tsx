import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { ResultRecord } from "./api/types";
import { defaultEncoding } from "./chart/defaultEncoding";
import { ResultBody } from "./components/ResultParts";
import { makeStore } from "./store";
import { authOff } from "./test/auth";
import { sessionLoaded } from "./store/appSlice";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const schema = { dataset: "Olist", conventions_vi: [], foreign_keys: [], tables: [{ name: "orders", row_count: 3, description_vi: "Đơn hàng", primary_key: ["id"], columns: [{ name: "status", duckdb_type: "VARCHAR", kind: "str" }] }] };
const models = [{ id: "fake", label: "Fake", available: true, default: true, hosting: "cloud" as const }, { id: "off", label: "Offline", available: false, default: false, hosting: "self_hosted" as const }];
const answer: ResultRecord = { id: "kq_1", parent_id: null, question: "Số đơn theo trạng thái", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"], columns: [{ name: "trang_thai", duckdb_type: "VARCHAR", kind: "str", computed: false }, { name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }], rows: [["delivered", 3]], row_count: 1, truncated: false, ordered: true, sql: "SELECT status, COUNT(*) FROM orders GROUP BY 1", attempts: [{ sql: "SELECT status, COUNT(*) FROM orders GROUP BY 1", stage: "initial", error: null, safety_rejected: false }], error: null, warnings: [], plan: null, timings_ms: {}, usage: {} };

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
    if (url === "/api/auth/me") return authOff();
    if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
    if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
    if (url === "/api/models") return json(models);
    if (url === "/api/sessions?workspace_id=olist") return json([{ id: "new-session", workspace_id: "olist", title: "Phiên mới", created_at: "", updated_at: "", result_count: 0 }]);
    if (url === "/api/sessions" && init?.method === "POST") return json({ session_id: "new-session" });
    if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
    if (url.endsWith("/ask")) return ask();
    if (url.includes("/results")) return json([]);
    throw new Error(`Unexpected fetch ${url}`);
  });
}

function renderApp(hash = "#/w/olist") { window.history.replaceState(null, "", hash); return render(<Provider store={makeStore()}><App /></Provider>); }
function resultBody(record: ResultRecord) {
  return <ResultBody key={record.id} record={record} encoding={defaultEncoding(record.columns, record.rows ?? [], record.ordered)}
    onEncoding={() => undefined} showEncoding onView={() => undefined} />;
}

describe("App", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); vi.restoreAllMocks(); window.history.replaceState(null, "", "#/w/olist"); });

  it("sends a sample, creates kq_1 and changes chart locally", async () => {
    const fetchMock = mockApi();
    renderApp();
    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/new-session"));
    expect(sessionStorage.getItem("viqa.sid.olist")).toBeNull();
    expect(screen.getByRole("link", { name: "ViSight" })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect((await screen.findAllByText("kq_1")).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Đã chạy \d+ bước/ }));
    expect(screen.getByText("Sinh SQL và kiểm an toàn")).toBeInTheDocument();
    const calls = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Tùy chỉnh biểu đồ" }));
    fireEvent.click(screen.getByRole("button", { name: "Cột đứng" }));
    expect(fetchMock).toHaveBeenCalledTimes(calls);
  });

  it("adds a stored result whose rows are not loaded yet as a chart card", async () => {
    const summary: ResultRecord = { ...answer, rows: undefined };
    const saved: unknown[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
      if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
      if (url === "/api/models") return json(models);
      if (url === "/api/sessions?workspace_id=olist") return json([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 1 }]);
      if (url === "/api/workspaces/olist/page" && init?.method === "PUT") { const body = JSON.parse(String(init.body)); saved.push(body); return json({ ...body, updated_at: "now", items: body.items.map((item: object) => ({ ...item, missing: false, result: answer })) }); }
      if (url === "/api/workspaces/olist/page") return json({ title: "Trang tổng quan", subtitle: "", items: [], updated_at: null });
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
      if (url === "/api/sessions/s1/results/kq_1") return json(answer);
      if (url === "/api/sessions/s1/results") return json([summary]);
      throw new Error(`Unexpected fetch ${url}`);
    });
    renderApp("#/w/olist/s/s1");
    const add = await screen.findByRole("button", { name: "Thêm vào Tổng quan" });
    await waitFor(() => expect(add).toBeEnabled());
    fireEvent.click(add);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect((saved[0] as { items: Array<{ kind: string }> }).items[0].kind).toBe("chart");
  });

  it("asks back with choices, opens no tab, and sends the picked choice with no_clarify and no parent_id", async () => {
    const choices = ["Khách hàng nào có số đơn nhiều nhất?", "Khách hàng nào có doanh thu cao nhất?", "Khách hàng nào mua lại nhiều nhất?"];
    const clarify: ResultRecord = { ...answer, id: "kq_1", question: "Khách hàng tốt nhất là ai?", status: "clarify", columns: [], rows: [], row_count: 0, sql: null, attempts: [], plan: { in_scope: true, question_type: "clarify", scope_reason: "Bạn muốn xếp theo tiêu chí nào?", intent: "", answer_shape: "other", tables: [], suggestions: choices } };
    let asks = 0;
    const fetchMock = mockApi(() => {
      asks += 1;
      const record = asks === 1 ? clarify : { ...answer, id: "kq_2" };
      return new Response(`event: answer
data: ${JSON.stringify(record)}

event: end
data: {}

`, { headers: { "Content-Type": "text/event-stream" } });
    });
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect((await screen.findAllByText("Bạn muốn xếp theo tiêu chí nào?")).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /^Khách hàng nào/ })).toHaveLength(3);
    expect(within(screen.getByRole("tablist", { name: "Kết quả đang mở" })).getAllByRole("tab")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: choices[1] }));
    await waitFor(() => expect(asks).toBe(2));
    const bodies = fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/ask")).map(([, init]) => JSON.parse(String(init?.body)) as Record<string, unknown>);
    expect(bodies[0]).not.toHaveProperty("no_clarify");
    expect(bodies[1]).toMatchObject({ question: choices[1], no_clarify: true });
    expect(bodies[1]).not.toHaveProperty("parent_id");
  });

  it("disables unavailable models", async () => {
    mockApi(); renderApp();
    const option = await screen.findByRole("option", { name: /Offline.*Chưa cấu hình/ });
    expect(option).toBeDisabled();
  });

  it("shows the specific message for HTTP 409", async () => {
    mockApi(() => json({ detail: "Mô hình chưa sẵn sàng" }, 409)); renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect(await screen.findByText("Mô hình chưa được cấu hình trên máy chủ")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Thử lại" })).toBeInTheDocument();
  });

  it("does not offer retry when the answer is blocked", async () => {
    const blocked = { ...answer, status: "blocked", rows: [], row_count: 0, error: "chỉ đọc" };
    mockApi(() => new Response([
      `event: sql\ndata: {"sql":"DELETE","attempt":0}\n\n`,
      `event: error\ndata: {"message":"chỉ đọc","safety":true}\n\n`,
      `event: answer\ndata: ${JSON.stringify(blocked)}\n\n`,
      `event: end\ndata: {}\n\n`,
    ].join("")));
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
    expect(await screen.findByText("Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Thử lại" })).not.toBeInTheDocument();
  });

  it("shows out-of-scope guidance without a chart and labels the branch", () => {
    const outside = { ...answer, status: "out_of_scope" as const, rows: [], row_count: 0, sql: null,
      plan: { in_scope: false, scope_reason: "Không có dữ liệu chính sách", intent: "", answer_shape: "other" as const, tables: [] } };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "sid", results: [outside] }));
    const { container } = render(<Provider store={store}>{resultBody(outside)}</Provider>);
    expect(screen.getByText("Câu hỏi nằm ngoài phạm vi dữ liệu")).toBeInTheDocument();
    expect(screen.getByText("Không có dữ liệu chính sách")).toBeInTheDocument();
    expect(container.querySelector(".chart-view")).not.toBeInTheDocument();
  });

  it("renders shape warnings below the result heading", () => {
    const warned = { ...answer, warnings: ["Kết quả vẫn có nhiều dòng"] };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "sid", results: [warned] }));
    render(<Provider store={store}>{resultBody(warned)}</Provider>);
    expect(screen.getByText("Kết quả vẫn có nhiều dòng")).toBeInTheDocument();
  });

  it("resets the table page when switching result records", async () => {
    const long = { ...answer, rows: Array.from({ length: 150 }, (_, index) => [`s${index}`, index]), row_count: 150 };
    const short = { ...answer, id: "kq_2", rows: [["a", 1], ["b", 2], ["c", 3]], row_count: 3 };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "sid", results: [long, short] }));
    const { container, rerender } = render(<Provider store={store}>{resultBody(long)}</Provider>);

    fireEvent.click(screen.getByRole("button", { name: "Sau" }));
    expect(container.querySelector("tbody td")?.textContent).toBe("101");
    expect(screen.getByText("Trang 2")).toBeInTheDocument();
    rerender(<Provider store={store}>{resultBody(short)}</Provider>);

    await waitFor(() => expect(screen.queryByText("Trang 2")).not.toBeInTheDocument());
    expect(container.querySelectorAll("tbody tr")).toHaveLength(3);
    expect(container.querySelector("tbody td")?.textContent).toBe("1");
  });

  it("redirects a missing session to the newest session and shows a notice", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: false });
      if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
      if (url === "/api/models") return json(models);
      if (url === "/api/sessions?workspace_id=olist") return json([{ id: "replacement", workspace_id: "olist", title: "Còn lại", created_at: "", updated_at: "", result_count: 0 }]);
      if (url.includes("/api/sessions/replacement/results")) return json([]);
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [] });
      throw new Error(url);
    });
    renderApp("#/w/olist/s/missing");
    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/replacement"));
    expect(await screen.findByText("Phiên không còn tồn tại")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith("/api/sessions", expect.objectContaining({ method: "POST" }));
  });

  it("creates a session for the current uploaded workspace", async () => {
    let created = false;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return json({ status: "ok", dataset: "Shop", tables: 1, fake_llm: false });
      if (url === "/api/workspaces/ws_x/schema") return json({ ...schema, dataset: "Shop", workspace_id: "ws_x", readonly: false, edited: { tables: [], columns: [] } });
      if (url === "/api/models") return json(models);
      if (url === "/api/sessions?workspace_id=ws_x") return json(created ? [{ id: "sid-x", workspace_id: "ws_x", title: "Phiên mới", created_at: "", updated_at: "", result_count: 0 }] : []);
      if (url === "/api/sessions" && init?.method === "POST") { created = true; return json({ session_id: "sid-x", workspace_id: "ws_x" }); }
      if (url.includes("/api/sessions/sid-x/results")) return json([]);
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [] });
      throw new Error(url);
    });
    renderApp("#/w/ws_x");
    await waitFor(() => expect(window.location.hash).toBe("#/w/ws_x/s/sid-x"));
    expect(sessionStorage.getItem("viqa.sid.ws_x")).toBeNull();
    expect(fetchMock).toHaveBeenCalledWith("/api/sessions", expect.objectContaining({ body: JSON.stringify({ workspace_id: "ws_x" }) }));
    expect(await screen.findByText(/Mô hình Fake chạy trên đám mây/)).toBeInTheDocument();
    expect(screen.getByText(/Hỏi bất cứ điều gì về dữ liệu của bạn/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Số đơn theo trạng thái" })).not.toBeInTheDocument();
  });

  it("shows the add-data page inside the workspace frame with a breadcrumb header", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/workspaces/ws_x/schema") return json({ ...schema, dataset: "Shop", workspace_id: "ws_x", readonly: false, edited: { tables: [], columns: [] } });
      throw new Error(url);
    });
    const { container } = renderApp("#/w/ws_x/add");
    expect(await screen.findByRole("heading", { name: "Thêm bảng" })).toBeInTheDocument();
    const frame = container.querySelector(".app-shell") as HTMLElement;
    expect(frame.querySelector(".rail")).not.toBeNull();
    const header = frame.querySelector(".topbar") as HTMLElement;
    expect(within(header).getByText("Shop")).toBeInTheDocument();
    expect(within(header).getByText("Thêm dữ liệu")).toBeInTheDocument();
    expect(container.querySelector(".standalone-shell")).toBeNull();
    expect(container.querySelector(".screen-head")).toBeNull();
  });

  it("shows the model screen without the assistant", async () => {
    mockApi();
    renderApp("#/w/olist/s/new-session/model");

    expect((await screen.findAllByText("Mô hình")).find((node) => node.getAttribute("title"))).toHaveAttribute("title", "Quan hệ giữa các bảng trong workspace");
    expect(screen.queryByRole("heading", { name: "Mô hình" })).not.toBeInTheDocument();
    expect(document.querySelector(".assistant")).not.toBeInTheDocument();
  });

  it("preserves the selected screen while resolving a workspace session", async () => {
    mockApi();
    renderApp("#/w/olist/model");

    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/new-session/model"));
    expect((await screen.findAllByText("Mô hình")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: "Mô hình" })).not.toBeInTheDocument();
  });

  it("shows notes on the catalog screen without the assistant", async () => {
    mockApi();
    renderApp("#/w/olist/s/new-session/catalog");

    expect(await screen.findByText("Ý nghĩa của bảng, cột và quy tắc nghiệp vụ giúp trợ lý trả lời đúng.")).toBeInTheDocument();
    expect(document.querySelector(".screen-head")).toBeNull();
    expect(screen.getByText("Workspace mẫu chỉ đọc.")).toBeInTheDocument();
    expect(document.querySelector(".assistant")).not.toBeInTheDocument();
  });

  it("shows the page empty state with the assistant", async () => {
    mockApi();
    renderApp("#/w/olist/s/new-session/page");

    expect(await screen.findByRole("heading", { name: "Trang tổng quan" })).toBeInTheDocument();
    expect(screen.getByText(/Chưa có biểu đồ nào/)).toBeInTheDocument();
    expect(document.querySelector(".assistant")).toBeInTheDocument();
  });

  it("opens an assistant result from Page View on the data screen of the same session", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
      if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
      if (url === "/api/models") return json(models);
      if (url === "/api/sessions?workspace_id=olist") return json([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 1 }]);
      if (url === "/api/sessions/s1/results") return json([answer]);
      if (url === "/api/workspaces/olist/page") return json({ title: "Trang tổng quan", subtitle: "", items: [], updated_at: null });
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
      throw new Error(`Unexpected fetch ${url}`);
    });
    renderApp("#/w/olist/s/s1/page");

    fireEvent.click(await screen.findByTestId("question-bubble"));
    await waitFor(() => expect(window.location.hash).toBe("#/w/olist/s/s1"));
  });

  it.each([
    ["a 400 refusal", () => json({ detail: "Kết quả kq_1 không dùng được" }, 400), "Kết quả kq_1 không dùng được"],
    ["a 409 refusal", () => json({ detail: "Phiên đã đủ 3 kết quả, hãy tạo phiên mới" }, 409), "Phiên đã đủ 3 kết quả, hãy tạo phiên mới"],
    ["a network failure", () => { throw new TypeError("Failed to fetch"); }, "Failed to fetch"],
  ])("stays on Page View and shows the error when writing a report fails with %s", async (_label, reply, message) => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") return authOff();
      if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
      if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
      if (url === "/api/models") return json(models);
      if (url === "/api/sessions?workspace_id=olist") return json([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: 1 }]);
      if (url === "/api/sessions/s1/results") return json([answer]);
      if (url === "/api/sessions/s1/report") return reply();
      if (url === "/api/workspaces/olist/page") return json({ title: "Trang tổng quan", subtitle: "", updated_at: null, items: [{ id: "c1", kind: "table", width: 3, session_id: "s1", result_id: "kq_1", encoding: { chartKind: "table", channels: {}, ordered: false }, missing: false, result: answer }] });
      if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
      throw new Error(`Unexpected fetch ${url}`);
    });
    renderApp("#/w/olist/s/s1/page");

    fireEvent.click(await screen.findByRole("button", { name: "Viết báo cáo" }));
    const dialog = screen.getByRole("dialog", { name: "Viết báo cáo" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Viết báo cáo" }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(window.location.hash).toBe("#/w/olist/s/s1/page");
    expect(screen.getByRole("heading", { name: "Trang tổng quan" })).toBeInTheDocument();
  });

  describe("Thử lại repeats the exact failed request", () => {
    type Call = { url: string; body: Record<string, unknown> };
    function retryApi(results: ResultRecord[], failing: (url: string, n: number) => boolean) {
      const calls: Call[] = [];
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
        const url = String(input);
        if (url === "/api/auth/me") return authOff();
        if (url === "/api/health") return json({ status: "ok", dataset: "Olist", tables: 1, fake_llm: true });
        if (url === "/api/workspaces/olist/schema") return json({ ...schema, workspace_id: "olist", readonly: true, edited: { tables: [], columns: [] } });
        if (url === "/api/models") return json(models);
        if (url === "/api/sessions?workspace_id=olist") return json([{ id: "s1", workspace_id: "olist", title: "Phiên", created_at: "", updated_at: "", result_count: results.length }]);
        if (url === "/api/sessions/s1/results") return json(results);
        if (url === "/api/workspaces/olist/page") return json({ title: "Trang tổng quan", subtitle: "", updated_at: null, items: [{ id: "c1", kind: "table", width: 3, session_id: "s1", result_id: "kq_1", encoding: { chartKind: "table", channels: {}, ordered: false }, missing: false, result: answer }] });
        if (url.includes("/preview")) return json({ name: "orders", row_count: 3, columns: schema.tables[0].columns, rows: [["delivered"]] });
        if (url.endsWith("/ask") || url.endsWith("/report")) {
          calls.push({ url, body: JSON.parse(String(init?.body)) as Record<string, unknown> });
          const n = calls.filter((call) => call.url === url).length;
          return failing(url, n) ? json({ detail: "Máy chủ lỗi" }, 500) : stream();
        }
        throw new Error(`Unexpected fetch ${url}`);
      });
      return calls;
    }
    const retryButton = () => screen.findByRole("button", { name: "Thử lại" });

    it("keeps parent_id of a follow-up question", async () => {
      const calls = retryApi([{ ...answer, id: "kq_2", parent_id: "kq_1" }], (_url, n) => n === 1);
      renderApp("#/w/olist/s/s1");
      fireEvent.click(await screen.findByRole("button", { name: "Hỏi lại" }));
      fireEvent.click(await retryButton());
      await waitFor(() => expect(calls).toHaveLength(2));
      expect(calls[0].body).toMatchObject({ question: answer.question, parent_id: "kq_1" });
      expect(calls[1].url).toBe(calls[0].url);
      expect(calls[1].body).toMatchObject({ question: answer.question, parent_id: "kq_1" });
    });

    it("keeps no_clarify of a choice picked from a clarify answer", async () => {
      const choice = "Khách hàng nào có số đơn nhiều nhất?";
      const clarify: ResultRecord = { ...answer, id: "kq_1", question: "Khách hàng tốt nhất là ai?", status: "clarify", columns: [], rows: [], row_count: 0, sql: null, attempts: [], plan: { in_scope: true, question_type: "clarify", scope_reason: "Bạn muốn xếp theo tiêu chí nào?", intent: "", answer_shape: "other", tables: [], suggestions: [choice] } };
      const calls = retryApi([clarify], (_url, n) => n === 1);
      renderApp("#/w/olist/s/s1");
      fireEvent.click(await screen.findByRole("button", { name: choice }));
      fireEvent.click(await retryButton());
      await waitFor(() => expect(calls).toHaveLength(2));
      expect(calls[0].body).toMatchObject({ question: choice, no_clarify: true });
      expect(calls[1].body).toMatchObject({ question: choice, no_clarify: true });
      expect(calls[1].body).not.toHaveProperty("parent_id");
    });

    it("calls /report again with the same body after a report failure", async () => {
      const calls = retryApi([answer], (url, n) => url.endsWith("/report") && n === 1);
      renderApp("#/w/olist/s/s1/page");
      fireEvent.click(await screen.findByRole("button", { name: "Viết báo cáo" }));
      fireEvent.click(within(screen.getByRole("dialog", { name: "Viết báo cáo" })).getByRole("button", { name: "Viết báo cáo" }));
      fireEvent.click(await retryButton());
      await waitFor(() => expect(calls).toHaveLength(2));
      expect(calls.map((call) => call.url)).toEqual(["/api/sessions/s1/report", "/api/sessions/s1/report"]);
      expect(calls[1].body).toEqual(calls[0].body);
      expect(calls[0].body).toHaveProperty("cards");
    });

    it("sends a plain question without parent_id or no_clarify", async () => {
      const calls = retryApi([], (_url, n) => n === 1);
      renderApp("#/w/olist/s/s1");
      fireEvent.click(await screen.findByRole("button", { name: "Số đơn theo trạng thái" }));
      fireEvent.click(await retryButton());
      await waitFor(() => expect(calls).toHaveLength(2));
      expect(calls[1].body).toMatchObject({ question: "Số đơn theo trạng thái" });
      expect(calls[1].body).not.toHaveProperty("parent_id");
      expect(calls[1].body).not.toHaveProperty("no_clarify");
    });
  });
});
