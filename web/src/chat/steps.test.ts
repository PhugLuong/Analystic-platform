import { describe, expect, it } from "vitest";

import type { ResultRecord } from "../api/types";
import { answerText, pastSteps } from "./steps";

function record(overrides: Partial<ResultRecord> = {}): ResultRecord {
  return {
    id: "kq_7", parent_id: null, question: "Doanh thu?", model_id: "fake", created_at: "",
    status: "ok", tables_used: ["orders", "items"], knowledge_used: ["Quy ước doanh thu"],
    columns: [{ name: "total", duckdb_type: "DOUBLE", kind: "num" }], rows: [[42]], row_count: 1,
    truncated: false, ordered: false, sql: "SELECT 42", attempts: [], error: null,
    plan: { in_scope: true, scope_reason: "", intent: "Tính doanh thu", answer_shape: "single_value", tables: ["orders"] },
    warnings: [], timings_ms: {}, usage: {}, ...overrides,
  };
}

describe("pastSteps", () => {
  it("rebuilds knowledge, plan, every SQL attempt and execution in order", () => {
    const steps = pastSteps(record({ attempts: [
      { sql: "bad", stage: "initial", error: "Sai cột", safety_rejected: false },
      { sql: "good", stage: "repair", error: null, safety_rejected: false },
    ] }));

    expect(steps).toHaveLength(6);
    expect(steps.map(({ label, status }) => ({ label, status }))).toEqual([
      { label: "Ngữ cảnh lược đồ", status: "done" },
      { label: "Tìm tri thức", status: "done" },
      { label: "Lập kế hoạch", status: "done" },
      { label: "Sinh SQL và kiểm an toàn", status: "error" },
      { label: "Tự sửa lỗi lần 1", status: "warning" },
      { label: "Thực thi", status: "done" },
    ]);
    expect(steps[0].detail).toBe("2 bảng");
    expect(steps[1].detail).toBe("1 mục");
    expect(steps[5].detail).toBe("1 dòng");
  });

  it("labels the insight step by source, including the one-shot retry", () => {
    const detail = (source: ResultRecord["insight_source"]) => pastSteps(record({ facts: ["a"], insight_source: source })).at(-1)?.detail;
    expect(detail("llm")).toBe("đã kiểm số liệu");
    expect(detail("llm_retry")).toBe("đã sửa một lần để khớp số liệu");
    expect(detail("llm_list")).toBe("LLM viết, bổ sung danh sách đủ mục");
    expect(detail("facts")).toBe("dùng số liệu chính");
  });

  it("does not add execution for a blocked result", () => {
    expect(pastSteps(record({ status: "blocked" })).map((step) => step.label)).not.toContain("Thực thi");
  });

  it("adds stats and insight after execution when facts are present", () => {
    const steps = pastSteps(record({ facts: ["42 đơn", "Tăng 5%"], insight_source: "facts" }));
    expect(steps.slice(-3)).toEqual([
      { label: "Thực thi", detail: "1 dòng", status: "done" },
      { label: "Tính số liệu chính", detail: "2 dữ kiện", status: "done" },
      { label: "Viết nhận xét", detail: "dùng số liệu chính", status: "done" },
    ]);
  });

  it("adds no insight steps for the empty facts every T17b record carries (review T17e)", () => {
    const steps = pastSteps(record({ facts: [], insight: "", insight_source: "" }));
    expect(steps.map((step) => step.label)).not.toContain("Tính số liệu chính");
    expect(steps.map((step) => step.label)).not.toContain("Viết nhận xét");
  });
});

const documentOf = (issues: string[]) => ({
  summary: [], relations: [], conventions: [], issues,
  tables: [
    { name: "a", description: "", row_count: 1, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns: [] },
    { name: "b", description: "", row_count: 1, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns: [] },
  ],
});

describe("describe records", () => {
  const described = (issues: string[]) => record({ question_type: "describe", document: documentOf(issues), sql: null, attempts: [], rows: [], row_count: 0 });

  it("adds the document step and never the execution step", () => {
    const steps = pastSteps(described(["x", "y", "z"]));
    expect(steps.map((step) => step.label)).toContain("Lập tài liệu mô tả");
    expect(steps.map((step) => step.label)).not.toContain("Thực thi");
    expect(steps.find((step) => step.label === "Lập tài liệu mô tả")?.detail).toBe("2 bảng · 3 vấn đề");
  });

  it("summarizes the document, with and without issues", () => {
    expect(answerText(described(["x", "y", "z"]))).toBe("Tài liệu mô tả 2 bảng: 3 vấn đề chất lượng.");
    expect(answerText(described([]))).toBe("Tài liệu mô tả 2 bảng: không phát hiện vấn đề chất lượng.");
  });
});

describe("answerText", () => {
  it.each([
    [record(), "Kết quả kq_7: 1 dòng × 1 cột."],
    [record({ status: "empty", rows: [], row_count: 0 }), "Truy vấn chạy được nhưng không có dòng nào."],
    [record({ status: "blocked" }), "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu."],
    [record({ status: "out_of_scope", plan: { in_scope: false, scope_reason: "Không có dữ liệu thời tiết", intent: "", answer_shape: "other", tables: [] } }), "Không có dữ liệu thời tiết"],
    [record({ status: "out_of_scope", plan: null }), "Câu hỏi nằm ngoài phạm vi dữ liệu."],
    [record({ status: "error", error: "Máy chủ bận" }), "Máy chủ bận"],
    [record({ status: "error", error: null }), "Không thể hoàn tất câu hỏi."],
  ])("returns the status-specific answer", (value, expected) => {
    expect(answerText(value)).toBe(expected);
  });
});

describe("report records", () => {
  const report = record({
    question_type: "report", rows: [], columns: [], row_count: 0, chart_spec: null,
    report: {
      title: "Tổng quan đơn hàng", context: "Bối cảnh", summary: ["Tăng trưởng"], summary_source: "facts",
      sections: [{ heading: "Xu hướng", text: "Tăng", source: "facts", question: "Xu hướng?", session_id: "s1", result_id: "kq_2" }],
      checks: [], recommendations: [], limitations: [], source: "facts", edited: false,
    },
    report_steps: [
      { question: "Xu hướng?", status: "ok", result_id: "kq_2" },
      { question: "Bất thường?", status: "error", result_id: "kq_3" },
    ],
  });

  it("rebuilds report steps and summarizes a successful report", () => {
    expect(pastSteps(report)).toEqual([
      { label: "Lập kế hoạch", detail: "Tính doanh thu", status: "done" },
      { label: "Phân tích 1/2: Xu hướng?", detail: "kq_2", status: "done" },
      { label: "Phân tích 2/2: Bất thường?", detail: "kq_3", status: "error" },
      { label: "Viết báo cáo", detail: "1 mục", status: "done" },
    ]);
    expect(answerText(report)).toBe('Báo cáo "Tổng quan đơn hàng": 1 mục.');
  });

  it("uses the stored error for a failed report", () => {
    expect(answerText({ ...report, status: "error", error: "Không có mục nào", report: null })).toBe("Không có mục nào");
  });
});
