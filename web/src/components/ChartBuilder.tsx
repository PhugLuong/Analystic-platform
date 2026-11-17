import { useEffect, useMemo, useState } from "react";
import { ArrowLeft } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { ChartDataField, ChartDataResponse, Column, TableSchema, TimeUnit } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { DEFAULT_TIME_UNIT, ROW_COUNT, isRowCount, pickDefaults } from "../chart/manualDefaults";
import { CHART_TYPES, type Aggregate, type Channel, type ChannelField, type ChartEncoding, type ChartKind } from "../chart/chartTypes";
import { displayValue, formatNumber } from "../format";
import { ChartView } from "./ChartView";
import { DataTable } from "./ResultParts";
import { EncodingShelf } from "./EncodingShelf";

const DEBOUNCE_MS = 400;
const TITLE_LIMIT = 200;
const MAX_FIELDS = 4;
const SAMPLE_ROWS = 5000;
const PREFIX: Record<Exclude<Aggregate, "none">, string> = { sum: "tong_", mean: "tb_", count: "dem_", min: "nho_nhat_", max: "lon_nhat_" };
const CHANNELS: Channel[] = ["x", "y", "color", "size"];
const noop = () => undefined;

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

/** The unit a channel is cut by: only a time column that is not aggregated, month unless the user chose another. */
function unitOf(channel: Channel, value: ChannelField, columns: Column[], timeUnits: TimeUnits): TimeUnit {
  const column = columns.find((item) => item.name === value.field);
  return column?.kind === "time" && value.aggregate === "none" ? timeUnits[channel] ?? DEFAULT_TIME_UNIT : "none";
}

function fieldOf(channel: Channel, value: ChannelField, columns: Column[], timeUnits: TimeUnits): ChartDataField {
  if (isRowCount(value.field, columns)) return { name: "*", aggregate: "count" };
  const unit = unitOf(channel, value, columns, timeUnits);
  return unit === "none" ? { name: value.field, aggregate: value.aggregate } : { name: value.field, aggregate: value.aggregate, time_unit: unit };
}

const same = (first: ChartDataField, second: ChartDataField) => first.name === second.name && first.aggregate === second.aggregate && (first.time_unit ?? "none") === (second.time_unit ?? "none");

/** Fields sent to the backend: the distinct (column, aggregate, time unit) triples of the channels; a table chart shows the first columns raw. */
export function fieldsOf(encoding: ChartEncoding, columns: Column[], timeUnits: TimeUnits = {}): ChartDataField[] {
  if (encoding.chartKind === "table") return columns.slice(0, MAX_FIELDS).map((column) => ({ name: column.name, aggregate: "none" }));
  const fields: ChartDataField[] = [];
  for (const [channel, value] of assigned(encoding)) {
    const field = fieldOf(channel, value, columns, timeUnits);
    if (!fields.some((item) => same(item, field))) fields.push(field);
  }
  return fields;
}

/** Output columns in the backend's order (T50a): plain columns first, then one alias per aggregate. */
function outputOf(fields: ChartDataField[]): Array<ChartDataField & { alias: string }> {
  const output = fields.filter((field) => field.aggregate === "none").map((field) => ({ ...field, alias: field.name }));
  for (const field of fields) {
    if (field.aggregate === "none") continue;
    let alias = field.name === "*" ? ROW_COUNT : `${PREFIX[field.aggregate]}${field.name}`;
    while (output.some((item) => item.alias === alias)) alias += "_";
    output.push({ ...field, alias });
  }
  return output;
}

