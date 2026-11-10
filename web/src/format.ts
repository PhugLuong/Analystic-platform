export function formatNumber(value: number): string {
  return new Intl.NumberFormat("vi-VN", {
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    maximumFractionDigits: Number.isInteger(value) ? 0 : 2,
  }).format(value);
}

export function formatTime(value: string): string {
  const normalized = value.replace(" ", "T");
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/.exec(normalized);
  if (!match) return value;
  return match[2] === "00" && match[3] === "00" ? match[1] : `${match[1]} ${match[2]}:${match[3]}`;
}

export function displayValue(value: unknown, kind?: string): { text: string; title?: string } {
  if (value === null || value === undefined) return { text: "—" };
  if (typeof value === "number") return { text: formatNumber(value) };
  if (kind === "time") return { text: formatTime(String(value)) };
  const text = String(value);
  return /^[0-9a-f]{32}$/i.test(text) ? { text: `${text.slice(0, 8)}…`, title: text } : { text };
}
