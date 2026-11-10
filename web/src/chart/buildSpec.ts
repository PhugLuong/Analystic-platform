import type { Column } from "../api/types";
import type { ChartEncoding } from "./defaultEncoding";

type VegaField = { field: string; type: string; title?: string; sort?: string | null; format?: string; timeUnit?: string };
export interface VegaLiteSpec {
  $schema: string;
  autosize: { type: "fit"; contains: "padding" };
  width: "container";
  height: number;
  data: { values: Array<Record<string, unknown>> };
  mark: { type: string; tooltip: boolean; cornerRadiusEnd?: number; strokeWidth?: number; point?: boolean };
  encoding: { x?: VegaField; y?: VegaField; theta?: VegaField; color?: VegaField; tooltip: VegaField[] };
}

function field(name: string, columns: Column[]): VegaField {
  const column = columns.find((item) => item.name === name);
  const type = column?.kind === "num" ? "quantitative" : column?.kind === "time" ? "temporal" : "nominal";
  const integerTypes = new Set(["TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT"]);
  const normalizedType = column?.duckdb_type.toUpperCase().replace(/\bUNSIGNED\b/g, "").replace(/\s+/g, "") ?? "";
  const format = column?.kind === "num" ? integerTypes.has(normalizedType) ? ",d" : ",.2f" : undefined;
  return { field: name, type, title: name, ...(format ? { format } : {}) };
}

function usesMonthlyAxis(name: string, columns: Column[], rows: unknown[][]): boolean {
  const index = columns.findIndex((column) => column.name === name && column.kind === "time");
  if (index < 0 || rows.length === 0) return false;
  return rows.every((row) => {
    const value = row[index];
    if (typeof value === "string") return /^\d{4}-\d{2}-01(?:T00:00:00(?:\.0+)?(?:Z|[+-]00:00)?)?$/.test(value);
    const date = value instanceof Date ? value : null;
    return date !== null && !Number.isNaN(date.getTime()) && date.getUTCDate() === 1
      && date.getUTCHours() === 0 && date.getUTCMinutes() === 0 && date.getUTCSeconds() === 0;
  });
}

function axisField(name: string, columns: Column[], rows: unknown[][]): VegaField {
  const value = field(name, columns);
  return value.type === "temporal" && usesMonthlyAxis(name, columns, rows)
    ? { ...value, timeUnit: "yearmonth", format: "%m/%Y" }
    : value;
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
      $schema: "https://vega.github.io/schema/vega-lite/v6.json", autosize: { type: "fit", contains: "padding" }, width: "container", height: 300,
      data: { values }, mark: { type: "arc", tooltip: true },
      encoding: { theta: field(valueName, columns), color: field(labelName, columns), tooltip: used.map((name) => field(name, columns)) },
    };
  }
  const horizontal = encoding.chartKind === "barH";
  const x = axisField(encoding.x, columns, rows);
  const y = axisField(encoding.y, columns, rows);
  (horizontal ? y : x).sort = encoding.ordered ? null : horizontal ? "-x" : "-y";
  return {
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    autosize: { type: "fit", contains: "padding" },
    width: "container",
    height: horizontal ? Math.max(200, rows.length * 22) : 300,
    data: { values },
    mark: encoding.chartKind === "line"
      ? { type: "line", tooltip: true, strokeWidth: 2, point: false }
      : { type: "bar", tooltip: true, cornerRadiusEnd: 2 },
    encoding: {
      x,
      y,
      ...(encoding.color ? { color: field(encoding.color, columns) } : {}),
      tooltip: used.map((name) => field(name, columns)),
    },
  };
}
