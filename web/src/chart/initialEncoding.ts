import type { ResultRecord } from "../api/types";
import { defaultEncoding } from "./defaultEncoding";
import { accepts, CHART_TYPES, type Aggregate, type Channel, type ChartEncoding, type ChartKind } from "./chartTypes";

const AGGREGATES = new Set<Aggregate>(["none", "sum", "mean", "count", "min", "max"]);

function validEncoding(value: unknown, record: ResultRecord): value is ChartEncoding {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<ChartEncoding>;
  if (typeof candidate.chartKind !== "string"
    || !Object.prototype.hasOwnProperty.call(CHART_TYPES, candidate.chartKind)
    || typeof candidate.ordered !== "boolean"
    || !candidate.channels || typeof candidate.channels !== "object") return false;
  const kind = candidate.chartKind as ChartKind;
  for (const [channelName, assigned] of Object.entries(candidate.channels)) {
    const channel = channelName as Channel;
    const column = record.columns.find((item) => item.name === assigned?.field);
    // A saved encoding comes back as the user sent it; an unknown aggregate would break the Vega-Lite spec.
    if (!column || !accepts(kind, channel, column) || !AGGREGATES.has(assigned?.aggregate as Aggregate)) return false;
  }
  return Object.keys(CHART_TYPES[kind].required)
    .every((channel) => Boolean(candidate.channels?.[channel as Channel]));
}

export function initialEncoding(record: ResultRecord): ChartEncoding {
  if (validEncoding(record.encoding, record)) return record.encoding;
  if (validEncoding(record.chart_spec, record)) {
    const { chartKind, channels, ordered } = record.chart_spec;
    return { chartKind, channels, ordered };
  }
  return defaultEncoding(record.columns, record.rows ?? [], record.ordered);
}
