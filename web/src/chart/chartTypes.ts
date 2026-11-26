import {
  ChartArea,
  ChartBarBig,
  ChartBarStacked,
  ChartColumnBig,
  ChartColumnStacked,
  ChartLine,
  ChartNoAxesColumn,
  ChartPie,
  ChartScatter,
  ChartSpline,
  Ellipsis,
  Grid3x3,
  Hash,
  Lollipop,
  Mountain,
  SquareSplitVertical,
  Table,
  type LucideIcon,
} from "lucide-react";

import type { Column, ColumnKind } from "../api/types";

export type ChartKind = "barV" | "barH" | "stackedBar" | "groupedBar" | "line" | "area" | "scatter"
  | "pie" | "heatmap" | "histogram" | "boxplot" | "kpi" | "table"
  | "lollipop" | "strip" | "regression" | "density";
export type Channel = "x" | "y" | "color" | "size";
export type Aggregate = "none" | "sum" | "mean" | "count" | "min" | "max";
export interface ChannelField { field: string; aggregate: Aggregate }
export interface ChartEncoding { chartKind: ChartKind; channels: Partial<Record<Channel, ChannelField>>; ordered: boolean }

interface ChartType {
  label: string;
  icon: LucideIcon;
  required: Partial<Record<Channel, ColumnKind[]>>;
  optional: Partial<Record<Channel, ColumnKind[]>>;
}

const types = (required: ChartType["required"], optional: ChartType["optional"] = {}) => ({ required, optional });

export const CHART_TYPES: Record<ChartKind, ChartType> = {
  barV: { label: "Cột đứng", icon: ChartColumnBig, ...types({ x: ["str", "time", "bool"], y: ["num"] }, { color: ["str", "bool"] }) },
  barH: { label: "Cột ngang", icon: ChartBarBig, ...types({ x: ["num"], y: ["str", "bool"] }, { color: ["str", "bool"] }) },
  stackedBar: { label: "Cột chồng", icon: ChartColumnStacked, ...types({ x: ["str", "time"], y: ["num"], color: ["str", "bool"] }) },
  groupedBar: { label: "Cột nhóm", icon: ChartBarStacked, ...types({ x: ["str", "time"], y: ["num"], color: ["str", "bool"] }) },
  line: { label: "Đường", icon: ChartLine, ...types({ x: ["time", "num", "str"], y: ["num"] }, { color: ["str", "bool"] }) },
  area: { label: "Miền", icon: ChartArea, ...types({ x: ["time", "num"], y: ["num"] }, { color: ["str", "bool"] }) },
  scatter: { label: "Phân tán", icon: ChartScatter, ...types({ x: ["num"], y: ["num"] }, { color: ["str", "bool"], size: ["num"] }) },
  pie: { label: "Tròn", icon: ChartPie, ...types({ y: ["num"], color: ["str", "bool"] }) },
  heatmap: { label: "Nhiệt", icon: Grid3x3, ...types({ x: ["str", "time"], y: ["str"], color: ["num"] }) },
  histogram: { label: "Phân bố", icon: ChartNoAxesColumn, ...types({ x: ["num"] }) },
  boxplot: { label: "Hộp", icon: SquareSplitVertical, ...types({ y: ["num"] }, { x: ["str", "bool"] }) },
  kpi: { label: "Chỉ số", icon: Hash, ...types({ y: ["num"] }, { x: ["str", "bool"] }) },
  table: { label: "Chỉ bảng", icon: Table, ...types({}) },
  lollipop: { label: "Kẹo mút", icon: Lollipop, ...types({ x: ["str", "time", "bool"], y: ["num"] }) },
  strip: { label: "Dải điểm", icon: Ellipsis, ...types({ y: ["num"] }, { x: ["str", "bool"], color: ["str", "bool"] }) },
  regression: { label: "Hồi quy", icon: ChartSpline, ...types({ x: ["num"], y: ["num"] }, { color: ["str", "bool"] }) },
  density: { label: "Mật độ", icon: Mountain, ...types({ x: ["num"] }, { color: ["str", "bool"] }) },
};

export const CHART_GROUPS: Array<{ label: string; kinds: ChartKind[] }> = [
  { label: "Điểm", kinds: ["scatter", "regression", "strip"] },
  { label: "Cột", kinds: ["barV", "barH", "groupedBar", "stackedBar", "lollipop"] },
  { label: "Phân bố", kinds: ["histogram", "density", "boxplot"] },
  { label: "Đường và miền", kinds: ["line", "area"] },
  { label: "Hình tròn", kinds: ["pie"] },
  { label: "Bảng và chỉ số", kinds: ["heatmap", "kpi", "table"] },
];

