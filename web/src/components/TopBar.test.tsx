import { fireEvent, render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeStore } from "../store";
import { bootstrapped, modelSelected, sessionLoaded, workspaceChanged } from "../store/appSlice";
import { TopBar } from "./TopBar";

const schema = { dataset: "Shop", conventions_vi: [], foreign_keys: [], tables: [] };
const models = [
  { id: "cloud", label: "Cloud", available: true, default: true, hosting: "cloud" as const },
  { id: "local", label: "Local", available: true, default: false, hosting: "self_hosted" as const },
];
function view(origin: "sample" | "upload", model = "cloud") {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: origin === "sample" ? "olist" : "ws_x", name: "Shop", origin }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 0, fake_llm: false }, schema, models }));
  store.dispatch(modelSelected(model));
  return render(<Provider store={store}><TopBar /></Provider>);
}
describe("TopBar cloud disclosure", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); });
  it("shows only for cloud models on uploaded data and remembers dismissal", () => {
    const first = view("upload");
    expect(screen.getByText(/chạy trên đám mây/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đóng cảnh báo" }));
    expect(screen.queryByText(/chạy trên đám mây/)).not.toBeInTheDocument();
    first.unmount(); view("upload");
    expect(screen.queryByText(/chạy trên đám mây/)).not.toBeInTheDocument();
  });
  it("does not show for local models or sample workspaces", () => {
    const local = view("upload", "local"); expect(screen.queryByText(/chạy trên đám mây/)).not.toBeInTheDocument(); local.unmount();
    view("sample", "cloud"); expect(screen.queryByText(/chạy trên đám mây/)).not.toBeInTheDocument();
  });

  it("shows a breadcrumb with workspace, name and screen and no table count", () => {
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Olist", tables: 8, fake_llm: false }, schema: { ...schema, tables: [
      { name: "orders", row_count: 1, description_vi: "", primary_key: [], columns: [] },
    ] }, models }));

    render(<Provider store={store}><TopBar wid="ws_x" screen="model" /></Provider>);

    expect(screen.getByRole("link", { name: "Workspace" })).toHaveAttribute("href", "#/");
    expect(screen.getByText("Shop")).toBeInTheDocument();
    expect(screen.getByText("Mô hình")).toHaveAttribute("title", "Quan hệ giữa các bảng trong workspace");
    expect(screen.queryByText(/bảng/)).not.toBeInTheDocument();
  });

  it.each([["data", "Dữ liệu"], ["model", "Mô hình"], ["page", "Tổng quan"], ["catalog", "Tri thức"]] as const)("names the %s screen", (name, label) => {
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    render(<Provider store={store}><TopBar wid="ws_x" screen={name} /></Provider>);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("no longer shows the session picker, removes the model and evaluation controls, and persists assistant visibility", () => {
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 0, fake_llm: false }, schema, models }));
    store.dispatch(sessionLoaded({ sid: "s1", results: [], sessions: [{ id: "s1", workspace_id: "ws_x", title: "Phân tích", created_at: "", updated_at: "", result_count: 0 }] }));
    const changed = vi.fn();

    render(<Provider store={store}><TopBar wid="ws_x" screen="data" assistantHidden={false} onAssistantHiddenChange={changed} /></Provider>);

    expect(screen.queryByRole("button", { name: /Phân tích|Phiên/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Mô hình")).not.toBeInTheDocument();
    expect(screen.queryByText("Đánh giá")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ẩn trợ lý" }));
    expect(localStorage.getItem("viqa.assistant-hidden")).toBe("1");
    expect(changed).toHaveBeenCalledWith(true);
  });

  it("drops the origin and read-only labels but keeps the fake-model label", () => {
    for (const origin of ["sample", "upload"] as const) {
      const first = view(origin);
      for (const text of ["Chỉ đọc", "Của tôi", "Mẫu"]) expect(screen.queryByText(text)).not.toBeInTheDocument();
      first.unmount();
    }
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 0, fake_llm: true }, schema, models }));
    render(<Provider store={store}><TopBar /></Provider>);
    expect(screen.getByText("Giả lập")).toBeInTheDocument();
  });
});
