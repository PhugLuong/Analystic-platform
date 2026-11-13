import { fireEvent, render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { describe, expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { sessionLoaded } from "../store/appSlice";
import { Assistant } from "./Assistant";

const base = (id: string, question: string): ResultRecord => ({
  id, parent_id: null, question, model_id: "fake", created_at: "", status: "ok", tables_used: [], columns: [], rows: [],
  row_count: 0, truncated: false, ordered: false, sql: null, attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
});

describe("Assistant report timeline", () => {
  it("hides attached report children, keeps orphans, and opens report items", () => {
    const child = { ...base("kq_2", "Phân tích đã gắn"), origin: "report" as const };
    const orphan = { ...base("kq_3", "Phân tích mồ côi"), origin: "report" as const };
    const report = {
      ...base("kq_4", "Viết báo cáo"), question_type: "report" as const,
      report_steps: [{ question: "Xu hướng?", status: "ok" as const, result_id: "kq_2" }],
      report: {
        title: "Đơn hàng", context: "", summary: ["Tăng", "Ổn định", "Cần theo dõi", "Ẩn mục bốn"], summary_source: "facts" as const,
        sections: [], checks: [], recommendations: [], limitations: [], source: "facts" as const, edited: false,
      },
    };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [child, orphan, report] }));
    const onOpen = vi.fn();
    render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={onOpen} /></Provider>);

    expect(screen.queryByText("Phân tích đã gắn")).not.toBeInTheDocument();
    expect(screen.getByText("Phân tích mồ côi")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mở báo cáo" })).toBeInTheDocument();
    expect(screen.queryByText("Ẩn mục bốn")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đã chạy 1 phân tích" }));
    fireEvent.click(screen.getByRole("button", { name: /Xu hướng\?/ }));
    expect(onOpen).toHaveBeenCalledWith("kq_2");
  });
});
