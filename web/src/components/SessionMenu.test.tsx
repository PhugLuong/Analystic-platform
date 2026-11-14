import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { SessionSummary } from "../api/types";
import { SessionMenu } from "./SessionMenu";

const sessions: SessionSummary[] = [
  { id: "s2", workspace_id: "ws", title: "Phiên hiện tại", created_at: "2026-11-11T01:00:00Z", updated_at: "2026-11-11T02:00:00Z", result_count: 2 },
  { id: "s1", workspace_id: "ws", title: "Phiên trước", created_at: "2026-11-10T01:00:00Z", updated_at: "2026-11-10T02:00:00Z", result_count: 1 },
];

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, "", "#/w/ws/s/s2"); });

it("creates, renames and deletes the open session", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url === "/api/sessions/s2" && init?.method === "PATCH") return json({ ...sessions[0], title: "Tên mới" });
    if (url === "/api/sessions/s2" && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (url === "/api/sessions" && init?.method === "POST") return json({ session_id: "s3", workspace_id: "ws", title: "Phiên mới" });
    throw new Error(`Unexpected ${url}`);
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<SessionMenu wid="ws" sid="s2" sessions={sessions} />);

  fireEvent.click(screen.getByRole("button", { name: /Phiên hiện tại/ }));
  fireEvent.click(screen.getByRole("button", { name: "Đổi tên" }));
  fireEvent.change(screen.getByLabelText("Tên phiên"), { target: { value: "Tên mới" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu tên phiên" }));
  await screen.findByRole("button", { name: /Tên mới/ });
  expect(fetchMock).toHaveBeenCalledWith("/api/sessions/s2", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ title: "Tên mới" }) }));

  fireEvent.click(screen.getByRole("button", { name: /Tên mới/ }));
  fireEvent.click(screen.getByRole("button", { name: "Phiên mới" }));
  await waitFor(() => expect(window.location.hash).toBe("#/w/ws/s/s3"));

  window.history.replaceState(null, "", "#/w/ws/s/s2");
  fireEvent.click(screen.getByRole("button", { name: /Tên mới/ }));
  fireEvent.click(screen.getByRole("button", { name: "Xóa phiên" }));
  await waitFor(() => expect(window.location.hash).toBe("#/w/ws/s/s1"));
});

it("preserves the page screen when selecting another session", () => {
  render(<SessionMenu wid="ws" sid="s2" screen="page" sessions={sessions} />);

  fireEvent.click(screen.getByRole("button", { name: /Phiên hiện tại/ }));
  fireEvent.click(screen.getByRole("button", { name: /Phiên trước/ }));

  expect(window.location.hash).toBe("#/w/ws/s/s1/page");
});

it("shows no visible 'Phiên' label in the top bar but keeps an accessible name on the trigger", () => {
  render(<SessionMenu wid="ws" sid="s2" sessions={sessions} />);

  expect(screen.queryByText("Phiên")).not.toBeInTheDocument();
  const trigger = screen.getByRole("button", { name: /^Phiên:/ });
  expect(trigger).toHaveAttribute("aria-label", "Phiên: Phiên hiện tại");
  expect(trigger).toHaveTextContent("Phiên hiện tại");
  expect(document.querySelector(".section-label")).not.toBeInTheDocument();
});
