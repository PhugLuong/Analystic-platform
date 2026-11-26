import { render } from "@testing-library/react";
import { Provider } from "react-redux";
import { describe, expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import type { ChartEncoding } from "../chart/chartTypes";
import { initialEncoding } from "../chart/initialEncoding";
import { kpiLabel } from "../chart/kpiLabel";
import { makeStore } from "../store";
import { sessionLoaded } from "../store/appSlice";
import { ResultBody } from "./ResultParts";

vi.mock("./ChartView", () => ({ ChartView: () => <div data-testid="chart" /> }));

const record: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Bộ phận nào có doanh thu lớn nhất?", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["t"], columns: [{ name: "department", duckdb_type: "VARCHAR", kind: "str" }, { name: "total_revenue", duckdb_type: "DOUBLE", kind: "num" }],
  rows: [["snacks", 52584.59]], row_count: 1, truncated: false, ordered: false, sql: null, attempts: [], error: null, plan: null,
  warnings: [], timings_ms: {}, usage: {},
  chart_spec: { chartKind: "kpi", channels: { y: { field: "total_revenue", aggregate: "none" }, x: { field: "department", aggregate: "none" } }, ordered: false, reason: "Một mục" },
};
const props = { onEncoding: vi.fn(), showEncoding: false, showSql: false, onView: vi.fn() };

function show(rec: ResultRecord, encoding: ChartEncoding) {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s", results: [rec] }));
  return render(<Provider store={store}><ResultBody {...props} encoding={encoding} record={rec} /></Provider>);
}

describe("KPI with a label channel (T61)", () => {
  it("takes the label channel from the chart spec", () => {
    const encoding = initialEncoding(record);
    expect(encoding.chartKind).toBe("kpi");
    expect(encoding.channels.x?.field).toBe("department");
  });

  it("shows the label, the number and the number column's name", () => {
    const view = show(record, initialEncoding(record));
    const kpi = view.container.querySelector(".kpi")!;
    expect(kpi.querySelector(".kpi-label")).toHaveTextContent("snacks");
    expect(kpi.querySelector("strong")?.textContent).toMatch(/52/);
    expect(kpi.querySelector("span")).toHaveTextContent("total_revenue");
  });

  it("is as before without a label channel", () => {
    const plain: ResultRecord = { ...record, columns: [record.columns[1]], rows: [[52584.59]], chart_spec: undefined };
    const encoding: ChartEncoding = { chartKind: "kpi", channels: { y: { field: "total_revenue", aggregate: "none" } }, ordered: false };
    expect(kpiLabel(encoding, plain.columns, plain.rows![0])).toBeNull();
    const view = show(plain, encoding);
    expect(view.container.querySelector(".kpi-label")).toBeNull();
    expect(view.container.querySelector(".kpi span")).toHaveTextContent("total_revenue");
  });
});
