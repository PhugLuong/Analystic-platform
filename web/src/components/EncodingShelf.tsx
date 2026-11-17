import { useEffect, useState, type DragEvent } from "react";
import { Hash, X } from "lucide-react";

import type { Column, TimeUnit } from "../api/types";
import {
  accepts,
  canBuild,
  chartChannels,
  CHART_TYPES,
  defaultAggregate,
  switchKind,
  type Aggregate,
  type Channel,
  type ChartEncoding,
  type ChartKind,
} from "../chart/chartTypes";
import { ROW_COUNT, ROW_COUNT_COLUMN, ROW_COUNT_LABEL, isRowCount } from "../chart/manualDefaults";
import { KindIcon } from "./KindIcon";

export const channelLabels: Record<Channel, string> = { x: "x", y: "y", color: "màu", size: "kích thước" };
const aggregateLabels: Array<[Aggregate, string]> = [["none", "Không gộp"], ["sum", "Tổng"], ["mean", "Trung bình"], ["count", "Đếm"], ["min", "Nhỏ nhất"], ["max", "Lớn nhất"]];

const unitLabels: Array<[Exclude<TimeUnit, "none">, string]> = [["day", "Ngày"], ["month", "Tháng"], ["quarter", "Quý"], ["year", "Năm"]];

/** The result of dropping a field on a channel: the new encoding, or the reason it does not fit. */
export type Assignment = { encoding: ChartEncoding; error?: undefined } | { error: string; encoding?: undefined };

/** Pure assignment of a field (by column name; "*" is the row count when the builder offers it) to a channel. */
export function assignChannel(encoding: ChartEncoding, channel: Channel, fieldName: string, columns: Column[], rows: unknown[][], aggregateFor?: (kind: ChartKind, column: Column) => Aggregate): Assignment {
  const name = fieldName === "*" && columns.includes(ROW_COUNT_COLUMN) ? ROW_COUNT : fieldName;
  const column = columns.find((item) => item.name === name);
  if (!column || !accepts(encoding.chartKind, channel, column)) return { error: `Kênh ${channelLabels[channel]} cần trường ${requiredKind(encoding.chartKind, channel)}` };
  const count = column === ROW_COUNT_COLUMN;
  const aggregate = count ? "count" : aggregateFor ? aggregateFor(encoding.chartKind, column) : defaultAggregate(encoding.chartKind, encoding.channels, channel, column, columns, rows);
  return { encoding: { ...encoding, channels: { ...encoding.channels, [channel]: { field: column.name, aggregate } } } };
}

