/** A small, safe Markdown reader for ViSight reports. It only produces data: text is never interpreted as HTML. */

export type Inline = { kind: "text" | "strong" | "em" | "code"; text: string };
export interface ListItem { text: string; children: ListBlock | null }
export interface ListBlock { type: "list"; ordered: boolean; start: number; items: ListItem[] }
export type Block =
  | { type: "heading"; level: 1 | 2 | 3; text: string }
  | { type: "paragraph"; text: string }
  | ListBlock
  | { type: "quote"; text: string }
  | { type: "table"; header: string[]; rows: string[][] }
  | { type: "rule" }
  | { type: "chart"; ref: string; caption: string };

const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const LIST = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
const CHART = /^!\[([^\]]*)\]\(chart:\/\/(F\d+)\)\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const TABLE_ROW = /^\s*\|.*$/;
const TABLE_RULE = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;

const isImageStart = (line: string) => line.trimStart().startsWith("![");
const isBlockStart = (line: string) => HEADING.test(line) || RULE.test(line) || LIST.test(line) || QUOTE.test(line) || TABLE_ROW.test(line) || isImageStart(line);

const splitCells = (line: string): string[] => {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
};

function buildList(lines: Array<{ indent: number; ordered: boolean; number: number; text: string }>): ListBlock {
  const base = lines[0].indent;
  const items: ListItem[] = [];
  let nested: typeof lines = [];
  const flush = () => {
    if (!nested.length || !items.length) { nested = []; return; }
    items[items.length - 1].children = buildList(nested);
    nested = [];
  };
  for (const line of lines) {
    if (line.indent > base + 1 && items.length) nested.push(line);
    else { flush(); items.push({ text: line.text, children: null }); }
  }
  flush();
  return { type: "list", ordered: lines[0].ordered, start: lines[0].ordered ? lines[0].number : 1, items };
}

/** Splits text into blocks. Unfinished input (a draft cut anywhere) never throws: what is not yet a whole block is dropped or kept as text. */
export function parseMarkdown(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ type: "heading", level: Math.min(heading[1].length, 3) as 1 | 2 | 3, text: heading[2] });
      index += 1; continue;
    }
    if (RULE.test(line)) { blocks.push({ type: "rule" }); index += 1; continue; }
    if (isImageStart(line)) {
      const chart = CHART.exec(line.trim());
      if (chart) blocks.push({ type: "chart", ref: chart[2], caption: chart[1].trim() });
      else if (/^!\[[^\]]*\]\([^)]*\)\s*$/.test(line.trim()) && !line.includes("chart://")) blocks.push({ type: "paragraph", text: line.trim() });
      // Anything else starting with "![" is a chart line that is still being typed: show nothing yet.
      index += 1; continue;
    }
    if (QUOTE.test(line)) {
      const parts: string[] = [];
      while (index < lines.length && QUOTE.test(lines[index])) { parts.push(QUOTE.exec(lines[index])![1]); index += 1; }
      blocks.push({ type: "quote", text: parts.join(" ").trim() });
      continue;
    }
    if (TABLE_ROW.test(line)) {
      if (index + 1 < lines.length && TABLE_RULE.test(lines[index + 1]) && lines[index + 1].includes("-")) {
        const header = splitCells(line);
        index += 2;
        const rows: string[][] = [];
        while (index < lines.length && TABLE_ROW.test(lines[index])) { rows.push(splitCells(lines[index])); index += 1; }
        blocks.push({ type: "table", header, rows });
      } else if (index + 1 >= lines.length) {
        index += 1; // the header row of a table whose separator has not arrived yet
      } else {
        blocks.push({ type: "paragraph", text: line.trim() }); index += 1;
      }
      continue;
    }
    const first = LIST.exec(line);
    if (first) {
      const entries: Array<{ indent: number; ordered: boolean; number: number; text: string }> = [];
      while (index < lines.length) {
        const current = lines[index];
        const match = LIST.exec(current);
        if (match && !RULE.test(current)) {
          entries.push({ indent: match[1].length, ordered: /\d/.test(match[2]), number: parseInt(match[2], 10) || 1, text: match[3].trim() });
          index += 1;
        } else if (current.trim() && /^\s+\S/.test(current) && entries.length && !isBlockStart(current.trim())) {
          entries[entries.length - 1].text += ` ${current.trim()}`; index += 1;
        } else break;
      }
      blocks.push(buildList(entries));
      continue;
    }
    const parts: string[] = [];
    while (index < lines.length && lines[index].trim() && (parts.length === 0 || !isBlockStart(lines[index]))) { parts.push(lines[index].trim()); index += 1; }
    blocks.push({ type: "paragraph", text: parts.join(" ") });
  }
  return blocks;
}

