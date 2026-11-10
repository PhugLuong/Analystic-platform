import type { Column } from "../api/types";

export type ChartKind = "kpi" | "barH" | "barV" | "line" | "pie" | "table";

export interface ChartEncoding {
  chartKind: ChartKind;
  x?: string;
  y?: string;
  color?: string;
  ordered: boolean;
}

export function defaultEncoding(columns: Column[], rows: unknown[][], ordered: boolean): ChartEncoding {
  const numbers = columns.filter((column) => column.kind === "num");
  if (rows.length === 0 || numbers.length === 0) return { chartKind: "table", ordered };
  const number = numbers.find((column) => column.computed) ?? numbers[0];
  if (rows.length === 1 && columns.length === 1 && columns[0].kind === "num") {
    return { chartKind: "kpi", y: number.name, ordered };
  }
  const times = columns.filter((column) => column.kind === "time");
  const strings = columns.filter((column) => column.kind === "str");
  if (times.length === 1 && strings.length === 0) {
    return { chartKind: rows.length <= 2 ? "barV" : "line", x: times[0].name, y: number.name, ordered };
  }
  if (strings.length < 1 || strings.length > 2 || times.length > 0) return { chartKind: "table", ordered };
  const label = strings[0];
  const labelIndex = columns.indexOf(label);
  const longest = Math.max(...rows.map((row) => String(row[labelIndex] ?? "").length));
  const horizontal = rows.length > 6 || longest > 12;
  const encoding: ChartEncoding = {
    chartKind: horizontal ? "barH" : "barV",
    x: horizontal ? number.name : label.name,
    y: horizontal ? label.name : number.name,
    ordered,
  };
  if (strings.length === 2) {
    const color = strings[1];
    const colorIndex = columns.indexOf(color);
    if (new Set(rows.map((row) => row[colorIndex])).size > 8) return { chartKind: "table", ordered };
    encoding.color = color.name;
  }
  return encoding;
}
