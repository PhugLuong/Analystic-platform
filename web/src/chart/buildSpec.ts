import type { Column } from "../api/types";
import type { ChartEncoding, ChannelField } from "./chartTypes";
import { columnTitle } from "./title";

type VegaField = {
  field?: string;
  type: string;
  title?: string;
  sort?: string | null;
  format?: string;
  timeUnit?: string;
  aggregate?: string;
  bin?: { maxbins: number };
  stack?: "zero" | null;
  scale?: { range?: string; domain?: number[] };
  axis?: { labels: boolean; ticks: boolean; title: null } | null;
};
type LayerEncoding = { x?: VegaField; y?: VegaField; y2?: { datum: number }; color?: VegaField; xOffset?: VegaField; tooltip?: VegaField[] };
type Mark = { type: string; tooltip?: boolean; cornerRadiusEnd?: number; strokeWidth?: number; point?: boolean; filled?: boolean; size?: number; opacity?: number };
export interface VegaLayer {
  mark: Mark;
  encoding?: LayerEncoding;
  transform?: Array<Record<string, unknown>>;
}
export interface VegaLiteSpec {
  $schema: string;
  autosize: { type: "fit"; contains: "padding" };
  width: "container" | number;
  height: number;
  data: { values: Array<Record<string, unknown>> };
  mark?: Mark;
  layer?: VegaLayer[];
  transform?: Array<Record<string, unknown>>;
  encoding: { x?: VegaField; y?: VegaField; theta?: VegaField; color?: VegaField; size?: VegaField; xOffset?: VegaField; tooltip: VegaField[] };
  config?: { axis: { title: null }; legend: { disable: true } };
}

export function compactSpec(spec: VegaLiteSpec): VegaLiteSpec {
  return { ...spec, height: 140, config: { axis: { title: null }, legend: { disable: true } } };
}