export function EncodingShelf({ columns: realColumns, rows, encoding, onChange, rowCount = false, timeUnits, onTimeUnit, showKinds = true, showFields = true, qualified = false, aggregateFor }: {
  columns: Column[];
  rows: unknown[][];
  encoding: ChartEncoding;
  onChange: (encoding: ChartEncoding) => void;
  /** T50d: offer the virtual "Số dòng" field (the builder counts rows by SQL). */
  rowCount?: boolean;
  /** T50d: when given, a time column on a channel gets a Ngày/Tháng/Quý/Năm select. */
  timeUnits?: Partial<Record<Channel, TimeUnit>>;
  onTimeUnit?: (channel: Channel, unit: TimeUnit) => void;
  /** T51b: false hides the chart-kind buttons (the builder lists kinds itself). */
  showKinds?: boolean;
  /** T51b: false hides the field list (the builder has its own data pane). */
  showFields?: boolean;
  /** T51b: field names are "table.column"; a channel shows the column in bold and the table after it. */
  qualified?: boolean;
  /** T51b: the aggregate a dropped column gets, instead of guessing from the preview rows. */
  aggregateFor?: (kind: ChartKind, column: Column) => Aggregate;
}) {
  // The virtual field goes last so a kind switch only falls back to it; the field list shows it first.
  const columns = rowCount ? [...realColumns, ROW_COUNT_COLUMN] : realColumns;
  const isCount = (column: Column) => rowCount && isRowCount(column.name, realColumns);
  const labelOf = (column: Column) => (isCount(column) ? ROW_COUNT_LABEL : column.name);
  const nameOf = (column: Column) => {
    const dot = qualified && !isCount(column) ? column.name.indexOf(".") : -1;
    return dot < 0 ? labelOf(column) : <><strong>{column.name.slice(dot + 1)}</strong><span className="assigned-table"> · {column.name.slice(0, dot)}</span></>;
  };
  const iconOf = (column: Column) => (isCount(column) ? <Hash className="kind-icon" size={12} strokeWidth={1.75} aria-hidden /> : <KindIcon kind={column.kind} />);
  const fieldList = rowCount ? [ROW_COUNT_COLUMN, ...realColumns] : realColumns;
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<Channel | null>(null);
  const [error, setError] = useState("");
  const [menuField, setMenuField] = useState<string | null>(null);
  const config = CHART_TYPES[encoding.chartKind];

  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setMenuField(null); };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);

  const assign = (channel: Channel, fieldName: string) => {
    const result = assignChannel(encoding, channel, fieldName, columns, rows, aggregateFor);
    if (!result.encoding) {
      setError(result.error);
      return;
    }
    setError("");
    setMenuField(null);
    onChange(result.encoding);
  };
  const drop = (event: DragEvent, channel: Channel) => {
    event.preventDefault();
    const fieldName = event.dataTransfer.getData("text/plain") || dragged || "";
    assign(channel, fieldName);
    setDragged(null);
    setOver(null);
  };

  return <section className="encoding">
    {showKinds && <h2>LOẠI BIỂU ĐỒ</h2>}
    {showKinds && <div className="chart-types">{(Object.entries(CHART_TYPES) as Array<[ChartKind, typeof config]>).map(([kind, item]) => {
      const result = canBuild(kind, columns); const Icon = item.icon;
      return <button type="button" className={encoding.chartKind === kind ? "active icon-button" : "icon-button"} aria-label={item.label}
        title={result.ok ? item.label : result.reason} disabled={!result.ok} onClick={() => onChange(switchKind(encoding, kind, columns, rows))} key={kind}>
        <Icon size={16} strokeWidth={1.75} aria-hidden />
      </button>;
    })}</div>}
    <div className={showFields ? "encoding-grid" : "encoding-grid channels-only"}>
      {showFields && <div className="field-list"><h2>TRƯỜNG</h2>{fieldList.map((column) => <div className="field-item" key={column.name}>
        <button type="button" draggable aria-label={`Trường ${labelOf(column)}`} onDragStart={(event) => { setDragged(column.name); event.dataTransfer.setData("text/plain", column.name); event.dataTransfer.effectAllowed = "move"; }}
          onClick={() => setMenuField(menuField === column.name ? null : column.name)}>{iconOf(column)}{labelOf(column)}</button>
        {menuField === column.name && <div className="assign-menu" role="menu" aria-label={`Gán trường ${labelOf(column)}`}><span>Gán vào:</span>{chartChannels(encoding.chartKind)
          .filter((channel) => accepts(encoding.chartKind, channel, column))
          .map((channel) => <button type="button" role="menuitem" onClick={() => assign(channel, column.name)} key={channel}>{channelLabels[channel]}</button>)}</div>}
      </div>)}</div>}
      <div className="channel-list"><h2>KÊNH</h2>{chartChannels(encoding.chartKind).map((channel) => {
        const assigned = encoding.channels[channel];
        const column = columns.find((item) => item.name === assigned?.field);
        const isValidDrag = Boolean(dragged && columns.some((item) => item.name === dragged && accepts(encoding.chartKind, channel, item)));
        return <div className="channel-row" key={channel}><span>{channelLabels[channel]}{config.required[channel] ? " *" : ""}</span><div role="group" aria-label={`Kênh ${channelLabels[channel]}`}
          className={`channel-drop${over === channel && isValidDrag ? " valid" : ""}${over === channel && dragged && !isValidDrag ? " invalid" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setOver(channel); }} onDragLeave={() => setOver(null)} onDrop={(event) => drop(event, channel)}>
          {assigned && column ? <><div className="assigned-field">{iconOf(column)}<span className="assigned-name" title={qualified && !isCount(column) ? column.name : labelOf(column)}>{nameOf(column)}</span>
            {column.kind === "time" && timeUnits && onTimeUnit && <select aria-label={`Đơn vị thời gian kênh ${channelLabels[channel]}`} value={timeUnits[channel] ?? "month"}
              onChange={(event) => onTimeUnit(channel, event.target.value as TimeUnit)}>
              {unitLabels.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select>}
            {column.kind === "num" && !isCount(column) && encoding.chartKind !== "histogram" && encoding.chartKind !== "density" && <select aria-label={`Gộp kênh ${channelLabels[channel]}`} value={assigned.aggregate}
              onChange={(event) => onChange({ ...encoding, channels: { ...encoding.channels, [channel]: { ...assigned, aggregate: event.target.value as Aggregate } } })}>
              {aggregateLabels.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select>}
            <button type="button" aria-label={`Bỏ trường khỏi kênh ${channelLabels[channel]}`} onClick={() => { const channels = { ...encoding.channels }; delete channels[channel]; onChange({ ...encoding, channels }); }}><X size={14} aria-hidden /></button>
          </div></> : <span className="drop-placeholder">thả trường vào đây</span>}
        </div></div>;
      })}{error && <p className="channel-error">{error}</p>}</div>
    </div>
  </section>;
}

function requiredKind(kind: ChartKind, channel: Channel): string {
  const kinds = CHART_TYPES[kind].required[channel] ?? CHART_TYPES[kind].optional[channel] ?? [];
  if (kinds.length === 1 && kinds[0] === "num") return "số";
  if (kinds.every((value) => value === "str" || value === "bool")) return "phân loại";
  return "phù hợp";
}
