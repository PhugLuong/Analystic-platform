import { useEffect, useMemo, useState } from "react";
import { ArrowLeft } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { ChartDataField, ChartDataResponse, Column, TableSchema, TimeUnit } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { columnTitle } from "../chart/title";
import { DEFAULT_TIME_UNIT, ROW_COUNT, ROW_COUNT_COLUMN, dropAggregate, isRowCount, keepCompatible } from "../chart/manualDefaults";
import { CHART_GROUPS, CHART_TYPES, accepts, chartChannels, type Channel, type ChannelField, type ChartEncoding, type ChartKind } from "../chart/chartTypes";
import { displayValue, formatNumber } from "../format";
import { ChartGlyph } from "./ChartGlyph";
import { ChartView } from "./ChartView";
import { DataPane } from "./DataPane";
import { DataTable } from "./ResultParts";
import { EncodingShelf, assignChannel, channelLabels } from "./EncodingShelf";

const DEBOUNCE_MS = 400;
const TITLE_LIMIT = 200;
const MAX_FIELDS = 4;
const SAMPLE_ROWS = 5000;
const CHANNELS: Channel[] = ["x", "y", "color", "size"];
const noop = () => undefined;
const FANOUT_WARNING = "Có nối từ bảng một sang bảng nhiều nên số liệu có thể bị nhân lên. Hãy kiểm tra lại cách chọn trường.";
const EMPTY_HINT = "Kéo cột từ ngăn Dữ liệu bên phải vào các kênh có dấu * để vẽ biểu đồ";

const assigned = (encoding: ChartEncoding) => CHANNELS.flatMap((channel) => {
  const value = encoding.channels[channel];
  return value ? [[channel, value] as const] : [];
});

export function isReady(encoding: ChartEncoding): boolean {
  if (encoding.chartKind === "table") return true;
  return (Object.keys(CHART_TYPES[encoding.chartKind].required) as Channel[]).every((channel) => Boolean(encoding.channels[channel]));
}

type TimeUnits = Partial<Record<Channel, TimeUnit>>;
const UNIT_LABELS: Record<Exclude<TimeUnit, "none">, string> = { day: "ngày", month: "tháng", quarter: "quý", year: "năm" };

/** "orders.price" becomes { table: "orders", name: "price" }: split at the first dot, a table name has none. */
function splitName(qualified: string): { table?: string; name: string } {
  const dot = qualified.indexOf(".");
  return dot < 0 ? { name: qualified } : { table: qualified.slice(0, dot), name: qualified.slice(dot + 1) };
}

/** The unit a channel is cut by: only a time column that is not aggregated, month unless the user chose another. */
function unitOf(channel: Channel, value: ChannelField, columns: Column[], timeUnits: TimeUnits): TimeUnit {
  const column = columns.find((item) => item.name === value.field);
  return column?.kind === "time" && value.aggregate === "none" ? timeUnits[channel] ?? DEFAULT_TIME_UNIT : "none";
}

function fieldOf(channel: Channel, value: ChannelField, columns: Column[], timeUnits: TimeUnits): ChartDataField {
  if (isRowCount(value.field, columns)) return { name: "*", aggregate: "count" };
  return { ...splitName(value.field), aggregate: value.aggregate, time_unit: unitOf(channel, value, columns, timeUnits) };
}

const same = (first: ChartDataField, second: ChartDataField) => first.table === second.table && first.name === second.name && first.aggregate === second.aggregate && (first.time_unit ?? "none") === (second.time_unit ?? "none");

/** Fields sent to the backend: the distinct (table, column, aggregate, time unit) of the channels; a table chart shows the first columns raw. `columns` are named "table.column". */
export function fieldsOf(encoding: ChartEncoding, columns: Column[], timeUnits: TimeUnits = {}): ChartDataField[] {
  if (encoding.chartKind === "table") return columns.slice(0, MAX_FIELDS).map((column) => ({ ...splitName(column.name), aggregate: "none", time_unit: "none" }));
  const fields: ChartDataField[] = [];
  for (const [channel, value] of assigned(encoding)) {
    const field = fieldOf(channel, value, columns, timeUnits);
    if (!fields.some((item) => same(item, field))) fields.push(field);
  }
  return fields;
}

