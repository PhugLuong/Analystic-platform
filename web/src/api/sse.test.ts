import { describe, expect, it, vi } from "vitest";

import { readSSE } from "./sse";

function responseFrom(chunks: Uint8Array[]): Response {
  return new Response(new ReadableStream({ start(controller) { chunks.forEach((chunk) => controller.enqueue(chunk)); controller.close(); } }));
}

describe("readSSE", () => {
  const streamText = 'event: repair\ndata: {"message":"lỗi hệ thống"}\n\nevent: end\ndata: {}\n\n';
  const encoded = new TextEncoder().encode(streamText);
  const multiByteCharacter = new TextEncoder().encode("ỗ");
  const multiByteStart = encoded.findIndex((_, index) => multiByteCharacter.every((byte, offset) => encoded[index + offset] === byte));

  it.each([1, 9, multiByteStart + 1])("keeps a block split at byte %i, including inside UTF-8", async (cut) => {
    const bytes = new TextEncoder().encode(streamText);
    const seen: string[] = [];
    await readSSE(responseFrom([bytes.slice(0, cut), bytes.slice(cut)]), (message) => seen.push(String(message.data.message ?? message.event)));
    expect(seen).toEqual(["lỗi hệ thống", "end"]);
  });

  it("handles many blocks, CRLF, comments and joins data lines", async () => {
    const text = ': keepalive\r\nevent: schema\r\ndata: {"tables":\r\ndata: ["orders"]}\r\n\r\nevent: end\r\ndata: {}\r\n\r\n';
    const seen = vi.fn();
    await readSSE(responseFrom([new TextEncoder().encode(text)]), seen);
    expect(seen).toHaveBeenNthCalledWith(1, { event: "schema", data: { tables: ["orders"] } });
    expect(seen).toHaveBeenCalledTimes(2);
  });

  it("rejects a stream that closes without end", async () => {
    const response = responseFrom([new TextEncoder().encode("event: schema\ndata: {}\n\n")]);
    await expect(readSSE(response, () => undefined)).rejects.toThrow("kết thúc đột ngột");
  });

  it("does not report abort as an error", async () => {
    const controller = new AbortController();
    controller.abort();
    await expect(readSSE(responseFrom([]), () => undefined, controller.signal)).resolves.toBeUndefined();
  });
});
