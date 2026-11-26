import { act, renderHook } from "@testing-library/react";
import type { PropsWithChildren } from "react";
import { Provider } from "react-redux";
import { describe, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { useAddToPage } from "./useAddToPage";

const record: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Số đơn", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["orders"], columns: [{ name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }], rows: [[42]],
  row_count: 1, truncated: false, ordered: true, sql: "SELECT 42", attempts: [], error: null, plan: null,
  warnings: [], timings_ms: {}, usage: {},
};

describe("useAddToPage", () => {
  it("does not save when Page View has not loaded", async () => {
    const savePage = vi.spyOn(api, "savePageById").mockRejectedValue(new Error("must not run"));
    const store = makeStore();
    const wrapper = ({ children }: PropsWithChildren) => <Provider store={store}>{children}</Provider>;
    const { result } = renderHook(() => useAddToPage("ws_x", vi.fn()), { wrapper });

    expect(result.current.ready).toBe(false);
    await act(() => result.current.add(record));

    expect(savePage).not.toHaveBeenCalled();
  });
});
