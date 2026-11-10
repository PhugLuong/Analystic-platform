import type { HealthResponse, ModelInfo, PreviewResponse, ResultRecord, SchemaResponse, WorkspaceSchema, WorkspaceSummary } from "./types";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(detail); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: "Không thể kết nối máy chủ" })) as { detail?: string };
    throw new ApiError(response.status, payload.detail ?? "Không thể kết nối máy chủ");
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/api/health"),
  schema: () => request<SchemaResponse>("/api/schema"),
  models: () => request<ModelInfo[]>("/api/models"),
  preview: (name: string) => request<PreviewResponse>(`/api/tables/${encodeURIComponent(name)}/preview?limit=50`),
  workspaces: () => request<WorkspaceSummary[]>("/api/workspaces"),
  workspaceSchema: (wid: string) => request<WorkspaceSchema>(`/api/workspaces/${encodeURIComponent(wid)}/schema`),
  workspacePreview: (wid: string, name: string, query = "limit=50&offset=0") => request<PreviewResponse>(`/api/workspaces/${encodeURIComponent(wid)}/tables/${encodeURIComponent(name)}/preview?${query}`),
  createSession: (workspaceId = "olist") => request<{ session_id: string; workspace_id: string }>("/api/sessions", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ workspace_id: workspaceId }),
  }),
  results: (sid: string) => request<ResultRecord[]>(`/api/sessions/${encodeURIComponent(sid)}/results`),
  result: (sid: string, rid: string) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}`),
};