function field(value: ChannelField, columns: Column[], extra: Partial<VegaField> = {}): VegaField {
  const column = columns.find((item) => item.name === value.field);
  const type = column?.kind === "num" ? "quantitative" : column?.kind === "time" ? "temporal" : "nominal";
  const integerTypes = new Set(["TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT"]);
  const normalizedType = column?.duckdb_type.toUpperCase().replace(/\bUNSIGNED\b/g, "").replace(/\s+/g, "") ?? "";
  const format = column?.kind === "num" ? integerTypes.has(normalizedType) ? ",d" : ",.2f" : undefined;
  return {
    field: value.field,
    type,
    title: columnTitle(column, value.field),
    ...(format ? { format } : {}),
    ...(value.aggregate !== "none" ? { aggregate: value.aggregate } : {}),
    ...extra,
  };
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

function axisField(value: ChannelField, columns: Column[], rows: unknown[][]): VegaField {
  const result = field(value, columns);
  return result.type === "temporal" && usesMonthlyAxis(value.field, columns, rows)
    ? { ...result, timeUnit: "yearmonth", format: "%m/%Y" }
    : result;
}

export function limitCategories(rows: unknown[][], columns: Column[], category: string, value: string): unknown[][] {
  const categoryIndex = columns.findIndex((column) => column.name === category);
  const valueIndex = columns.findIndex((column) => column.name === value);
  if (categoryIndex < 0 || valueIndex < 0) return rows;
  const totals = new Map<unknown, { total: number; row: unknown[] }>();
  for (const row of rows) {
    const key = row[categoryIndex];
    const current = totals.get(key);
    if (current) current.total += Number(row[valueIndex]) || 0;
    else totals.set(key, { total: Number(row[valueIndex]) || 0, row: [...row] });
  }
  if (totals.size <= 8) return rows;
  const ranked = [...totals.entries()].sort((left, right) => right[1].total - left[1].total);
  const kept = ranked.slice(0, 7).map(([, item]) => Object.assign([...item.row], { [valueIndex]: item.total }));
  const other = [...ranked[7][1].row];
  other[categoryIndex] = "Khác";
  other[valueIndex] = ranked.slice(7).reduce((sum, [, item]) => sum + item.total, 0);
  return [...kept, other];
}

export function lumpColor(rows: unknown[][], columns: Column[], encoding: ChartEncoding): unknown[][] {
  if (!["stackedBar", "groupedBar", "line", "area"].includes(encoding.chartKind)) return rows;
  const { x, y, color } = encoding.channels;
  const colorIndex = columns.findIndex((column) => column.name === color?.field && (column.kind === "str" || column.kind === "bool"));
  const yIndex = columns.findIndex((column) => column.name === y?.field && column.kind === "num");
  const xIndex = columns.findIndex((column) => column.name === x?.field);
  if (!color || !y || colorIndex < 0 || yIndex < 0 || xIndex < 0) return rows;

  const totals = new Map<unknown, number>();
  for (const row of rows) {
    const key = row[colorIndex];
    totals.set(key, (totals.get(key) ?? 0) + (Number(row[yIndex]) || 0));
  }
  if (totals.size <= 8) return rows;

  const kept = new Set([...totals.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, 7)
    .map(([key]) => key));
  if (y.aggregate !== "none" && y.aggregate !== "sum") {
    return rows.map((row) => {
      if (kept.has(row[colorIndex])) return row;
      const relabeled = [...row];
      relabeled[colorIndex] = "Khác";
      return relabeled;
    });
  }

  const result: unknown[][] = [];
  const otherByX = new Map<unknown, unknown[]>();
  for (const row of rows) {
    if (kept.has(row[colorIndex]) && row[colorIndex] !== "Khác") {
      result.push(row);
      continue;
    }
    const key = row[xIndex];
    const grouped = otherByX.get(key);
    if (grouped) {
      grouped[yIndex] = (Number(grouped[yIndex]) || 0) + (Number(row[yIndex]) || 0);
    } else {
      const other = [...row];
      other[colorIndex] = "Khác";
      otherByX.set(key, other);
      result.push(other);
    }
  }
  return result;
}

/** Reference height that the box height is compared against to derive the zoom factor used by horizontal bars. */
export const BASE_CHART_HEIGHT = 300;

/** With `box` (the `size` option) the chart gets a fixed pixel box; without it the width follows its container (overview, reports, thumbnails). */
export function buildSpec(encoding: ChartEncoding, columns: Column[], rows: unknown[][], box?: { width: number; height: number }): VegaLiteSpec | null {
  if (encoding.chartKind === "table" || encoding.chartKind === "kpi") return null;
  const { x, y, color, size } = encoding.channels;
  let sourceRows = lumpColor(rows, columns, encoding);
  if (encoding.chartKind === "pie" && color && y) sourceRows = limitCategories(rows, columns, color.field, y.field);
  const values = sourceRows.map((row) => Object.fromEntries(columns.map((column, index) => [column.name, row[index]])));
  const used = [...new Map(Object.values(encoding.channels).map((value) => [value.field, value])).values()];
  const base = {
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    autosize: { type: "fit" as const, contains: "padding" as const },
    width: box ? box.width : "container" as const,
    height: box
      ? encoding.chartKind === "barH" ? Math.max(box.height, Math.round(rows.length * 22 * box.height / BASE_CHART_HEIGHT)) : box.height
      : encoding.chartKind === "barH" ? Math.max(200, rows.length * 22) : BASE_CHART_HEIGHT,
    data: { values },
  };
  const tooltip = used.map((value) => field(value, columns));
  if (encoding.chartKind === "pie") {
    if (!y || !color) return null;
    return { ...base, mark: { type: "arc", tooltip: true }, encoding: { theta: field(y, columns), color: field(color, columns), tooltip } };
  }
  if (encoding.chartKind === "histogram") {
    if (!x) return null;
    return {
      ...base,
      mark: { type: "bar", tooltip: true, cornerRadiusEnd: 2 },
      encoding: { x: field(x, columns, { bin: { maxbins: 20 } }), y: { type: "quantitative", aggregate: "count", title: "Đếm" }, tooltip },
    };
  }
  if (encoding.chartKind === "density") {
    if (!x) return null;
    const xNum = field({ ...x, aggregate: "none" }, columns);
    const colorField = color ? field({ ...color, aggregate: "none" }, columns) : undefined;
    const densityField: VegaField = { field: "density", type: "quantitative", title: "Mật độ" };
    return {
      ...base,
      transform: [{ density: x.field, ...(color ? { groupby: [color.field] } : {}), as: [x.field, "density"] }],
      mark: { type: "area", tooltip: true, ...(color ? { opacity: 0.5 } : {}) },
      encoding: {
        x: xNum,
        y: { ...densityField, stack: null },
        ...(colorField ? { color: colorField } : {}),
        tooltip: [xNum, { ...densityField, format: ",.4f" }, ...(colorField ? [colorField] : [])],
      },
    };
  }
  if (encoding.chartKind === "regression") {
    if (!x || !y) return null;
    const colorNone = color ? field({ ...color, aggregate: "none" }, columns) : undefined;
    const shared = { x: field({ ...x, aggregate: "none" }, columns), y: field({ ...y, aggregate: "none" }, columns), ...(colorNone ? { color: colorNone } : {}) };
    return {
      ...base,
      layer: [
        { mark: { type: "point", tooltip: true }, encoding: { x: field(x, columns), y: field(y, columns), ...(color ? { color: field(color, columns) } : {}), tooltip } },
        {
          mark: { type: "line", strokeWidth: 2 },
          transform: [{ regression: y.field, on: x.field, ...(color ? { groupby: [color.field] } : {}) }],
          encoding: shared,
        },
      ],
      encoding: { tooltip: [] },
    };
  }
  if (encoding.chartKind === "strip") {
    if (!y) return null;
    const grouped: VegaField = x ? axisField(x, columns, rows) : { field: "_all", type: "nominal", axis: { labels: false, ticks: false, title: null } };
    return {
      ...base,
      transform: [{ calculate: "random() - 0.5", as: "_jitter" }, ...(x ? [] : [{ calculate: "' '", as: "_all" }])],
      mark: { type: "point", tooltip: true, filled: true, size: 36, opacity: 0.7 },
      encoding: {
        x: grouped,
        y: axisField(y, columns, rows),
        xOffset: { field: "_jitter", type: "quantitative", scale: { domain: [-1, 1] }, axis: null },
        ...(color ? { color: field(color, columns) } : {}),
        tooltip,
      },
    };
  }
  if (encoding.chartKind === "lollipop") {
    if (!x || !y) return null;
    const xField = axisField(x, columns, rows);
    xField.sort = encoding.ordered ? null : "-y";
    return {
      ...base,
      layer: [
        { mark: { type: "rule", strokeWidth: 2 }, encoding: { y2: { datum: 0 } } },
        { mark: { type: "point", filled: true, size: 90, tooltip: true } },
      ],
      encoding: { x: xField, y: axisField(y, columns, rows), tooltip },
    };
  }
  if (!x && encoding.chartKind !== "boxplot") return null;
  if (!y) return null;
  const xField = x ? axisField(x, columns, rows) : undefined;
  const yField = axisField(y, columns, rows);
  if (encoding.chartKind === "barH" && yField) yField.sort = encoding.ordered ? null : "-x";
  else if (xField && ["barV", "stackedBar", "groupedBar"].includes(encoding.chartKind)) xField.sort = encoding.ordered ? null : "-y";
  if (encoding.chartKind === "stackedBar" || (encoding.chartKind === "area" && color)) yField.stack = "zero";
  const mark = encoding.chartKind === "line"
    ? { type: "line", tooltip: true, strokeWidth: 2, point: false }
    : encoding.chartKind === "area" ? { type: "area", tooltip: true }
      : encoding.chartKind === "scatter" ? { type: "point", tooltip: true }
        : encoding.chartKind === "heatmap" ? { type: "rect", tooltip: true }
          : encoding.chartKind === "boxplot" ? { type: "boxplot", tooltip: true }
            : { type: "bar", tooltip: true, cornerRadiusEnd: 2 };
  return {
    ...base,
    mark,
    encoding: {
      ...(xField ? { x: xField } : {}),
      y: yField,
      ...(color ? { color: field(color, columns, encoding.chartKind === "heatmap" ? { scale: { range: "heatmap" } } : {}) } : {}),
      ...(size ? { size: field(size, columns) } : {}),
      ...(encoding.chartKind === "groupedBar" && color ? { xOffset: field(color, columns) } : {}),
      tooltip,
    },
  };
}
