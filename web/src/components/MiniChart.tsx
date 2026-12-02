import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ResultRecord } from "../api/types";
import { buildSpec, compactSpec } from "../chart/buildSpec";
import type { ChartEncoding } from "../chart/chartTypes";
import { kpiLabel } from "../chart/kpiLabel";
import { columnTitle } from "../chart/title";
import { displayValue } from "../format";
import { ChartView } from "./ChartView";

// Stable identity: ChartView re-embeds the chart whenever `onView` changes.
const ignoreView = () => undefined;

export function MiniChart({ record, encoding, selected, onOpen, onResult }: {
  record: ResultRecord;
  encoding: ChartEncoding;
  selected: boolean;
  onOpen: (id: string) => void;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
}) {
  const root = useRef<HTMLButtonElement>(null);
  const requested = useRef(new Set<string>());
  const [loadFailed, setLoadFailed] = useState(false);
  const rows = useMemo(() => record.rows ?? [], [record.rows]);
  const spec = useMemo(() => {
    const value = buildSpec(encoding, record.columns, rows);
    return value ? compactSpec(value) : null;
  }, [encoding, record.columns, rows]);
  const load = useCallback(() => {
    if (requested.current.has(record.id)) return;
    requested.current.add(record.id);
    void Promise.resolve(onResult(record.id)).then(
      (loaded) => { if (loaded === undefined) setLoadFailed(true); },
      () => setLoadFailed(true),
    );
  }, [onResult, record.id]);

  const eligible = record.status === "ok" && !record.document && encoding.chartKind !== "table";
  useEffect(() => {
    if (!eligible || record.rows !== undefined || requested.current.has(record.id)) return;
    if (typeof IntersectionObserver === "undefined") { load(); return; }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) { load(); observer.disconnect(); }
    }, { rootMargin: "200px" });
    if (root.current) observer.observe(root.current);
    return () => observer.disconnect();
  }, [eligible, load, record.id, record.rows]);

  if (!eligible || loadFailed) return null;
  const pending = record.rows === undefined;
  if (!pending && encoding.chartKind !== "kpi" && !spec) return null;
  const kpiField = encoding.channels.y?.field;
  const kpiName = kpiLabel(encoding, record.columns, rows[0]);
  const kpiIndex = record.columns.findIndex((column) => column.name === kpiField);
  return <button ref={root} type="button" className={`mini-chart${selected ? " selected" : ""}`}
    aria-label={`Mở kết quả ${record.id}`} onClick={() => onOpen(record.id)}>
    {pending ? <span className="skeleton" aria-label="Đang tải biểu đồ" />
      : encoding.chartKind === "kpi" ? <span className="mini-chart-kpi">{kpiName && <b className="kpi-label">{kpiName}</b>}<small>{columnTitle(record.columns[kpiIndex], kpiField ?? "")}</small><strong>{displayValue(rows[0]?.[kpiIndex]).text}</strong></span>
        : spec ? <ChartView id={record.id} spec={spec} onView={ignoreView} /> : null}
  </button>;
}
