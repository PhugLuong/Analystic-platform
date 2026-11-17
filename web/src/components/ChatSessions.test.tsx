import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { SessionSummary } from "../api/types";
import { ChatSessions } from "./ChatSessions";

const sessions: SessionSummary[] = [
  { id: "s1", workspace_id: "ws", title: "Phiên trước", created_at: "2026-11-10T01:00:00Z", updated_at: "2026-11-10T02:00:00Z", result_count: 1 },
  { id: "s2", workspace_id: "ws", title: "Phiên hiện tại", created_at: "2026-11-11T01:00:00Z", updated_at: "2026-11-11T02:00:00Z", result_count: 2 },
  { id: "s0", workspace_id: "ws", title: "Phiên cũ nhất", created_at: "2026-11-09T01:00:00Z", updated_at: "2026-11-09T02:00:00Z", result_count: 0 },
];

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (/^\/api\/sessions\/[^/]+$/.test(url) && method === "PATCH") return json({ ...sessions[1], id: url.split("/").pop(), title: JSON.parse(String(init?.body)).title });
    if (/^\/api\/sessions\/[^/]+$/.test(url) && method === "DELETE") return new Response(null, { status: 204 });
    if (url === "/api/sessions" && method === "POST") return json({ session_id: "s3", workspace_id: "ws", title: "Phiên mới" });
    throw new Error(`Unexpected ${method} ${url}`);
  });
}

const openHistory = () => fireEvent.click(screen.getByRole("button", { name: "Lịch sử chat" }));
const openRowMenu = (title: string) => fireEvent.click(screen.getByRole("button", { name: `Tùy chọn: ${title}` }));
const rowTitles = () => screen.getAllByRole("listitem").map((row) => row.querySelector("strong")?.textContent);

beforeEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, "", "#/w/ws/s/s2"); });

it("shows the current session name and creates a new chat on the same screen", async () => {
  const fetchMock = mockApi();
  render(<ChatSessions wid="ws" sid="s2" screen="page" sessions={sessions} />);

  expect(screen.getByText("Phiên hiện tại")).toBeInTheDocument();
  expect(screen.getByText("Phiên hiện tại").closest(".chat-sessions-bar")).toHaveClass("header-band");
  fireEvent.click(screen.getByRole("button", { name: "Đoạn chat mới" }));
  await waitFor(() => expect(window.location.hash).toBe("#/w/ws/s/s3/page"));
  expect(fetchMock).toHaveBeenCalledWith("/api/sessions", expect.objectContaining({ method: "POST" }));
});

it("lists sessions newest first and switches on click keeping the screen", () => {
  render(<ChatSessions wid="ws" sid="s2" screen="page" sessions={sessions} />);

  openHistory();
  expect(rowTitles()).toEqual(["Phiên hiện tại", "Phiên trước", "Phiên cũ nhất"]);
  fireEvent.click(screen.getByRole("button", { name: /^Phiên trước/ }));
  expect(window.location.hash).toBe("#/w/ws/s/s1/page");
  expect(screen.queryByRole("region", { name: "Lịch sử chat" })).not.toBeInTheDocument();
});

it("closes the history on Escape and on outside click", () => {
  render(<div><ChatSessions wid="ws" sid="s2" sessions={sessions} /><p>ngoài</p></div>);

  openHistory();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("region", { name: "Lịch sử chat" })).not.toBeInTheDocument();
  openHistory();
  fireEvent.mouseDown(screen.getByText("ngoài"));
  expect(screen.queryByRole("region", { name: "Lịch sử chat" })).not.toBeInTheDocument();
});

it("shows a search box only above eight sessions", () => {
  const many = Array.from({ length: 9 }, (_, index) => ({ ...sessions[0], id: `m${index}`, title: `Chat ${index}` }));
  const { unmount } = render(<ChatSessions wid="ws" sid="s2" sessions={sessions} />);
  openHistory();
  expect(screen.queryByRole("searchbox", { name: "Tìm đoạn chat" })).not.toBeInTheDocument();
  unmount();

  render(<ChatSessions wid="ws" sid="m0" sessions={many} />);
  openHistory();
  fireEvent.change(screen.getByRole("searchbox", { name: "Tìm đoạn chat" }), { target: { value: "chat 4" } });
  expect(rowTitles()).toEqual(["Chat 4"]);
});

it("renames through the three-dot menu: Enter saves, Esc and empty do not", async () => {
  const fetchMock = mockApi();
  render(<ChatSessions wid="ws" sid="s2" sessions={sessions} />);
  openHistory();

  openRowMenu("Phiên trước");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
  fireEvent.change(screen.getByLabelText("Tên đoạn chat"), { target: { value: "Bỏ qua" } });
  fireEvent.keyDown(screen.getByLabelText("Tên đoạn chat"), { key: "Escape" });
  expect(fetchMock).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("Tên đoạn chat")).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Lịch sử chat" })).toBeInTheDocument();

  openRowMenu("Phiên trước");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
  fireEvent.change(screen.getByLabelText("Tên đoạn chat"), { target: { value: "   " } });
  fireEvent.keyDown(screen.getByLabelText("Tên đoạn chat"), { key: "Enter" });
  expect(fetchMock).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("Tên đoạn chat"), { target: { value: "Tên mới" } });
  fireEvent.keyDown(screen.getByLabelText("Tên đoạn chat"), { key: "Enter" });
  await screen.findByText("Tên mới");
  expect(fetchMock).toHaveBeenCalledWith("/api/sessions/s1", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ title: "Tên mới" }) }));
});

it("deletes the open session and moves to the newest remaining one", async () => {
  mockApi();
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<ChatSessions wid="ws" sid="s2" sessions={sessions} />);
  openHistory();

  openRowMenu("Phiên hiện tại");
  fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
  expect(confirm).toHaveBeenCalledWith("Xóa đoạn chat “Phiên hiện tại”?");
  await waitFor(() => expect(window.location.hash).toBe("#/w/ws/s/s1"));
});

it("creates a new session when the last one is deleted", async () => {
  mockApi();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<ChatSessions wid="ws" sid="s2" sessions={[sessions[1]]} />);
  openHistory();

  openRowMenu("Phiên hiện tại");
  fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
  await waitFor(() => expect(window.location.hash).toBe("#/w/ws/s/s3"));
});

it("deleting another session keeps the hash and drops the row", async () => {
  const fetchMock = mockApi();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  window.history.replaceState(null, "", "#/w/ws/s/s1");
  render(<ChatSessions wid="ws" sid="s1" sessions={sessions} />);
  openHistory();

  openRowMenu("Phiên cũ nhất");
  fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
  await waitFor(() => expect(screen.queryByText("Phiên cũ nhất")).not.toBeInTheDocument());
  expect(fetchMock).toHaveBeenCalledWith("/api/sessions/s0", expect.objectContaining({ method: "DELETE" }));
  expect(window.location.hash).toBe("#/w/ws/s/s1");
});

it("shows a small error inside the panel when the API fails", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ detail: "x" }, 500));
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<ChatSessions wid="ws" sid="s2" sessions={sessions} />);
  openHistory();

  openRowMenu("Phiên trước");
  fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Không xóa được đoạn chat.");
  expect(screen.getByText("Phiên trước")).toBeInTheDocument();
});
