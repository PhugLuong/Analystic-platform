import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Column } from "../api/types";
import type { ChartEncoding } from "../chart/chartTypes";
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
  render(<EncodingShelf sid="s1" rid="r1" columns={columns} rows={[["A", 2]]} encoding={encoding} onChange={onChange} />);
  return onChange;
};

describe("EncodingShelf", () => {
  beforeEach(() => localStorage.clear());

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

  it("restores a valid encoding from localStorage", () => {
    localStorage.setItem("viqa.enc.s1.r1", JSON.stringify({ chartKind: "kpi", channels: { y: { field: "value", aggregate: "mean" } }, ordered: true }));
    const onChange = renderShelf();
    expect(onChange).toHaveBeenCalledWith({ chartKind: "kpi", channels: { y: { field: "value", aggregate: "mean" } }, ordered: true });
  });
});
