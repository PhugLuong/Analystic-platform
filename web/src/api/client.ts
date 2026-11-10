import type { HealthResponse, ModelInfo, PreviewResponse, ResultRecord, SchemaResponse } from "./types";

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
  createSession: () => request<{ session_id: string }>("/api/sessions", { method: "POST" }),
  results: (sid: string) => request<ResultRecord[]>(`/api/sessions/${encodeURIComponent(sid)}/results`),
  result: (sid: string, rid: string) => request<ResultRecord>(`/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}`),
};