/** The encoding of the chart actually drawn: every channel points at the alias the API returned for its field (T51a), never aggregated again. */
export function displayEncoding(encoding: ChartEncoding, _fields: ChartDataField[], response: ChartDataResponse, columns: Column[] = [], timeUnits: TimeUnits = {}): ChartEncoding {
  const channels: ChartEncoding["channels"] = {};
  for (const [channel, value] of assigned(encoding)) {
    const wanted = fieldOf(channel, value, columns, timeUnits);
    const output = response.fields.find((item) => (wanted.name === "*" ? item.name === "*" && item.aggregate === "count" : item.table === wanted.table && item.name === wanted.name
      && item.aggregate === wanted.aggregate && item.time_unit === (wanted.time_unit ?? "none")));
    channels[channel] = { field: output?.alias ?? value.field, aggregate: "none" };
  }
  return { ...encoding, channels };
}

export function titleOf(display: ChartEncoding, response: ChartDataResponse, table: string, units: TimeUnits = {}): string {
  const numeric = (field?: string) => field !== undefined && response.columns.find((column) => column.name === field)?.kind === "num";
  const { x, y } = display.channels;
  const measure = y?.field ?? (numeric(x?.field) ? x?.field : undefined);
  const byChannel = (["x", "color"] as const).find((channel) => display.channels[channel] !== undefined && display.channels[channel]?.field !== measure);
  const by = byChannel ? display.channels[byChannel]?.field : undefined;
  const unit = byChannel ? units[byChannel] : undefined;
  const byText = by ? `${by}${unit && unit !== "none" ? ` (${UNIT_LABELS[unit]})` : ""}` : undefined;
  const label = CHART_TYPES[display.chartKind].label;
  const text = measure ? `${label}: ${measure}${byText ? ` theo ${byText}` : ""}` : `${label}: ${byText ?? table}`;
  return text.slice(0, TITLE_LIMIT);
}

export interface ManualSave { fields: ChartDataField[]; title: string; encoding: ChartEncoding }
type Loaded = { key: string; response?: ChartDataResponse; error?: string };