/** `**bold**`, `*italic*` and `` `code` `` only; a link shows its text and drops the address; an unclosed mark stays literal. */
export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let buffer = "";
  const push = (kind: Inline["kind"], value: string) => {
    if (kind === "text") buffer += value;
    else { if (buffer) { out.push({ kind: "text", text: buffer }); buffer = ""; } out.push({ kind, text: value }); }
  };
  let i = 0;
  while (i < text.length) {
    const rest = text.slice(i);
    const char = text[i];
    if (char === "`") {
      const end = text.indexOf("`", i + 1);
      if (end > i + 1) { push("code", text.slice(i + 1, end)); i = end + 1; continue; }
    } else if (rest.startsWith("**")) {
      const end = text.indexOf("**", i + 2);
      if (end > i + 2) { push("strong", text.slice(i + 2, end)); i = end + 2; continue; }
    } else if (char === "*" && text[i + 1] !== undefined && !/\s/.test(text[i + 1])) {
      const end = text.indexOf("*", i + 1);
      if (end > i + 1 && text[end - 1] !== " " && text[end + 1] !== "*") { push("em", text.slice(i + 1, end)); i = end + 1; continue; }
    } else if (char === "[" || rest.startsWith("![")) {
      const link = /^!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)/.exec(rest);
      if (link) { push("text", link[1]); i += link[0].length; continue; }
    }
    push("text", char);
    i += 1;
  }
  if (buffer) out.push({ kind: "text", text: buffer });
  return out;
}

/** The `# ` title of a Markdown text, or null when there is none. */
export function markdownTitle(text: string): string | null {
  for (const line of text.split("\n")) {
    const match = /^#\s+(.+?)\s*#*\s*$/.exec(line);
    if (match) return match[1].trim();
  }
  return null;
}

/** The text for the clipboard: chart lines become "[Biểu đồ: caption]". */
export function copyText(text: string): string {
  return text.replace(/^!\[([^\]]*)\]\(chart:\/\/F\d+\)[ \t]*$/gm, (_all, caption: string) => `[Biểu đồ: ${caption.trim()}]`);
}

export type Format = "bold" | "italic" | "heading" | "list" | "ordered" | "quote";

/** Applies one editor button to the selection `[start, end)`: inline marks wrap it, line marks prefix every line it touches. */
export function applyFormat(value: string, start: number, end: number, format: Format): { value: string; start: number; end: number } {
  if (format === "bold" || format === "italic") {
    const mark = format === "bold" ? "**" : "*";
    const selected = value.slice(start, end) || (format === "bold" ? "đậm" : "nghiêng");
    const next = `${value.slice(0, start)}${mark}${selected}${mark}${value.slice(end)}`;
    return { value: next, start: start + mark.length, end: start + mark.length + selected.length };
  }
  const lineStart = value.lastIndexOf("\n", start - 1) + 1;
  const lineEndAt = value.indexOf("\n", end);
  const lineEnd = lineEndAt < 0 ? value.length : lineEndAt;
  const lines = value.slice(lineStart, lineEnd).split("\n");
  const prefixed = lines.map((line, index) => `${format === "heading" ? "## " : format === "list" ? "- " : format === "quote" ? "> " : `${index + 1}. `}${line}`);
  const block = prefixed.join("\n");
  return { value: `${value.slice(0, lineStart)}${block}${value.slice(lineEnd)}`, start: lineStart, end: lineStart + block.length };
}
