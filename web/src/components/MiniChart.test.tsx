import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import { initialEncoding } from "../chart/initialEncoding";
import { MiniChart } from "./MiniChart";

const seenOnView = vi.hoisted(() => [] as unknown[]);
vi.mock("./ChartView", () => ({ ChartView: ({ id, onView }: { id: string; onView: unknown }) => { seenOnView.push(onView); return <div>chart-{id}</div>; } }));

const record = (overrides: Partial<ResultRecord> = {}): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Doanh thu theo nhóm", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["orders"], columns: [{ name: "nhóm", duckdb_type: "VARCHAR", kind: "str" }, { name: "giá trị", duckdb_type: "DOUBLE", kind: "num" }],
  rows: [["A", 1234.5], ["B", 8]], row_count: 2, truncated: false, ordered: false, sql: "SELECT", attempts: [],
  error: null, plan: null, warnings: [], timings_ms: {}, usage: {}, ...overrides,
});

function view(value = record(), props: { selected?: boolean; onOpen?: (id: string) => void; onResult?: (id: string) => void } = {}) {
  return render(<MiniChart record={value} encoding={initialEncoding(value)} selected={props.selected ?? false}
    onOpen={props.onOpen ?? vi.fn()} onResult={props.onResult ?? vi.fn()} />);
}

describe("MiniChart", () => {
  it("renders a chart button and opens its result", () => {
    const onOpen = vi.fn();
    view(record(), { onOpen });
    fireEvent.click(screen.getByRole("button", { name: "Mở kết quả kq_1" }));
    expect(screen.getByText("chart-kq_1")).toBeInTheDocument();
    expect(onOpen).toHaveBeenCalledWith("kq_1");
  });

  it.each([
    record({ document: { summary: [], tables: [], relations: [], issues: [], conventions: [] } }),
    record({ status: "error", error: "Hỏng" }),
    record({ rows: [], row_count: 0 }),
  ])("does not render for documents, failures, or table encodings", (value) => {
    view(value);
    expect(screen.queryByRole("button", { name: /Mở kết quả/ })).not.toBeInTheDocument();
  });

  it("loads missing rows once without IntersectionObserver", async () => {
    const onResult = vi.fn(() => new Promise<ResultRecord | undefined>(() => undefined));
    const value = record({ rows: undefined, encoding: { chartKind: "barV", channels: { x: { field: "nhóm", aggregate: "none" }, y: { field: "giá trị", aggregate: "none" } }, ordered: false } });
    const rendered = view(value, { onResult });
    await waitFor(() => expect(onResult).toHaveBeenCalledTimes(1));
    rendered.rerender(<MiniChart record={value} encoding={initialEncoding(value)} selected={false} onOpen={vi.fn()} onResult={onResult} />);
    expect(onResult).toHaveBeenCalledTimes(1);
    expect(document.querySelector(".mini-chart .skeleton")).toBeInTheDocument();
  });

  it("keeps the same onView across re-renders so the chart is not embedded again", () => {
    seenOnView.length = 0;
    const value = record();
    const rendered = view(value);
    rendered.rerender(<MiniChart record={value} encoding={initialEncoding(value)} selected={false} onOpen={vi.fn()} onResult={vi.fn()} />);
    expect(seenOnView.length).toBeGreaterThanOrEqual(2);
    expect(new Set(seenOnView).size).toBe(1);
  });

  it("formats KPI values with their field name", () => {
    const value = record({ columns: [{ name: "tổng", duckdb_type: "DOUBLE", kind: "num" }], rows: [[1234.5]], row_count: 1 });
    view(value);
    expect(screen.getByText("tổng")).toBeInTheDocument();
    expect(screen.getByText("1.234,50")).toBeInTheDocument();
  });
});