/** Kinds drawn from raw rows: the default aggregate stays "none" (T50b). */
const RAW_KINDS: ChartKind[] = ["histogram", "strip", "regression", "density"];

const buildReasons: Record<ChartKind, string> = {
  barV: "Cần ít nhất 1 cột phân loại và 1 cột số",
  barH: "Cần ít nhất 1 cột số và 1 cột phân loại",
  stackedBar: "Cần cột phân loại, cột số và cột màu",
  groupedBar: "Cần cột phân loại, cột số và cột màu",
  line: "Cần cột trục x và 1 cột số",
  area: "Cần cột thời gian hoặc số cho trục x và 1 cột số khác",
  scatter: "Cần ít nhất 2 cột số",
  pie: "Cần 1 cột số và 1 cột phân loại",
  heatmap: "Cần 2 cột phân loại và 1 cột số",
  histogram: "Cần ít nhất 1 cột số",
  boxplot: "Cần ít nhất 1 cột số",
  kpi: "Cần ít nhất 1 cột số",
  table: "",
  lollipop: "Cần 1 cột phân loại và 1 cột số",
  strip: "Cần ít nhất 1 cột số",
  regression: "Cần ít nhất 2 cột số",
  density: "Cần ít nhất 1 cột số",
};

export function chartChannels(kind: ChartKind): Channel[] {
  const config = CHART_TYPES[kind];
  return [...Object.keys(config.required), ...Object.keys(config.optional)] as Channel[];
}

export function accepts(kind: ChartKind, channel: Channel, column: Column): boolean {
  const accepted = CHART_TYPES[kind].required[channel] ?? CHART_TYPES[kind].optional[channel];
  return accepted?.includes(column.kind) ?? false;
}

export function canBuild(kind: ChartKind, columns: Column[]): { ok: true } | { ok: false; reason: string } {
  const required = Object.entries(CHART_TYPES[kind].required) as Array<[Channel, ColumnKind[]]>;
  const match = (index: number, used: Set<string>): boolean => {
    if (index === required.length) return true;
    const [channel, kinds] = required[index];
    return columns.some((column) => !used.has(column.name) && kinds.includes(column.kind)
      && accepts(kind, channel, column) && match(index + 1, new Set([...used, column.name])));
  };
  return match(0, new Set()) ? { ok: true } : { ok: false, reason: buildReasons[kind] };
}

export function defaultAggregate(kind: ChartKind, channels: ChartEncoding["channels"], channel: Channel, column: Column, columns: Column[], rows: unknown[][]): Aggregate {
  if (column.kind !== "num" || RAW_KINDS.includes(kind)) return "none";
  const dimensions = Object.entries(channels)
    .filter(([key, assigned]) => key !== channel && columns.find((item) => item.name === assigned?.field)?.kind !== "num")
    .map(([, assigned]) => columns.findIndex((item) => item.name === assigned?.field))
    .filter((index) => index >= 0);
  if (dimensions.length === 0) return "none";
  const groups = rows.map((row) => JSON.stringify(dimensions.map((index) => row[index])));
  return new Set(groups).size < groups.length ? "sum" : "none";
}

export function switchKind(encoding: ChartEncoding, kind: ChartKind, columns: Column[], rows: unknown[][]): ChartEncoding {
  const channels: ChartEncoding["channels"] = {};
  const available = chartChannels(kind);
  for (const [channel, value] of Object.entries(encoding.channels) as Array<[Channel, ChannelField]>) {
    const column = columns.find((item) => item.name === value.field);
    if (available.includes(channel) && column && accepts(kind, channel, column)) channels[channel] = value;
  }
  const used = new Set(Object.values(channels).map((value) => value.field));
  const filled: Array<[Channel, Column]> = [];
  for (const channel of Object.keys(CHART_TYPES[kind].required) as Channel[]) {
    if (channels[channel]) continue;
    const column = columns.find((item) => !used.has(item.name) && accepts(kind, channel, item));
    if (column) {
      channels[channel] = { field: column.name, aggregate: "none" };
      filled.push([channel, column]);
      used.add(column.name);
    }
  }
  // Aggregates are chosen once every channel is placed: a number channel declared before its dimension
  // (barH x, pie y) must still see that dimension's duplicate groups (review T17c).
  for (const [channel, column] of filled) {
    channels[channel] = { field: column.name, aggregate: defaultAggregate(kind, channels, channel, column, columns, rows) };
  }
  return { chartKind: kind, channels, ordered: encoding.ordered };
}
