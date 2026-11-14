import type { SSEEventName, SSEMessage } from "./types";
import { ApiError, apiFetch } from "./client";

export type SSEHandler = (message: SSEMessage) => void;

function parseBlock(block: string): SSEMessage | null {
  let event = "";
  const data: string[] = [];
  for (const line of block.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) event = line.slice(6).trim();
    if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!event) return null;
  return { event: event as SSEEventName, data: JSON.parse(data.join("\n") || "{}") as Record<string, unknown> };
}

export async function readSSE(response: Response, onMessage: SSEHandler, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) return;
  if (!response.body) throw new Error("Máy chủ không trả về luồng dữ liệu");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let ended = false;
  try {
    while (true) {
      if (signal?.aborted) { await reader.cancel(); return; }
      const chunk = await reader.read();
      buffer += decoder.decode(chunk.value, { stream: !chunk.done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const message = parseBlock(block);
        if (!message) continue;
        onMessage(message);
        if (message.event === "end") ended = true;
      }
      if (chunk.done) break;
    }
  } catch (error) {
    if (signal?.aborted || (error instanceof DOMException && error.name === "AbortError")) return;
    throw error;
  } finally {
    reader.releaseLock();
  }
  if (!ended && !signal?.aborted) throw new Error("Luồng dữ liệu kết thúc đột ngột trước sự kiện end");
}

export async function postSSE(
  url: string,
  body: unknown,
  onMessage: SSEHandler,
  signal?: AbortSignal,
): Promise<void> {
  const response = await apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: "Không thể kết nối máy chủ" })) as { detail?: string };
    throw new ApiError(response.status, payload.detail ?? "Không thể kết nối máy chủ");
  }
  await readSSE(response, onMessage, signal);
}
