import type { Column } from "../api/types";
import type { Aggregate, ChartEncoding } from "./chartTypes";

export type { Aggregate, ChartEncoding, ChartKind } from "./chartTypes";

function aggregateFor(value: Column, dimensions: Column[], columns: Column[], rows: unknown[][]): Aggregate {
  if (value.kind !== "num" || dimensions.length === 0) return "none";
  const indexes = dimensions.map((dimension) => columns.indexOf(dimension));
  const groups = rows.map((row) => JSON.stringify(indexes.map((index) => row[index])));
  return new Set(groups).size < groups.length ? "sum" : "none";
}

export function defaultEncoding(columns: Column[], rows: unknown[][], ordered: boolean): ChartEncoding {
  const numbers = columns.filter((column) => column.kind === "num");
  if (rows.length === 0 || numbers.length === 0) return { chartKind: "table", channels: {}, ordered };
  const number = numbers.find((column) => column.computed) ?? numbers[0];
  if (rows.length === 1 && columns.length === 1 && columns[0].kind === "num") {
    return { chartKind: "kpi", channels: { y: { field: number.name, aggregate: "none" } }, ordered };
  }
  const times = columns.filter((column) => column.kind === "time");
  const strings = columns.filter((column) => column.kind === "str");
  if (times.length === 1 && strings.length === 0) {
    return {
      chartKind: rows.length <= 2 ? "barV" : "line",
      channels: { x: { field: times[0].name, aggregate: "none" }, y: { field: number.name, aggregate: aggregateFor(number, [times[0]], columns, rows) } },
      ordered,
    };
  }
  if (strings.length < 1 || strings.length > 2 || times.length > 0) return { chartKind: "table", channels: {}, ordered };
  const label = strings[0];
  const labelIndex = columns.indexOf(label);
  const longest = Math.max(...rows.map((row) => String(row[labelIndex] ?? "").length));
  const horizontal = rows.length > 6 || longest > 12;
  if (strings.length === 2) {
    const colorIndex = columns.indexOf(strings[1]);
    if (new Set(rows.map((row) => row[colorIndex])).size > 8) return { chartKind: "table", channels: {}, ordered };
  }
  const dimensions = strings.length === 2 ? strings : [label];
  return {
    chartKind: horizontal ? "barH" : "barV",
    channels: {
      x: { field: horizontal ? number.name : label.name, aggregate: horizontal ? aggregateFor(number, dimensions, columns, rows) : "none" },
      y: { field: horizontal ? label.name : number.name, aggregate: horizontal ? "none" : aggregateFor(number, dimensions, columns, rows) },
      ...(strings.length === 2 ? { color: { field: strings[1].name, aggregate: "none" as const } } : {}),
    },
    ordered,
  };
}
