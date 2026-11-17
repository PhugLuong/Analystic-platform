import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Column } from "../api/types";
import type { ChartEncoding } from "../chart/chartTypes";
import css from "../theme.css?raw";
import { EncodingShelf } from "./EncodingShelf";

const columns: Column[] = [
  { name: "category", kind: "str", duckdb_type: "VARCHAR" },
  { name: "value", kind: "num", duckdb_type: "BIGINT" },
];
const initial: ChartEncoding = {
  chartKind: "barV",
  channels: { x: { field: "category", aggregate: "none" }, y: { field: "value", aggregate: "none" } },
  ordered: false,
};
const dataTransfer = () => {
  let value = "";
  return { setData: vi.fn((_type: string, next: string) => { value = next; }), getData: vi.fn(() => value), effectAllowed: "move", dropEffect: "move" };
};
const renderShelf = (encoding = initial, onChange = vi.fn()) => {
  render(<EncodingShelf columns={columns} rows={[["A", 2]]} encoding={encoding} onChange={onChange} />);
  return onChange;
};

describe("EncodingShelf", () => {
  it("assigns a valid drop", () => {
    const onChange = renderShelf({ chartKind: "barV", channels: { y: initial.channels.y }, ordered: false });
    const transfer = dataTransfer();
    fireEvent.dragStart(screen.getByRole("button", { name: "Trường category" }), { dataTransfer: transfer });
    fireEvent.dragOver(screen.getByRole("group", { name: "Kênh x" }), { dataTransfer: transfer });
    fireEvent.drop(screen.getByRole("group", { name: "Kênh x" }), { dataTransfer: transfer });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ channels: expect.objectContaining({ x: { field: "category", aggregate: "none" } }) }));
  });

  it("rejects an invalid drop and shows a channel error", () => {
    const onChange = renderShelf();
    const transfer = dataTransfer();
    fireEvent.dragStart(screen.getByRole("button", { name: "Trường category" }), { dataTransfer: transfer });
    fireEvent.drop(screen.getByRole("group", { name: "Kênh y" }), { dataTransfer: transfer });
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText("Kênh y cần trường số")).toBeInTheDocument();
  });

  it("assigns from the keyboard-friendly field menu and closes it with Escape", () => {
    const onChange = renderShelf({ chartKind: "barV", channels: { y: initial.channels.y }, ordered: false });
    fireEvent.click(screen.getByRole("button", { name: "Trường category" }));
    const menu = screen.getByRole("menu", { name: "Gán trường category" });
    fireEvent.click(within(menu).getByRole("menuitem", { name: "x" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ channels: expect.objectContaining({ x: expect.objectContaining({ field: "category" }) }) }));
    fireEvent.click(screen.getByRole("button", { name: "Trường value" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("removes a field and changes its aggregate", () => {
    const onChange = renderShelf();
    fireEvent.click(screen.getByRole("button", { name: "Bỏ trường khỏi kênh x" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ channels: { y: initial.channels.y } }));
    fireEvent.change(screen.getByLabelText("Gộp kênh y"), { target: { value: "sum" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ channels: expect.objectContaining({ y: { field: "value", aggregate: "sum" } }) }));
  });

  it("disables unbuildable chart types with the reason as title", () => {
    renderShelf();
    const scatter = screen.getByRole("button", { name: "Phân tán" });
    expect(scatter).toBeDisabled();
    expect(scatter).toHaveAttribute("title", "Cần ít nhất 2 cột số");
  });

  it("does not emit a change while initializing", () => {
    const onChange = renderShelf();
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe("EncodingShelf in the chart builder (T50d)", () => {
  const timed: Column[] = [{ name: "ngay", kind: "time", duckdb_type: "TIMESTAMP" }, ...columns];
  const line: ChartEncoding = { chartKind: "line", channels: { x: { field: "ngay", aggregate: "none" }, y: { field: "value", aggregate: "sum" } }, ordered: false };

  it("offers a Ngày/Tháng/Quý/Năm select on a time channel, defaulting to Tháng, only when asked", () => {
    const onTimeUnit = vi.fn();
    const { rerender } = render(<EncodingShelf columns={timed} rows={[]} encoding={line} onChange={vi.fn()} timeUnits={{}} onTimeUnit={onTimeUnit} />);
    const select = screen.getByRole("combobox", { name: "Đơn vị thời gian kênh x" });
    expect(select).toHaveValue("month");
    expect(within(select).getAllByRole("option").map((option) => option.textContent)).toEqual(["Ngày", "Tháng", "Quý", "Năm"]);
    fireEvent.change(select, { target: { value: "year" } });
    expect(onTimeUnit).toHaveBeenCalledWith("x", "year");
    rerender(<EncodingShelf columns={timed} rows={[]} encoding={line} onChange={vi.fn()} />);
    expect(screen.queryByRole("combobox", { name: /Đơn vị thời gian/ })).not.toBeInTheDocument();
  });

  it("lists the virtual Số dòng field first and a channel holding it has no aggregate select", () => {
    const onChange = vi.fn();
    const count: ChartEncoding = { chartKind: "barV", channels: { x: { field: "category", aggregate: "none" }, y: { field: "so_dong", aggregate: "count" } }, ordered: false };
    const { container } = render(<EncodingShelf columns={columns} rows={[]} encoding={count} onChange={onChange} rowCount />);
    expect(container.querySelector(".field-list .field-item button")).toHaveAccessibleName("Trường Số dòng");
    const y = within(screen.getByRole("group", { name: "Kênh y" }));
    expect(y.getByText("Số dòng")).toBeInTheDocument();
    expect(y.queryByRole("combobox")).not.toBeInTheDocument();
    fireEvent.drop(screen.getByRole("group", { name: "Kênh y" }), { dataTransfer: { getData: () => "so_dong" } });
    expect(onChange.mock.calls.at(-1)?.[0].channels.y).toEqual({ field: "so_dong", aggregate: "count" });
  });

  it("hides the kinds and the field list on request and shows a qualified name as column then table (T51b)", () => {
    const qualified: Column[] = [{ name: "customers.state", kind: "str", duckdb_type: "VARCHAR" }, { name: "order_items.price", kind: "num", duckdb_type: "DOUBLE" }];
    const encoding: ChartEncoding = { chartKind: "barV", channels: { x: { field: "customers.state", aggregate: "none" }, y: { field: "order_items.price", aggregate: "sum" } }, ordered: false };
    render(<EncodingShelf columns={qualified} rows={[]} encoding={encoding} onChange={vi.fn()} showKinds={false} showFields={false} qualified />);
    expect(screen.queryByRole("heading", { name: "LOẠI BIỂU ĐỒ" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "TRƯỜNG" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cột đứng" })).not.toBeInTheDocument();
    const name = within(screen.getByRole("group", { name: "Kênh y" })).getByTitle("order_items.price");
    expect(name).toHaveTextContent("price · order_items");
    expect(name.querySelector("strong")).toHaveTextContent("price");
  });

  it("lets a channel row shrink: the name is ellipsised with a title, the select is capped", () => {
    render(<EncodingShelf columns={columns} rows={[]} encoding={initial} onChange={vi.fn()} />);
    const name = within(screen.getByRole("group", { name: "Kênh x" })).getByText("category");
    expect(name).toHaveClass("assigned-name");
    expect(name).toHaveAttribute("title", "category");
    expect(css).toMatch(/\.channel-row \{[^}]*grid-template-columns: 76px minmax\(0, 1fr\)/);
    expect(css).toMatch(/\.assigned-name \{[^}]*text-overflow: ellipsis/);
    expect(css).toMatch(/\.assigned-field select \{[^}]*max-width: 96px/);
    expect(css).toMatch(/\.chart-builder-shelf \{[^}]*overflow-x: hidden/);
  });
});
