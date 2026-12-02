import type { ChartEncoding } from "../chart/chartTypes";

export type ChartSpec = ChartEncoding & { reason?: string };

export type ColumnKind = "num" | "str" | "time" | "bool";

export interface Column {
  name: string;
  duckdb_type: string;
  kind: ColumnKind;
  computed?: boolean;
  label_vi?: string;
  unit?: string;
  description_vi?: string;
  source?: KnowledgeSource;
  general_vi?: string;
}

export type KnowledgeSource = "workspace" | "ai" | "general" | "none";

export interface TableSchema {
  name: string;
  row_count: number;
  description_vi: string;
  source?: KnowledgeSource;
  primary_key: string[];
  columns: Column[];
}

export interface SchemaResponse {
  dataset: string;
  conventions_vi: string[];
  tables: TableSchema[];
  foreign_keys: Array<Record<string, string>>;
}

export type Cardinality = "one_to_one" | "many_to_one" | "one_to_many" | "many_to_many";
export type RelationOrigin = "auto" | "user";

/** Input shape of `PUT /relations`; composite keys carry `columns`/`ref_columns` and must be sent back unchanged. */
export interface RelationInput {
  table: string;
  column: string;
  ref_table: string;
  ref_column: string;
  origin: RelationOrigin;
  columns?: string[];
  ref_columns?: string[];
}
export interface Relation extends RelationInput { cardinality: Cardinality }
export interface ModelPosition { x: number; y: number }
export interface ModelLayout { positions: Record<string, ModelPosition> }

export interface EditedNotes { tables: string[]; columns: string[] }

export interface WorkspaceSchema extends SchemaResponse {
  workspace_id: string;
  display_name?: string;
  readonly: boolean;
  edited: EditedNotes;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  display_name?: string;
  origin: "sample" | "upload";
  readonly: boolean;
  table_count: number;
  row_count: number;
  created_at: string | null;
  has_conventions: boolean;
}

export interface WorkspaceIdentity { id: string; name: string; origin: "sample" | "upload" }

export interface SessionSummary {
  id: string;
  workspace_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  result_count: number;
}

export interface ModelInfo {
  id: string;
  label: string;
  available: boolean;
  default: boolean;
  hosting?: "cloud" | "self_hosted";
}

export interface Attempt {
  sql: string;
  stage: "initial" | "repair";
  error: string | null;
  safety_rejected: boolean;
  shape_rejected?: boolean;
}

export type ResultStatus = "ok" | "empty" | "error" | "blocked" | "out_of_scope" | "clarify";

export type ReportSource = "llm" | "facts" | "user";
export interface ReportSection {
  heading: string; text: string; source: ReportSource; question: string; session_id: string; result_id: string;
}
export interface LegacyReport {
  format?: undefined;
  title: string; context: string; summary: string[]; summary_source: ReportSource;
  sections: ReportSection[]; checks: string[]; recommendations: string[]; limitations: string[];
  source: "llm" | "facts"; edited: boolean; checked?: { llm: number; facts: number; dropped: number };
}
export interface ReportChartRef { ref: string; session_id: string; result_id: string; question: string }
export interface MarkdownReport {
  format: "markdown"; title: string; markdown: string; charts: ReportChartRef[];
  checked: { kept: number; replaced: number; dropped: number; decisions: number };
  source: ReportSource; edited: boolean; page?: { title: string; subtitle: string } | null;
}
/** A report is the older section-based record or the Markdown one (T60b); only the latter carries `format`. */
export type Report = LegacyReport | MarkdownReport;
export const isMarkdownReport = (report: Report | null | undefined): report is MarkdownReport => report?.format === "markdown";
/** Number of chart sections of either kind of report. */
export const reportSectionCount = (report: Report): number => isMarkdownReport(report) ? report.charts.length : report.sections.length;
export interface ReportStep { question: string; status: ResultStatus; result_id: string }
export interface ReportSaveBody {
  title: string; context: string; summary: string[];
  sections: Array<Pick<ReportSection, "heading" | "text" | "session_id" | "result_id">>;
  checks: string[]; recommendations: string[]; limitations: string[];
}
export interface MarkdownReportSaveBody { title: string; markdown: string }
export interface ReportRequestBody {
  cards: Array<{ session_id: string; result_id: string }>;
  extra: number;
  focus: string;
  /** What the open Overview page says: read for wording only (T60b). */
  page?: { title: string; subtitle: string; notes: string[] };
}

export type QuestionType = "describe" | "analyze" | "report" | "out_of_scope" | "clarify";

/** Body of POST /api/sessions/{sid}/ask; `no_clarify` marks a pick among clarifying choices (T18c). */
export interface AskRequest { question: string; model_id?: string; parent_id?: string; no_clarify?: boolean }

/** Ask a question; `noClarify` is set when the question is one of the choices offered by a clarifying answer. */
export type AskFn = (question: string, parentId?: string, noClarify?: boolean) => void;

export interface ColumnProfile {
  name: string; duckdb_type: string; kind: string; meaning: string;
  meaning_source: "workspace" | "general" | "none"; is_key: boolean; null_count: number; null_pct: number;
  distinct_count: number; min: string | null; max: string | null; mean: number | null;
  outlier_count: number | null; outlier_bounds: number[] | null; outliers_below: number; outliers_above: number;
  top_values: string[];
}

export interface TableProfile {
  name: string; description: string; row_count: number; primary_key: string[];
  duplicate_rows: number; duplicate_keys: number; columns: ColumnProfile[];
}

