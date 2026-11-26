import { Fragment, type ReactNode } from "react";

import { parseInline, type Block, type ListBlock } from "../report/markdown";

export const DECISIONS_HEADING = "Đề xuất quyết định";
const PRIORITY = /^(.*?)\s*Ưu tiên:\s*(Cao|Trung bình|Thấp)\.?\s*$/s;
const DECISION_LABELS = /\s(?=(?:Căn cứ|Hành động|Chỉ số theo dõi):)/;
const priorityClass = (value: string) => value === "Cao" ? "high" : value === "Thấp" ? "low" : "mid";

export function Inlines({ text }: { text: string }) {
  return <>{parseInline(text).map((part, index) => part.kind === "strong" ? <strong key={index}>{part.text}</strong>
    : part.kind === "em" ? <em key={index}>{part.text}</em> : part.kind === "code" ? <code key={index}>{part.text}</code>
      : <Fragment key={index}>{part.text}</Fragment>)}</>;
}

function ListView({ list, className }: { list: ListBlock; className: string }) {
  const Tag = list.ordered ? "ol" : "ul";
  return <Tag className={className} start={list.ordered && list.start !== 1 ? list.start : undefined}>
    {list.items.map((item, index) => <li key={index}><Inlines text={item.text} />{item.children && <ListView list={item.children} className="story-sublist" />}</li>)}
  </Tag>;
}

function DecisionList({ list, className }: { list: ListBlock; className: string }) {
  return <div className={`story-decision-list ${className}`.trim()}>{list.items.map((item, index) => {
    const priority = PRIORITY.exec(item.text);
    const parts = (priority ? priority[1] : item.text).split(DECISION_LABELS);
    return <div className="decision-card" key={index}>
      <p className="decision-title"><Inlines text={parts[0]} /></p>
      {parts.slice(1).map((part, partIndex) => {
        const colon = part.indexOf(":");
        return <p className="decision-line" key={partIndex}><strong>{part.slice(0, colon + 1)}</strong> <Inlines text={part.slice(colon + 1).trim()} /></p>;
      })}
      {priority && <span className={`priority-pill priority-${priorityClass(priority[2])}`}>Ưu tiên: {priority[2]}</span>}
    </div>;
  })}</div>;
}

function BlockView({ block, className, decisions, chart }: { block: Block; className: string; decisions: boolean; chart?: (ref: string, caption: string) => ReactNode }) {
  switch (block.type) {
    case "heading": {
      const Tag = block.level === 1 ? "h1" : block.level === 2 ? "h2" : "h3";
      return <Tag className={className}><Inlines text={block.text} /></Tag>;
    }
    case "paragraph": return <p className={className}><Inlines text={block.text} /></p>;
    case "list": return decisions && block.ordered ? <DecisionList list={block} className={className} /> : <ListView list={block} className={className} />;
    case "quote": return <blockquote className={className}><Inlines text={block.text} /></blockquote>;
    case "rule": return <hr className={className} />;
    case "table": return <div className={`table-wrap ${className}`.trim()}><table>
      <thead><tr>{block.header.map((cell, index) => <th key={index}><Inlines text={cell} /></th>)}</tr></thead>
      <tbody>{block.rows.map((row, rowIndex) => <tr key={rowIndex}>{block.header.map((_, index) => <td key={index}><Inlines text={row[index] ?? ""} /></td>)}</tr>)}</tbody>
    </table></div>;
    case "chart": return <figure className={`story-figure ${className}`.trim()}>{chart?.(block.ref, block.caption)}{block.caption && <figcaption>{block.caption}</figcaption>}</figure>;
  }
}

/** Renders parsed blocks as React elements (never as raw HTML). With `fade`, the last two blocks get the "still being written" look. */
export function MarkdownBlocks({ blocks, chart, fade = false }: { blocks: Block[]; chart?: (ref: string, caption: string) => ReactNode; fade?: boolean }) {
  const out: ReactNode[] = [];
  let group: ReactNode[] | null = null;
  const flush = () => { if (group) { out.push(<section className="story-decisions" key={`decisions-${out.length}`}>{group}</section>); group = null; } };
  blocks.forEach((block, index) => {
    const fromEnd = blocks.length - 1 - index;
    const className = ["story-block", fade && fromEnd === 0 ? "story-fade-1" : "", fade && fromEnd === 1 ? "story-fade-2" : ""].filter(Boolean).join(" ");
    const heading = block.type === "heading" && block.level <= 2;
    if (heading) flush();
    if (block.type === "heading" && block.level === 2 && block.text.trim().replace(/[.:]$/, "") === DECISIONS_HEADING) group = [];
    const node = <BlockView key={index} block={block} className={className} decisions={group !== null} chart={chart} />;
    if (group) group.push(node); else out.push(node);
  });
  flush();
  return <>{out}</>;
}
