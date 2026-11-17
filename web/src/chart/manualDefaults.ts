import type { Column, TimeUnit } from "../api/types";
import { accepts, CHART_TYPES, type Channel, type ChartEncoding, type ChartKind } from "./chartTypes";

/** The virtual "Số dòng" field (T50d): the backend counts rows (`COUNT(*)`) and returns the column `so_dong`. */
export const ROW_COUNT = "so_dong";
export const ROW_COUNT_LABEL = "Số dòng";
export const ROW_COUNT_COLUMN: Column = { name: ROW_COUNT, duckdb_type: "BIGINT", kind: "num" };
export const DEFAULT_TIME_UNIT: TimeUnit = "month";

/** Kinds drawn from raw rows: number channels take plain columns, never an aggregate. */
const RAW_KINDS: ChartKind[] = ["scatter", "regression", "histogram", "density", "boxplot", "strip"];

/** A key column: `id`, `*_id` or `ma_*`. It is never picked by default unless nothing else fits. */
export function isIdColumn(name: string): boolean {
  const lower = name.toLowerCase();
  return lower === "id" || lower.endsWith("_id") || lower.startsWith("ma_");
}

export function isRowCount(field: string, columns: Column[]): boolean {
  return field === ROW_COUNT && !columns.some((column) => column.name === field);
}

export interface Defaults { encoding: ChartEncoding; timeUnits: Partial<Record<Channel, TimeUnit>> }

/** Sensible first channels for a chart kind (T50d); `previewRows` order follows `columns`. */
export function pickDefaults(kind: ChartKind, columns: Column[], previewRows: unknown[][]): Defaults {
  const channels: ChartEncoding["channels"] = {};
  const timeUnits: Defaults["timeUnits"] = {};
  const encoding = (): Defaults => ({ encoding: { chartKind: kind, channels, ordered: false }, timeUnits });
  if (kind === "table") return encoding();
  const raw = RAW_KINDS.includes(kind);
  const used = new Set<string>();
  const distinct = (column: Column) => new Set(previewRows
    .map((row) => row[columns.indexOf(column)])
    .filter((value) => value !== null && value !== undefined)
    .map((value) => JSON.stringify(value))).size;
  for (const channel of Object.keys(CHART_TYPES[kind].required) as Channel[]) {
    const fits = columns.filter((column) => !used.has(column.name) && accepts(kind, channel, column));
    const kinds = CHART_TYPES[kind].required[channel] ?? [];
    const named = (items: Column[]) => items.filter((column) => !isIdColumn(column.name));
    const categories = fits.filter((column) => column.kind === "str" || column.kind === "bool");
    const times = fits.filter((column) => column.kind === "time");
    const numbers = fits.filter((column) => column.kind === "num");
    let picked: Column | undefined;
    if (kinds.every((value) => value === "num")) {
      picked = named(numbers)[0];
      if (!picked && !raw) picked = used.has(ROW_COUNT) ? undefined : ROW_COUNT_COLUMN;
      picked ??= numbers[0];
    } else {
      const ranked = named(categories).filter((column) => distinct(column) >= 2)
        .sort((first, second) => distinct(first) - distinct(second) || columns.indexOf(first) - columns.indexOf(second));
      const category = ranked[0] ?? named(categories)[0];
      picked = kinds[0] === "time"
        ? times[0] ?? category ?? named(numbers)[0]
        : category ?? times[0] ?? named(numbers)[0];
      picked ??= categories[0] ?? numbers[0];
    }
    if (!picked) continue;
    used.add(picked.name);
    if (picked.kind === "time") timeUnits[channel] = DEFAULT_TIME_UNIT;
    const measure = picked.kind === "num" && kinds.every((value) => value === "num");
    const aggregate = !measure || raw ? "none" : picked.name === ROW_COUNT && picked === ROW_COUNT_COLUMN ? "count" : "sum";
    channels[channel] = { field: picked.name, aggregate };
  }
  return encoding();
}
