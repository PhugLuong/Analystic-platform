export type ColumnKind = "num" | "str" | "time" | "bool";

export interface Column {
  name: string;
  duckdb_type: string;
  kind: ColumnKind;
  computed?: boolean;
  description_vi?: string;
}

export interface TableSchema {
  name: string;
  row_count: number;
  description_vi: string;
  primary_key: string[];
  columns: Column[];
}

export interface SchemaResponse {
  dataset: string;
  conventions_vi: string[];
  tables: TableSchema[];
  foreign_keys: Array<Record<string, string>>;
}

export interface ModelInfo {
  id: string;
  label: string;
  available: boolean;
  default: boolean;
}

export interface Attempt {
  sql: string;
  stage: "initial" | "repair";
  error: string | null;
  safety_rejected: boolean;
  shape_rejected?: boolean;
}

export type ResultStatus = "ok" | "empty" | "error" | "blocked" | "out_of_scope";

export interface AnalysisPlan {
  in_scope: boolean;
  scope_reason: string;
  intent: string;
  answer_shape: "single_value" | "list" | "ranking" | "trend" | "comparison" | "other";
  tables: string[];
}

export interface ResultRecord {
  id: string;
  question: string;
  model_id: string;
  created_at: string;
  status: ResultStatus;
  tables_used: string[];
  columns: Column[];
  rows?: unknown[][];
  row_count: number;
  truncated: boolean;
  ordered: boolean;
  sql: string | null;
  attempts: Attempt[];
  error: string | null;
  plan: AnalysisPlan | null;
  warnings: string[];
  timings_ms: Record<string, number>;
  usage: Record<string, number>;
}

export interface PreviewResponse {
  name: string;
  row_count: number;
  columns: Column[];
  rows: unknown[][];
}

export interface HealthResponse {
  status: string;
  dataset: string;
  tables: number;
  fake_llm: boolean;
}

export type SSEEventName = "schema" | "plan" | "sql" | "repair" | "result" | "error" | "answer" | "end" | (string & {});
export interface SSEMessage<T = Record<string, unknown>> { event: SSEEventName; data: T }
