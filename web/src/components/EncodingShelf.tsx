import { useEffect, useRef, useState, type DragEvent } from "react";
import { X } from "lucide-react";

import type { Column } from "../api/types";
import {
  accepts,
  canBuild,
  chartChannels,
  CHART_TYPES,
  switchKind,
  type Aggregate,
  type Channel,
  type ChartEncoding,
  type ChartKind,
} from "../chart/chartTypes";
import { KindIcon } from "./KindIcon";

const channelLabels: Record<Channel, string> = { x: "x", y: "y", color: "màu", size: "kích thước" };
const aggregateLabels: Array<[Aggregate, string]> = [["none", "Không gộp"], ["sum", "Tổng"], ["mean", "Trung bình"], ["count", "Đếm"], ["min", "Nhỏ nhất"], ["max", "Lớn nhất"]];

function validStoredEncoding(value: unknown, columns: Column[]): value is ChartEncoding {
  if (!value || typeof value !== "object") return false;
  const candidate = value as ChartEncoding;
  if (!(candidate.chartKind in CHART_TYPES) || typeof candidate.ordered !== "boolean" || !candidate.channels || canBuild(candidate.chartKind, columns).ok === false) return false;
  const available = chartChannels(candidate.chartKind);
  for (const [channel, assigned] of Object.entries(candidate.channels)) {
    const column = columns.find((item) => item.name === assigned?.field);
    if (!available.includes(channel as Channel) || !column || !assigned || !aggregateLabels.some(([value]) => value === assigned.aggregate)
      || !accepts(candidate.chartKind, channel as Channel, column)) return false;
  }
  return Object.keys(CHART_TYPES[candidate.chartKind].required).every((channel) => candidate.channels[channel as Channel]);
}

export function EncodingShelf({ sid, rid, columns, rows, encoding, onChange }: {
  sid: string;
  rid: string;
  columns: Column[];
  rows: unknown[][];
  encoding: ChartEncoding;
  onChange: (encoding: ChartEncoding) => void;
}) {
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<Channel | null>(null);
  const [error, setError] = useState("");
  const [menuField, setMenuField] = useState<string | null>(null);
  const skipPersist = useRef(false);
  const onChangeRef = useRef(onChange);
  const storageKey = `viqa.enc.${sid}.${rid}`;
  const config = CHART_TYPES[encoding.chartKind];

  useEffect(() => { onChangeRef.current = onChange; }, [onChange]);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(storageKey);
      const parsed: unknown = saved ? JSON.parse(saved) : null;
      if (validStoredEncoding(parsed, columns)) {
        skipPersist.current = true;
        onChangeRef.current(parsed);
      }
    } catch { /* Storage can be unavailable or contain malformed JSON. */ }
  }, [columns, storageKey]);

  useEffect(() => {
    if (skipPersist.current) { skipPersist.current = false; return; }
    try { localStorage.setItem(storageKey, JSON.stringify(encoding)); } catch { /* Storage can be unavailable. */ }
  }, [encoding, storageKey]);

  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setMenuField(null); };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);

  const defaultAggregate = (column: Column, channel: Channel): Aggregate => {
    if (column.kind !== "num" || encoding.chartKind === "histogram") return "none";
    const dimensions = Object.entries(encoding.channels)
      .filter(([key, assigned]) => key !== channel && columns.find((item) => item.name === assigned?.field)?.kind !== "num")
      .map(([, assigned]) => columns.findIndex((item) => item.name === assigned?.field))
      .filter((index) => index >= 0);
    if (dimensions.length === 0) return "none";
    const groups = rows.map((row) => JSON.stringify(dimensions.map((index) => row[index])));
    return new Set(groups).size < groups.length ? "sum" : "none";
  };
  const assign = (channel: Channel, fieldName: string) => {
    const column = columns.find((item) => item.name === fieldName);
    if (!column || !accepts(encoding.chartKind, channel, column)) {
      setError(`Kênh ${channelLabels[channel]} cần trường ${requiredKind(encoding.chartKind, channel)}`);
      return;
    }
    setError("");
    setMenuField(null);
    onChange({ ...encoding, channels: { ...encoding.channels, [channel]: { field: column.name, aggregate: defaultAggregate(column, channel) } } });
  };
  const drop = (event: DragEvent, channel: Channel) => {
    event.preventDefault();
    const fieldName = event.dataTransfer.getData("text/plain") || dragged || "";
    assign(channel, fieldName);
    setDragged(null);
    setOver(null);
  };

  return <section className="encoding">
    <h2>LOẠI BIỂU ĐỒ</h2>
    <div className="chart-types">{(Object.entries(CHART_TYPES) as Array<[ChartKind, typeof config]>).map(([kind, item]) => {
      const result = canBuild(kind, columns); const Icon = item.icon;
      return <button type="button" className={encoding.chartKind === kind ? "active icon-button" : "icon-button"} aria-label={item.label}
        title={result.ok ? item.label : result.reason} disabled={!result.ok} onClick={() => onChange(switchKind(encoding, kind, columns))} key={kind}>
        <Icon size={16} strokeWidth={1.75} aria-hidden />
      </button>;
    })}</div>
    <div className="encoding-grid">
      <div className="field-list"><h2>TRƯỜNG</h2>{columns.map((column) => <div className="field-item" key={column.name}>
        <button type="button" draggable aria-label={`Trường ${column.name}`} onDragStart={(event) => { setDragged(column.name); event.dataTransfer.setData("text/plain", column.name); event.dataTransfer.effectAllowed = "move"; }}
          onClick={() => setMenuField(menuField === column.name ? null : column.name)}><KindIcon kind={column.kind} />{column.name}</button>
        {menuField === column.name && <div className="assign-menu" role="menu" aria-label={`Gán trường ${column.name}`}><span>Gán vào:</span>{chartChannels(encoding.chartKind)
          .filter((channel) => accepts(encoding.chartKind, channel, column))
          .map((channel) => <button type="button" role="menuitem" onClick={() => assign(channel, column.name)} key={channel}>{channelLabels[channel]}</button>)}</div>}
      </div>)}</div>
      <div className="channel-list"><h2>KÊNH</h2>{chartChannels(encoding.chartKind).map((channel) => {
        const assigned = encoding.channels[channel];
        const column = columns.find((item) => item.name === assigned?.field);
        const isValidDrag = Boolean(dragged && columns.some((item) => item.name === dragged && accepts(encoding.chartKind, channel, item)));
        return <div className="channel-row" key={channel}><span>{channelLabels[channel]}{config.required[channel] ? " *" : ""}</span><div role="group" aria-label={`Kênh ${channelLabels[channel]}`}
          className={`channel-drop${over === channel && isValidDrag ? " valid" : ""}${over === channel && dragged && !isValidDrag ? " invalid" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setOver(channel); }} onDragLeave={() => setOver(null)} onDrop={(event) => drop(event, channel)}>
          {assigned && column ? <><div className="assigned-field"><KindIcon kind={column.kind} /><span>{column.name}</span>
            {column.kind === "num" && encoding.chartKind !== "histogram" && <select aria-label={`Gộp kênh ${channelLabels[channel]}`} value={assigned.aggregate}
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
