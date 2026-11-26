import type { Column } from "../api/types";
import { displayValue } from "../format";
import type { ChartEncoding } from "./chartTypes";

/** T61: the item a one-row KPI belongs to (the value of the encoding's `x` channel), or null when it has none. */
export function kpiLabel(encoding: ChartEncoding, columns: Column[], row: unknown[] | undefined): string | null {
  const field = encoding.channels.x?.field;
  if (encoding.chartKind !== "kpi" || !field || !row) return null;
  const index = columns.findIndex((column) => column.name === field);
  const value = index < 0 ? null : row[index];
  if (value === null || value === undefined || value === "") return null;
  return displayValue(value, columns[index].kind).text;
}
