import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { DataDocument, ResultRecord } from "../api/types";
import { ResultBody, StatusCard } from "./ResultParts";

const document_: DataDocument = {
  summary: ["Tóm tắt"], issues: [], relations: [], conventions: [],
  tables: [{ name: "orders", description: "", row_count: 2, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns: [] }],
};
const base: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Hỏi", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"],
  columns: [{ name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [[1]], row_count: 1, truncated: false, ordered: false,
  sql: null, attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
};
const props = { encoding: { chartKind: "table" as const, channels: {}, ordered: false }, onEncoding: vi.fn(), showEncoding: false, onShowEncoding: vi.fn(), onView: vi.fn() };

describe("ResultBody", () => {
  it("shows only the data document, without chart customization or SQL tab, for describe records", () => {
    render(<ResultBody {...props} record={{ ...base, question_type: "describe", document: document_ }} />);
    expect(screen.getByText("Tổng quan")).toBeInTheDocument();
    expect(screen.queryByText("Tùy chỉnh biểu đồ")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "SQL" })).not.toBeInTheDocument();
  });

  it("keeps chart customization for ordinary analysis records", () => {
    render(<ResultBody {...props} record={base} />);
    expect(screen.getByText("Tùy chỉnh biểu đồ")).toBeInTheDocument();
  });

  it("shows a facts insight above the chart for an ordinary successful record", () => {
    const { container } = render(<ResultBody {...props} record={{ ...base, insight: "Doanh thu đạt 42 triệu.", insight_source: "facts" }} />);
    const insight = container.querySelector(".insight-text");
    expect(insight).not.toBeNull();
    expect(insight).toHaveTextContent("Số liệu chính");
    expect(insight).toHaveTextContent("Doanh thu đạt 42 triệu.");
    expect(insight!.compareDocumentPosition(screen.getByText("Tùy chỉnh biểu đồ")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("StatusCard out of scope", () => {
  it("no longer hardcodes Olist and lists suggestions when present", () => {
    const { container } = render(<StatusCard status="out_of_scope" error={null} sql={null} scopeReason="Không liên quan" suggestions={["Doanh thu theo tháng?"]} />);
    expect(container.textContent).not.toContain("Olist");
    expect(screen.getByText("Hệ thống chỉ trả lời từ các bảng trong workspace này.")).toBeInTheDocument();
    expect(screen.getByText("Bạn có thể hỏi:")).toBeInTheDocument();
    expect(screen.getByText("Doanh thu theo tháng?")).toBeInTheDocument();
  });

  it("omits the suggestion heading when there are none", () => {
    render(<StatusCard status="out_of_scope" error={null} sql={null} scopeReason="x" suggestions={[]} />);
    expect(screen.queryByText("Bạn có thể hỏi:")).not.toBeInTheDocument();
  });
});
