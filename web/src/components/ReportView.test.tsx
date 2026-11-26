import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { LegacyReport, ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { sessionLoaded } from "../store/appSlice";
import { ReportView } from "./ReportView";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), toSVG: vi.fn(async () => "<svg />"), finalize: vi.fn() } })) }));

const source = (id: string): ResultRecord => ({
  id, parent_id: null, question: `Nguồn ${id}`, model_id: "fake", created_at: "", status: "ok", tables_used: [],
  columns: [], rows: [], row_count: 0, truncated: false, ordered: false, sql: null, attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {}, chart_spec: null,
});

const legacy = (record: ResultRecord) => record.report as LegacyReport;
const reportRecord: ResultRecord = {
  ...source("kq_9"), question: "Viết báo cáo", question_type: "report",
  report: {
    title: "Báo cáo đơn hàng", context: "Bối cảnh báo cáo", summary: ["Điểm chính"], summary_source: "facts",
    sections: [
      { heading: "Mục một", text: "Nội dung một", source: "facts", question: "Q1", session_id: "s1", result_id: "kq_1" },
      { heading: "Mục hai", text: "Nội dung hai", source: "llm", question: "Q2", session_id: "s1", result_id: "kq_2" },
    ],
    checks: ["Đối chiếu dữ liệu"], recommendations: ["Theo dõi tiếp"], limitations: [], source: "facts", edited: false,
  },
};

function setup() {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s1", results: [reportRecord] }));
  return render(<Provider store={store}><ReportView record={reportRecord} sid="s1" /></Provider>);
}

describe("ReportView", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "result").mockImplementation(async (_sid, rid) => source(rid));
    vi.spyOn(api, "saveReport").mockImplementation(async (_sid, _rid, body) => ({
      ...reportRecord, report: {
        ...legacy(reportRecord), ...body, edited: true,
        sections: body.sections.map((section) => ({ ...section, source: "user" as const, question: legacy(reportRecord).sections.find((item) => item.result_id === section.result_id)?.question ?? "" })),
      },
    }));
  });

  it("shows no empty context paragraph and tolerates duplicate list lines", () => {
    const duplicate = { ...reportRecord, report: { ...legacy(reportRecord), context: "   ", checks: ["Giống", "Giống"] } };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [duplicate] }));
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { container } = render(<Provider store={store}><ReportView record={duplicate} sid="s1" /></Provider>);
    expect(container.querySelector(".report-context")).toBeNull();
    expect(screen.getAllByText("Giống")).toHaveLength(2);
    expect(error).not.toHaveBeenCalled();
  });

  it("renders report sections and source labels while hiding empty lists", async () => {
    setup();
    expect(screen.getByRole("heading", { name: "Báo cáo đơn hàng" })).toBeInTheDocument();
    expect(screen.getByText("Dữ kiện tự động")).toBeInTheDocument();
    expect(screen.getByText("Đã kiểm số liệu")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Điều cần kiểm chứng" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Giới hạn" })).not.toBeInTheDocument();
    await waitFor(() => expect(api.result).toHaveBeenCalledTimes(2));
  });

  it("edits a heading, removes a section, and preserves its source reference", async () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
    fireEvent.change(screen.getByDisplayValue("Mục một"), { target: { value: "Mục một đã sửa" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Xóa mục" })[1]);
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(api.saveReport).toHaveBeenCalledWith("s1", "kq_9", expect.objectContaining({
      sections: [{ heading: "Mục một đã sửa", text: "Nội dung một", session_id: "s1", result_id: "kq_1" }],
    })));
  });

  it("does not save an empty section heading", async () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
    fireEvent.change(screen.getByDisplayValue("Mục một"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByText("Tiêu đề mục không được để trống")).toBeInTheDocument();
    expect(api.saveReport).not.toHaveBeenCalled();
  });

  it("loads every section result under React.StrictMode instead of staying on the loading text", async () => {
    vi.mocked(api.result).mockImplementation(async (_sid, rid) => ({
      ...source(rid), columns: [{ name: "nhom", duckdb_type: "VARCHAR", kind: "str" }, { name: "so", duckdb_type: "BIGINT", kind: "num" }],
      rows: [["A", 1], ["B", 2]], row_count: 2,
    }));
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [reportRecord] }));
    const { container } = render(<StrictMode><Provider store={store}><ReportView record={reportRecord} sid="s1" /></Provider></StrictMode>);

    await waitFor(() => expect(screen.queryByText(/Đang tải kết quả/)).not.toBeInTheDocument());
    expect(container.querySelectorAll(".report-visual")).toHaveLength(2);
    expect(container.querySelector(".chart, table")).not.toBeNull();
  });
});
