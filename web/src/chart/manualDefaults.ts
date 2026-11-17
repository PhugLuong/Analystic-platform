import type { Column, TimeUnit } from "../api/types";
import { accepts, chartChannels, type Channel, type ChannelField, type ChartEncoding, type ChartKind } from "./chartTypes";

/** The virtual "Số dòng" field (T50d): the backend counts rows (`COUNT(*)`) and returns the column `so_dong`. */
export const ROW_COUNT = "so_dong";
export const ROW_COUNT_LABEL = "Số dòng";
export const ROW_COUNT_COLUMN: Column = { name: ROW_COUNT, duckdb_type: "BIGINT", kind: "num" };
export const DEFAULT_TIME_UNIT: TimeUnit = "month";

/** Kinds drawn from raw rows: number channels take plain columns, never an aggregate. */
const RAW_KINDS: ChartKind[] = ["scatter", "regression", "histogram", "density", "boxplot", "strip"];

export function isRowCount(field: string, columns: Column[]): boolean {
  return field === ROW_COUNT && !columns.some((column) => column.name === field);
}

/** T51b: the aggregate a number column gets when it is dropped on a channel (sum, or none for raw kinds and the table). */
export function dropAggregate(kind: ChartKind, column: Column, columns: Column[]): ChannelField["aggregate"] {
  if (isRowCount(column.name, columns)) return "count";
  return column.kind === "num" && kind !== "table" && !RAW_KINDS.includes(kind) ? "sum" : "none";
}

/** T51b: switching kind keeps the channels that still fit the new kind and never fills a new one. */
export function keepCompatible(encoding: ChartEncoding, kind: ChartKind, columns: Column[]): ChartEncoding {
  const available = chartChannels(kind);
  const channels: ChartEncoding["channels"] = {};
  for (const [channel, value] of Object.entries(encoding.channels) as Array<[Channel, ChannelField]>) {
    const column = columns.find((item) => item.name === value.field);
    if (!available.includes(channel) || !column || !accepts(kind, channel, column)) continue;
    channels[channel] = isRowCount(column.name, columns) || !RAW_KINDS.includes(kind) ? value : { ...value, aggregate: "none" };
  }
  return { chartKind: kind, channels, ordered: encoding.ordered };
}