/** The encoding of the chart actually drawn: every channel points at the column the API returned (an alias once aggregated), never aggregated again. */
export function displayEncoding(encoding: ChartEncoding, fields: ChartDataField[], response: ChartDataResponse, columns: Column[] = [], timeUnits: TimeUnits = {}): ChartEncoding {
  const output = outputOf(fields);
  const channels: ChartEncoding["channels"] = {};
  for (const [channel, value] of assigned(encoding)) {
    const wanted = fieldOf(channel, value, columns, timeUnits);
    const index = output.findIndex((item) => same(item, wanted));
    const alias = (index >= 0 ? response.columns[index]?.name ?? output[index].alias : undefined) ?? value.field;
    channels[channel] = { field: alias, aggregate: "none" };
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

export interface ManualSave { table: string; fields: ChartDataField[]; title: string; encoding: ChartEncoding }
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
  const [table, setTable] = useState(() => tables.find((item) => item.name === initialTable)?.name ?? tables[0]?.name ?? "");
  const schema = tables.find((item) => item.name === table);
  const columns = useMemo(() => schema?.columns ?? [], [schema]);
  const [preview, setPreview] = useState<{ table: string; rows: unknown[][] } | null>(null);
  const [state, setState] = useState<{ table: string; encoding: ChartEncoding; timeUnits: TimeUnits } | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    let live = true;
    api.workspacePreview(wid, table).then(
      (value) => { if (live) setPreview({ table, rows: value.rows }); },
      () => { if (live) setPreview({ table, rows: [] }); },
    );
    return () => { live = false; };
  }, [table, wid]);
  // The shelf is (re)filled once the preview of the chosen table is known: the defaults need its rows.
  const previewRows = preview?.table === table ? preview.rows : undefined;
  if (previewRows && state?.table !== table) setState({ table, ...pickDefaults(kind, columns, previewRows) });
  const encoding = state?.table === table ? state.encoding : undefined;
  const timeUnits = useMemo<TimeUnits>(() => (state?.table === table ? state.timeUnits : {}), [state, table]);

  const ready = encoding !== undefined && isReady(encoding);
  const fields = useMemo(() => (encoding && ready ? fieldsOf(encoding, columns, timeUnits) : []), [columns, encoding, ready, timeUnits]);
  const key = ready && fields.length > 0 ? JSON.stringify([table, fields]) : "";
  useEffect(() => {
    if (!key) return undefined;
    let live = true;
    const timer = setTimeout(() => {
      api.chartData(wid, { table, fields }).then(
        (response) => { if (live) setLoaded({ key, response }); },
        (error: unknown) => { if (live) setLoaded({ key, error: error instanceof ApiError && error.detail ? error.detail : "Không thể dựng dữ liệu biểu đồ" }); },
      );
    }, DEBOUNCE_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [fields, key, table, wid]);

  const current = loaded?.key === key && key ? loaded : undefined;
  const response = current?.response;
  const display = useMemo(() => (encoding && response ? displayEncoding(encoding, fields, response, columns, timeUnits) : undefined), [columns, encoding, fields, response, timeUnits]);
  const rows = useMemo(() => response?.rows ?? [], [response]);
  const spec = useMemo(() => (display && response ? buildSpec(display, response.columns, rows) : null), [display, response, rows]);
  const loading = key !== "" && !current;
  const aggregated = fields.some((field) => field.aggregate !== "none");
  const valid = Boolean(display && response);
  const note = !response ? "" : aggregated
    ? `Gộp trên toàn bảng · ${formatNumber(response.row_count)} nhóm${response.truncated ? ` (đã cắt còn ${formatNumber(SAMPLE_ROWS)} nhóm)` : ""}`
    : response.sampled ? `Mẫu ngẫu nhiên ${formatNumber(SAMPLE_ROWS)} / ${formatNumber(schema?.row_count ?? response.row_count)} dòng` : `${formatNumber(response.row_count)} dòng`;
  const kpiField = display?.channels.y?.field;
  const kpi = display?.chartKind === "kpi" && response ? displayValue(rows[0]?.[response.columns.findIndex((column) => column.name === kpiField)]).text : "";
  const save = (addToPage: boolean) => {
    if (!display || !response || saving) return;
    const units: TimeUnits = {};
    if (encoding) for (const [channel, value] of assigned(encoding)) units[channel] = unitOf(channel, value, columns, timeUnits);
    onSave({ table, fields, title: titleOf(display, response, table, units), encoding: display }, addToPage);
  };

  return <section className="chart-builder" aria-label="Biểu đồ mới">
    <header className="chart-builder-head">
      <button type="button" className="chart-builder-back" onClick={onBack}><ArrowLeft size={14} strokeWidth={1.75} aria-hidden />Quay lại</button>
      <h2>Biểu đồ mới</h2>
      <label className="chart-builder-table">Bảng
        <select aria-label="Bảng" value={table} onChange={(event) => { setTable(event.target.value); setLoaded(null); }}>
          {tables.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
        </select>
      </label>
    </header>
    <div className="chart-builder-body">
      <div className="chart-builder-shelf">
        {encoding ? <EncodingShelf columns={columns} rows={previewRows ?? []} encoding={encoding} rowCount
          onChange={(value) => setState({ table, encoding: value, timeUnits })}
          timeUnits={timeUnits} onTimeUnit={(channel, unit) => setState({ table, encoding, timeUnits: { ...timeUnits, [channel]: unit } })} />
          : <p className="muted">Đang tải bảng…</p>}
      </div>
      <div className="chart-builder-preview">
        <div className="chart-builder-stage">
          {!ready ? <p className="chart-builder-empty">Kéo trường vào các kênh có dấu * để xem biểu đồ</p>
            : current?.error ? <div className="notice error">{current.error}</div>
            : loading ? <div className="skeleton" aria-label="Đang tải biểu đồ"><div /><div /><div /></div>
            : display?.chartKind === "kpi" ? <div className="kpi"><strong>{kpi}</strong><span>{kpiField}</span></div>
            : display?.chartKind === "table" && response ? <DataTable columns={response.columns} rows={rows.slice(0, 20)} computed={false} />
            : spec ? <ChartView id="manual-preview" spec={spec} onView={noop} /> : null}
        </div>
        {note && <p className="chart-builder-note">{note}</p>}
      </div>
    </div>
    <footer className="chart-builder-foot">
      {saveError && <div className="notice error">{saveError}</div>}
      <button type="button" disabled={!valid || saving} onClick={() => save(false)}>Lưu vào phiên</button>
      <button type="button" className="primary" disabled={!valid || saving} onClick={() => save(true)}>Lưu và thêm vào Tổng quan</button>
    </footer>
  </section>;
}
