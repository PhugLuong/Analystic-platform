import type { ApplyProposalsBody, ChartDataRequest, ChartDataResponse, ManualChartRequest, ModelLayout, Relation, RelationInput, CatalogUploadResult, ChartEditResponse, HealthResponse, AuthMe, KnowledgeItem, NotesBody, RegisterResult, ResetRequestResult, ModelInfo, PageList, PageView, PageViewInput, PreviewResponse, Proposals, MarkdownReportSaveBody, ReportSaveBody, ResultRecord, RulesUploadResult, SchemaResponse, SessionSummary, SqlExplanation, StartersResponse, UserCreateBody, UserRow, UserUpdateBody, WorkspaceSchema, WorkspaceSummary } from "./types";
import type { ChartEncoding } from "../chart/chartTypes";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(detail); }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null): void { onUnauthorized = handler; }
// The login screen handles these two itself, so a 401 there must not read as an expired session.
const AUTH_SELF_HANDLED = new Set(["/api/auth/login", "/api/auth/me", "/api/auth/register", "/api/auth/reset-request"]);

export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(path, init);
  if (response.status === 401 && !AUTH_SELF_HANDLED.has(path.split("?")[0])) onUnauthorized?.();
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: "Không thể kết nối máy chủ" })) as { detail?: string };
    throw new ApiError(response.status, payload.detail ?? "Không thể kết nối máy chủ");
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  me: () => request<AuthMe>("/api/auth/me"),
  login: (username: string, password: string) => request<AuthMe>("/api/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }),
  }),
  register: (username: string, password: string) => request<RegisterResult>("/api/auth/register", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }),
  }),
  resetRequest: (username: string) => request<ResetRequestResult>("/api/auth/reset-request", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username }),
  }),
  logout: () => request<void>("/api/auth/logout", { method: "POST" }),
  users: () => request<UserRow[]>("/api/users"),
  createUser: (body: UserCreateBody) => request<UserRow>("/api/users", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  updateUser: (uid: string, body: UserUpdateBody) => request<UserRow>(`/api/users/${encodeURIComponent(uid)}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  deleteUser: (uid: string) => request<void>(`/api/users/${encodeURIComponent(uid)}`, { method: "DELETE" }),
  health: () => request<HealthResponse>("/api/health"),
  schema: () => request<SchemaResponse>("/api/schema"),
  models: () => request<ModelInfo[]>("/api/models"),
  preview: (name: string) => request<PreviewResponse>(`/api/tables/${encodeURIComponent(name)}/preview?limit=50`),
  workspaces: () => request<WorkspaceSummary[]>("/api/workspaces"),
  workspaceSchema: (wid: string) => request<WorkspaceSchema>(`/api/workspaces/${encodeURIComponent(wid)}/schema`),
  workspacePreview: (wid: string, name: string, query = "limit=50&offset=0") => request<PreviewResponse>(`/api/workspaces/${encodeURIComponent(wid)}/tables/${encodeURIComponent(name)}/preview?${query}`),
  inferWorkspace: (wid: string, modelId?: string) => request<Proposals>(`/api/workspaces/${encodeURIComponent(wid)}/infer`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(modelId ? { model_id: modelId } : {}),
  }),
  proposals: (wid: string) => request<Proposals>(`/api/workspaces/${encodeURIComponent(wid)}/proposals`),
  applyProposals: (wid: string, body: ApplyProposalsBody) => request<WorkspaceSummary>(`/api/workspaces/${encodeURIComponent(wid)}/proposals/apply`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  discardProposals: (wid: string) => request<void>(`/api/workspaces/${encodeURIComponent(wid)}/proposals`, { method: "DELETE" }),
  listSessions: (workspaceId: string) => request<SessionSummary[]>(`/api/sessions?workspace_id=${encodeURIComponent(workspaceId)}`),
  createSession: (workspaceId = "olist") => request<{ session_id: string; workspace_id: string; title: string }>("/api/sessions", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ workspace_id: workspaceId }),
  }),
  renameSession: (sid: string, title: string) => request<SessionSummary>(`/api/sessions/${encodeURIComponent(sid)}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title }),
  }),
  deleteSession: (sid: string) => request<void>(`/api/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" }),
  results: (sid: string) => request<ResultRecord[]>(`/api/sessions/${encodeURIComponent(sid)}/results`),
  result: (sid: string, rid: string) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}`),
  saveReport: (sid: string, rid: string, body: ReportSaveBody) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/report`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  saveMarkdownReport: (sid: string, rid: string, body: MarkdownReportSaveBody) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/report`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  saveEncoding: (sid: string, rid: string, encoding: ChartEncoding) => request<{ id: string; encoding: ChartEncoding }>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/encoding`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ encoding }),
  }),
  editChart: (sid: string, rid: string, instruction: string, encoding: ChartEncoding, modelId?: string) => request<ChartEditResponse>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/chart-edit`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ instruction, encoding, ...(modelId ? { model_id: modelId } : {}) }),
  }),
  explainSql: (sid: string, rid: string, modelId?: string) => request<{ id: string; explanation: SqlExplanation; cached: boolean }>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/explain`, {
    method: "POST", ...(modelId ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model_id: modelId }) } : {}),
  }),
  starters: (wid: string, modelId?: string) => request<StartersResponse>(`/api/workspaces/${encodeURIComponent(wid)}/starters${modelId ? `?model_id=${encodeURIComponent(modelId)}` : ""}`),
  saveNotes: (wid: string, body: NotesBody) => request<unknown>(`/api/workspaces/${encodeURIComponent(wid)}/notes`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  uploadCatalog: (wid: string, file: File) => { const form = new FormData(); form.append("file", file); return request<CatalogUploadResult>(`/api/workspaces/${encodeURIComponent(wid)}/catalog`, { method: "POST", body: form }); },
  uploadRules: (wid: string, file: File) => { const form = new FormData(); form.append("file", file); return request<RulesUploadResult>(`/api/workspaces/${encodeURIComponent(wid)}/rules`, { method: "POST", body: form }); },
  knowledgeItem: (id: string) => request<KnowledgeItem>(`/api/knowledge/${id.split("/").map(encodeURIComponent).join("/")}`),
  searchKnowledge: (query: string) => request<KnowledgeItem[]>(query.trim() ? `/api/knowledge/search?q=${encodeURIComponent(query.trim())}&k=20` : "/api/knowledge?tier=domain"),
  relations: (wid: string) => request<{ relations: Relation[] }>(`/api/workspaces/${encodeURIComponent(wid)}/relations`),
  detectRelations: (wid: string) => request<{ proposals: Relation[] }>(`/api/workspaces/${encodeURIComponent(wid)}/relations/detect`, { method: "POST" }),
  saveRelations: (wid: string, relations: RelationInput[]) => request<{ relations: Relation[] }>(`/api/workspaces/${encodeURIComponent(wid)}/relations`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ relations }),
  }),
  modelLayout: (wid: string) => request<ModelLayout>(`/api/workspaces/${encodeURIComponent(wid)}/model-layout`),
  saveModelLayout: (wid: string, body: ModelLayout) => request<ModelLayout>(`/api/workspaces/${encodeURIComponent(wid)}/model-layout`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  chartData: (wid: string, body: ChartDataRequest) => request<ChartDataResponse>(`/api/workspaces/${encodeURIComponent(wid)}/chart-data`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  manualChart: (sid: string, body: ManualChartRequest) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/manual-chart`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  page: (wid: string) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/page`),
  savePage: (wid: string, body: PageViewInput) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/page`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  pages: (wid: string) => request<PageList>(`/api/workspaces/${encodeURIComponent(wid)}/pages`),
  createPage: (wid: string, title?: string) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/pages`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(title ? { title } : {}),
  }),
  pageById: (wid: string, pid: string) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/pages/${encodeURIComponent(pid)}`),
  savePageById: (wid: string, pid: string, body: PageViewInput) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/pages/${encodeURIComponent(pid)}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  patchPage: (wid: string, pid: string, body: { title?: string; position?: number }) => request<PageList>(`/api/workspaces/${encodeURIComponent(wid)}/pages/${encodeURIComponent(pid)}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  duplicatePage: (wid: string, pid: string) => request<PageView>(`/api/workspaces/${encodeURIComponent(wid)}/pages/${encodeURIComponent(pid)}/duplicate`, { method: "POST" }),
  deletePage: (wid: string, pid: string) => request<PageList>(`/api/workspaces/${encodeURIComponent(wid)}/pages/${encodeURIComponent(pid)}`, { method: "DELETE" }),
};
