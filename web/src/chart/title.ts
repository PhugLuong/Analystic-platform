import type { Column } from "../api/types";

const QUESTION_TAIL = /\s*(?:là bao nhiêu|như thế nào|thế nào|ra sao)$/i;
const TRAILING_MARK = /[\s?？]+$/;

/** T67: a chart title from a question: no closing "?" and no asking tail ("là bao nhiêu", "như thế nào"...). */
export function chartTitle(question: string): string {
  const original = question.trim();
  const title = original.replace(TRAILING_MARK, "").replace(QUESTION_TAIL, "").replace(TRAILING_MARK, "").trim();
  return title || original;
}

/** T67: the shown name of a column: its Vietnamese label (else the column name), plus " (unit)" for a money column. */
export function columnTitle(column: Column | undefined, name: string): string {
  const label = column?.label_vi || column?.name || name;
  return column?.unit ? `${label} (${column.unit})` : label;
}