export interface DataDocument {
  summary: string[]; tables: TableProfile[]; relations: string[]; issues: string[]; conventions: string[];
}

export interface AnalysisPlan {
  question_type?: QuestionType;
  suggestions?: string[];
  in_scope: boolean;
  scope_reason: string;
  intent: string;
  answer_shape: "single_value" | "list" | "ranking" | "trend" | "comparison" | "other";
  tables: string[];
}

export interface SqlExplanation {
  summary: string;
  steps: string[];
}

export interface ChartEditResponse {
  id: string;
  encoding: ChartEncoding;
  explanation: string;
}

export interface StartersResponse {
  questions: string[];
  cached: boolean;
}

export interface ResultRecord {
  question_type?: QuestionType;
  document?: DataDocument | null;
  id: string;
  parent_id: string | null;
  question: string;
  model_id: string;
  created_at: string;
  status: ResultStatus;
  tables_used: string[];
  knowledge_used?: string[];
  knowledge_refs?: KnowledgeRef[];
  knowledge_top_refs?: KnowledgeRef[];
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
  chart_spec?: ChartSpec | null;
  encoding?: ChartEncoding | null;
  insight?: string;
  insight_parts?: InsightParts | null;
  insight_dropped?: number;
  insight_source?: "llm" | "llm_retry" | "llm_list" | "facts" | "";
  next_questions?: string[];
  facts?: string[];
  explanation?: SqlExplanation;
  report?: Report | null;
  report_steps?: ReportStep[];
  origin?: "report" | "manual";
  sampled?: boolean;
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

export interface InsightParts { ket_luan: string; phat_hien: string[]; luu_y: string; gia_thuyet: string }
export type SSEEventName = "schema" | "knowledge" | "plan" | "document" | "sql" | "repair" | "result" | "stats" | "insight" | "report_plan" | "report_step" | "report_writing" | "report_delta" | "report_reset" | "report" | "error" | "answer" | "end" | (string & {});
export interface SSEMessage<T = Record<string, unknown>> { event: SSEEventName; data: T }

export interface Proposals {
  created_at: string;
  model_id: string;
  tables: Array<{ table: string; description_vi: string }>;
  columns: Array<{ table: string; column: string; description_vi: string; concept: string }>;
  conventions: Array<{ text: string; reason: string }>;
}

export interface ApplyProposalsBody { tables: string[]; columns: string[]; conventions: number[] }

export type PageKind = "kpi" | "chart" | "table" | "note";
export interface CardLayout { x: number; y: number; w: number; h: number }
export interface PageCardInput {
  id: string;
  kind: PageKind;
  width: 2 | 3 | 6;
  session_id?: string;
  result_id?: string;
  encoding?: ChartEncoding;
  text?: string;
  layout?: CardLayout | null;
  hidden?: boolean;
}
export interface PageCard extends PageCardInput { missing: boolean; result: ResultRecord | null }
export interface PageView { id: string; title: string; subtitle: string; items: PageCard[]; updated_at: string | null }
/** One row of GET /api/workspaces/{wid}/pages (T60d): `cards` counts the non-note cards. */
export interface PageSummary { id: string; title: string; position: number; cards: number; updated_at: string | null }
export interface PageList { pages: PageSummary[] }
export interface PageViewInput { title: string; subtitle: string; items: PageCardInput[] }

export interface KnowledgeRef { id: string; title: string }
export interface KnowledgeReference { title: string; url: string; accessed?: string }
export interface KnowledgeItem { id: string; title: string; body: string; tags: string[]; pack: string; references?: KnowledgeReference[] }
export interface CatalogUploadResult { applied_tables: number; applied_columns: number; skipped: Array<{ row: number; reason: string }> }
export interface RulesUploadResult { added: number; total: number }
export interface NotesBody { tables?: Record<string, { description_vi?: string; columns?: Record<string, string> }>; conventions_vi?: string[] }

export type UserRole = "admin" | "user";
export interface AuthMe { username: string | null; role: UserRole; auth: boolean }
export type UserStatus = "pending" | "active";
export interface UserRow { id: string; username: string; role: UserRole; created_at: string; status: UserStatus; reset_requested_at: string | null }
export interface UserCreateBody { username: string; password: string; role: UserRole }
export interface UserUpdateBody { role?: UserRole; password?: string; status?: "active" }
export interface RegisterResult { username: string; status: UserStatus }
export interface ResetRequestResult { message: string }

export type TimeUnit = "none" | "day" | "month" | "quarter" | "year";
export interface ChartDataField { table?: string; name: string; aggregate: "none" | "sum" | "mean" | "count" | "min" | "max"; time_unit?: TimeUnit }
export interface ChartDataRequest { table?: string; fields: ChartDataField[] }
/** T51a: a field as the backend resolved it, in the order of the returned columns. */
export interface ChartDataOutputField { table: string; name: string; aggregate: ChartDataField["aggregate"]; time_unit: TimeUnit; alias: string }
export interface ChartDataResponse {
  columns: Column[];
  rows: unknown[][];
  sql: string;
  sampled: boolean;
  truncated: boolean;
  row_count: number;
  fields: ChartDataOutputField[];
  /** True when a one-to-many join may multiply the figures. */
  fanout: boolean;
}
export interface ManualChartRequest extends ChartDataRequest { title: string; encoding: ChartEncoding }
