import type { PageCardInput, PageView, PageViewInput, ResultRecord } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import type { ChartEncoding } from "../chart/defaultEncoding";

export function cardFor(sid: string, record: ResultRecord, encoding: ChartEncoding): PageCardInput {
  const kind = encoding.chartKind === "kpi" ? "kpi" : buildSpec(encoding, record.columns, record.rows ?? []) ? "chart" : "table";
  return {
    id: `${record.id}-${sid.replace(/[^A-Za-z0-9]/g, "").slice(0, 12)}`,
    kind,
    width: kind === "kpi" ? 2 : 3,
    session_id: sid,
    result_id: record.id,
    encoding,
  };
}

export function hasResult(page: PageView | null, sid: string, rid: string): boolean {
  return page?.items.some((item) => item.session_id === sid && item.result_id === rid) ?? false;
}

export function toInput(page: PageView): PageViewInput {
  return {
    title: page.title,
    subtitle: page.subtitle,
    items: page.items.map((item) => ({
      id: item.id,
      kind: item.kind,
      width: item.width,
      ...(item.session_id !== undefined ? { session_id: item.session_id } : {}),
      ...(item.result_id !== undefined ? { result_id: item.result_id } : {}),
      ...(item.encoding !== undefined ? { encoding: item.encoding } : {}),
      ...(item.text !== undefined ? { text: item.text } : {}),
    })),
  };
}

export function move(items: PageView["items"], id: string, direction: -1 | 1): PageView["items"] {
  const index = items.findIndex((item) => item.id === id);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= items.length) return items;
  const next = [...items];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

export function remove(items: PageView["items"], id: string): PageView["items"] {
  return items.filter((item) => item.id !== id);
}

export function resize(items: PageView["items"], id: string, width: 3 | 6): PageView["items"] {
  return items.map((item) => item.id === id ? { ...item, width } : item);
}

export function noteCard(text: string): PageCardInput {
  return { id: `n${Math.random().toString(36).slice(2, 12)}`, kind: "note", width: 6, text };
}
