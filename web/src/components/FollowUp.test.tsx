import { fireEvent, render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { sessionLoaded, viewResult } from "../store/appSlice";
import { Assistant } from "./Assistant";
import { DataFlow } from "./DataFlow";

const result: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Liệt kê sản phẩm", model_id: "fake", created_at: "",
  status: "ok", tables_used: ["products"], columns: [], rows: [], row_count: 3, truncated: false,
  ordered: false, sql: "SELECT * FROM products", attempts: [], error: null, plan: null, warnings: [],
  timings_ms: {}, usage: {},
};

it("sends the selected successful result as parent until the follow-up chip is removed", () => {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "sid", results: [result] }));
  store.dispatch(viewResult("kq_1"));
  const onAsk = vi.fn();
  render(<Provider store={store}><Assistant onAsk={onAsk} onStop={vi.fn()} onRetry={vi.fn()} /></Provider>);

  expect(screen.getByText("Hỏi tiếp từ kq_1")).toBeInTheDocument();
  expect(screen.getByPlaceholderText("Hỏi tiếp về kết quả này…")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Câu hỏi tiếp theo"), { target: { value: "Chỉ lấy 3 dòng" } });
  fireEvent.click(screen.getByRole("button", { name: "Hỏi" }));
  expect(onAsk).toHaveBeenLastCalledWith("Chỉ lấy 3 dòng", "kq_1");

  fireEvent.click(screen.getByRole("button", { name: "Bỏ hỏi tiếp" }));
  fireEvent.change(screen.getByLabelText("Câu hỏi tiếp theo"), { target: { value: "Câu hỏi mới" } });
  fireEvent.click(screen.getByRole("button", { name: "Hỏi" }));
  expect(onAsk).toHaveBeenLastCalledWith("Câu hỏi mới", undefined);
});

it("renders follow-up results directly after their parent as a nested tree", () => {
  const child = { ...result, id: "kq_2", parent_id: "kq_1", question: "Chỉ lấy ba dòng" };
  const sibling = { ...result, id: "kq_3", parent_id: "kq_1", question: "Sắp xếp tăng dần" };
  const grandchild = { ...result, id: "kq_4", parent_id: "kq_2", question: "Lấy dòng đầu" };
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "sid", results: [result, child, sibling, grandchild] }));

  const { container } = render(<Provider store={store}><DataFlow onSource={vi.fn()} onResult={vi.fn()} /></Provider>);
  const cards = [...container.querySelectorAll(".result-card strong")].map((node) => node.textContent);

  expect(cards).toEqual(["kq_1", "kq_2", "kq_4", "kq_3"]);
  expect(screen.getAllByText("từ kq_1")).toHaveLength(2);
  expect(screen.getByText("từ kq_2")).toBeInTheDocument();
  expect(container.querySelector(".branch-depth-2")).toBeInTheDocument();
});