export function ChartBuilder({ wid, tables, initialTable, kind, saving, saveError, onBack, onSave }: {
  wid: string;
  tables: TableSchema[];
  initialTable: string | undefined;
  kind: ChartKind;
  saving: boolean;
  saveError: string;
  onBack: () => void;
  onSave: (body: ManualSave, addToPage: boolean) => void;
}) {
  // Every column of every table, named "table.column"; the table the user was looking at comes first.
  const columns = useMemo<Column[]>(() => [...tables].sort((first, second) => Number(second.name === initialTable) - Number(first.name === initialTable))
    .flatMap((table) => table.columns.map((column) => ({ ...column, name: `${table.name}.${column.name}` }))), [initialTable, tables]);
  const withCount = useMemo(() => [...columns, ROW_COUNT_COLUMN], [columns]);
  const [state, setState] = useState<{ encoding: ChartEncoding; timeUnits: TimeUnits }>(() => ({ encoding: { chartKind: kind, channels: {}, ordered: false }, timeUnits: {} }));
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const { encoding, timeUnits } = state;

  const ready = isReady(encoding);
  const fields = useMemo(() => (ready ? fieldsOf(encoding, columns, timeUnits) : []), [columns, encoding, ready, timeUnits]);
  const key = ready && fields.length > 0 ? JSON.stringify(fields) : "";
  useEffect(() => {
    if (!key) return undefined;
    let live = true;
    const timer = setTimeout(() => {
      api.chartData(wid, { fields }).then(
        (response) => { if (live) setLoaded({ key, response }); },
        (error: unknown) => { if (live) setLoaded({ key, error: error instanceof ApiError && error.detail ? error.detail : "Không thể dựng dữ liệu biểu đồ" }); },
      );
    }, DEBOUNCE_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [fields, key, wid]);

  const current = loaded?.key === key && key ? loaded : undefined;
  const response = current?.response;
  const display = useMemo(() => (response ? displayEncoding(encoding, fields, response, columns, timeUnits) : undefined), [columns, encoding, fields, response, timeUnits]);
  const rows = useMemo(() => response?.rows ?? [], [response]);
  const spec = useMemo(() => (display && response ? buildSpec(display, response.columns, rows) : null), [display, response, rows]);
  const loading = key !== "" && !current;
  const aggregated = fields.some((field) => field.aggregate !== "none");
  const valid = Boolean(display && response);
  // The backend's root table (T51a): that of the first real aggregate, else the first field; its size explains a sample.
  const rootName = (fields.find((field) => field.aggregate !== "none" && field.name !== "*") ?? fields.find((field) => field.table))?.table;
  const rootRows = tables.find((table) => table.name === rootName)?.row_count;
  const note = !response ? "" : aggregated
    ? `Gộp trên toàn bảng · ${formatNumber(response.row_count)} nhóm${response.truncated ? ` (đã cắt còn ${formatNumber(SAMPLE_ROWS)} nhóm)` : ""}`
    : response.sampled ? `Mẫu ngẫu nhiên ${formatNumber(SAMPLE_ROWS)} / ${formatNumber(rootRows ?? response.row_count)} dòng` : `${formatNumber(response.row_count)} dòng`;
  const kpiField = display?.channels.y?.field;
  const kpi = display?.chartKind === "kpi" && response ? displayValue(rows[0]?.[response.columns.findIndex((column) => column.name === kpiField)]).text : "";
  const save = (addToPage: boolean) => {
    if (!display || !response || saving) return;
    const units: TimeUnits = {};
    for (const [channel, value] of assigned(encoding)) units[channel] = unitOf(channel, value, columns, timeUnits);
    onSave({ fields, title: titleOf(display, response, rootName ?? "", units), encoding: display }, addToPage);
  };

  const aggregateFor = (chartKind: ChartKind, column: Column) => dropAggregate(chartKind, column, columns);
  const fieldMenu = (field: string) => {
    const name = field === "*" ? ROW_COUNT : field;
    const column = withCount.find((item) => item.name === name);
    if (!column) return [];
    return chartChannels(encoding.chartKind).filter((channel) => accepts(encoding.chartKind, channel, column)).map((channel) => ({
      label: channelLabels[channel],
      onPick: () => {
        const result = assignChannel(encoding, channel, name, withCount, [], aggregateFor);
        if (result.encoding) setState({ encoding: result.encoding, timeUnits });
      },
    }));
  };

  return <section className="chart-builder" aria-label="Biểu đồ mới">
    <div className="chart-builder-side">
      <h2 className="chart-builder-title">Loại biểu đồ</h2>
      <div className="chart-kind-list">
        {CHART_GROUPS.map((group) => <div className="chart-kind-group" role="group" aria-label={group.label} key={group.label}>
          <h3>{group.label}</h3>
          {group.kinds.map((item) => <button type="button" className={item === encoding.chartKind ? "chart-kind-row active" : "chart-kind-row"} aria-pressed={item === encoding.chartKind}
            onClick={() => setState({ encoding: keepCompatible(encoding, item, withCount), timeUnits })} key={item}>
            <ChartGlyph kind={item} size={20} /><span>{CHART_TYPES[item].label}</span>
          </button>)}
        </div>)}
      </div>
      <div className="chart-builder-shelf">
        <EncodingShelf columns={columns} rows={[]} encoding={encoding} rowCount qualified showKinds={false} showFields={false} aggregateFor={aggregateFor}
          onChange={(value) => setState({ encoding: value, timeUnits })}
          timeUnits={timeUnits} onTimeUnit={(channel, unit) => setState({ encoding, timeUnits: { ...timeUnits, [channel]: unit } })} />
      </div>
    </div>
    <div className="chart-builder-main">
      <header className="chart-builder-head">
        <button type="button" className="chart-builder-back" onClick={onBack}><ArrowLeft size={14} strokeWidth={1.75} aria-hidden />Quay lại</button>
        <h2>Biểu đồ mới · {CHART_TYPES[encoding.chartKind].label}</h2>
        <div className="chart-builder-actions">
          <button type="button" disabled={!valid || saving} onClick={() => save(false)}>Lưu vào phiên</button>
          <button type="button" className="primary" disabled={!valid || saving} onClick={() => save(true)}>Lưu và thêm vào Tổng quan</button>
        </div>
      </header>
      {saveError && <div className="notice error chart-builder-notice">{saveError}</div>}
      {response?.fanout && <div className="notice warning chart-builder-notice">{FANOUT_WARNING}</div>}
      <div className="chart-builder-preview">
        <div className="chart-builder-stage">
          {!ready ? <p className="chart-builder-empty">{EMPTY_HINT}</p>
            : current?.error ? <div className="notice error">{current.error}</div>
            : loading ? <div className="skeleton" aria-label="Đang tải biểu đồ"><div /><div /><div /></div>
            : display?.chartKind === "kpi" ? <div className="kpi"><strong>{kpi}</strong><span>{columnTitle(response?.columns.find((column) => column.name === kpiField), kpiField ?? "")}</span></div>
            : display?.chartKind === "table" && response ? <DataTable columns={response.columns} rows={rows.slice(0, 20)} computed={false} />
            : spec ? <ChartView id="manual-preview" spec={spec} onView={noop} /> : null}
        </div>
        {note && <p className="chart-builder-note">{note}</p>}
      </div>
    </div>
    <DataPane mode="fields" wid={wid} tables={tables} selected={initialTable} fieldMenu={fieldMenu} />
  </section>;
}
