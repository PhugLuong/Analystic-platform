import type { Column } from "../api/types";
import type { ChartEncoding } from "./defaultEncoding";

type VegaField = { field: string; type: string; title?: string; sort?: string | null; format?: string };
export interface VegaLiteSpec {
  $schema: string;
  width: "container";
  height: number;
  data: { values: Array<Record<string, unknown>> };
  mark: { type: string; tooltip: boolean };
  encoding: { x?: VegaField; y?: VegaField; theta?: VegaField; color?: VegaField; tooltip: VegaField[] };
}

function field(name: string, columns: Column[]): VegaField {
  const column = columns.find((item) => item.name === name);
  const type = column?.kind === "num" ? "quantitative" : column?.kind === "time" ? "temporal" : "nominal";
  return { field: name, type, title: name, ...(column?.kind === "num" ? { format: ",.2f" } : {}) };
}

export function buildSpec(encoding: ChartEncoding, columns: Column[], rows: unknown[][]): VegaLiteSpec | null {
  if (encoding.chartKind === "table" || encoding.chartKind === "kpi" || !encoding.x || !encoding.y) return null;
  const values = rows.map((row) => Object.fromEntries(columns.map((column, index) => [column.name, row[index]])));
  const used = [...new Set([encoding.x, encoding.y, encoding.color].filter((value): value is string => Boolean(value)))];
  if (encoding.chartKind === "pie") {
    const valueName = [encoding.x, encoding.y].find((name) => columns.find((column) => column.name === name)?.kind === "num");
    const labelName = encoding.color ?? [encoding.x, encoding.y].find((name) => columns.find((column) => column.name === name)?.kind !== "num");
    if (!valueName || !labelName) return null;
    return {
      $schema: "https://vega.github.io/schema/vega-lite/v6.json", width: "container", height: 300,
      data: { values }, mark: { type: "arc", tooltip: true },
      encoding: { theta: field(valueName, columns), color: field(labelName, columns), tooltip: used.map((name) => field(name, columns)) },
    };
  }
  const horizontal = encoding.chartKind === "barH";
  const x = field(encoding.x, columns);
  const y = field(encoding.y, columns);
  (horizontal ? y : x).sort = encoding.ordered ? null : horizontal ? "-x" : "-y";
  return {
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    width: "container",
    height: horizontal ? Math.max(200, rows.length * 22) : 300,
    data: { values },
    mark: { type: encoding.chartKind === "line" ? "line" : "bar", tooltip: true },
    encoding: {
      x,
      y,
      ...(encoding.color ? { color: field(encoding.color, columns) } : {}),
      tooltip: used.map((name) => field(name, columns)),
    },
  };
}
