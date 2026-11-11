import { useCallback, useEffect, useRef, useState } from "react";
import { workspaceIdentity } from "./api/identity";
import { Loader2 } from "lucide-react";

import { ApiError, api } from "./api/client";
import type { ModelInfo, WorkspaceSchema } from "./api/types";
import { postSSE } from "./api/sse";
import { Assistant } from "./components/Assistant";
import { DataFlow } from "./components/DataFlow";
import { DataLoader } from "./components/DataLoader";
import { MainPanel } from "./components/MainPanel";
import { TopBar } from "./components/TopBar";
import { WorkspaceList } from "./components/WorkspaceList";
import { parseRoute, type Route } from "./routing";
import { useAppDispatch, useAppSelector } from "./store";
import { bootstrapped, eventReceived, modelSelected, previewLoaded, questionFailed, questionStarted, questionStopped, resultLoaded, sessionLoaded, workspaceChanged } from "./store/appSlice";

function storageGet(storage: Storage, key: string): string { try { return storage.getItem(key) ?? ""; } catch { return ""; } }
function storageSet(storage: Storage, key: string, value: string): void { try { storage.setItem(key, value); } catch { /* private mode */ } }

export function App() {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash)); const [flash, setFlash] = useState("");
  useEffect(() => {
    if (!window.location.hash) window.location.hash = "#/";
    const change = () => setRoute(parseRoute(window.location.hash)); window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const missingWorkspace = () => { setFlash("Không tìm thấy workspace"); window.location.hash = "#/"; };
  const content = route.kind === "list" ? <WorkspaceList /> : route.kind === "new" ? <NewWorkspace />
    : route.kind === "add" ? <AddRoute wid={route.wid} onMissing={missingWorkspace} />
      : <WorkspaceRoute key={`${route.wid}:${route.kind === "session" ? route.sid : ""}`} wid={route.wid} sid={route.kind === "session" ? route.sid : undefined} onMissing={missingWorkspace}
        onSessionMissing={() => { setFlash("Phiên không còn tồn tại"); window.location.hash = `#/w/${encodeURIComponent(route.wid)}`; }} />;
  return <>{flash && <div className="notice error route-flash">{flash}</div>}{content}</>;
}

function NewWorkspace() {
  const [models, setModels] = useState<ModelInfo[]>([]);
  useEffect(() => { void api.models().then(setModels).catch(() => setModels([])); }, []);
  const saved = storageGet(localStorage, "viqa.model");
  const selectedModel = (models.find((model) => model.id === saved && model.available) ?? models.find((model) => model.default && model.available) ?? models.find((model) => model.available))?.id ?? "";
  return <DataLoader models={models} selectedModel={selectedModel} />;
}

function AddRoute({ wid, onMissing }: { wid: string; onMissing: () => void }) {
  const [ready, setReady] = useState(false);
  useEffect(() => { void api.workspaceSchema(wid).then((schema) => { if (schema.readonly) window.location.hash = `#/w/${encodeURIComponent(wid)}`; else setReady(true); }).catch(onMissing); }, [onMissing, wid]);
  return ready ? <DataLoader wid={wid} /> : <p className="loading-page"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải…</p>;
}

function WorkspaceRoute({ wid, sid, onMissing, onSessionMissing }: { wid: string; sid?: string; onMissing: () => void; onSessionMissing: () => void }) {
  const dispatch = useAppDispatch(); const app = useAppSelector((state) => state.app);
  const [workspaceSchema, setWorkspaceSchema] = useState<WorkspaceSchema | null>(null); const [ready, setReady] = useState(false);
  const controller = useRef<AbortController | null>(null); const lastQuestion = useRef("");
  const loadPreview = useCallback(async (name: string) => { try { dispatch(previewLoaded(await api.workspacePreview(wid, name))); } catch { /* table remains selectable */ } }, [dispatch, wid]);
  const loadResult = useCallback(async (id: string) => { if (!app.session.sid || app.session.records[id]?.rows) return; try { dispatch(resultLoaded(await api.result(app.session.sid, id))); } catch { /* summary remains visible */ } }, [app.session.records, app.session.sid, dispatch]);
  const reloadSchema = useCallback(async () => { const value = await api.workspaceSchema(wid); setWorkspaceSchema(value); dispatch(bootstrapped({ health: app.health ?? { status: "ok", dataset: value.dataset, tables: value.tables.length, fake_llm: false }, schema: value, models: app.models })); }, [app.health, app.models, dispatch, wid]);
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [health, schema, models] = await Promise.all([api.health(), api.workspaceSchema(wid), api.models()]);
        if (!active) return;
        const identity = workspaceIdentity(wid, schema);
        dispatch(workspaceChanged(identity)); setWorkspaceSchema(schema); dispatch(bootstrapped({ health, schema, models }));
        const savedModel = storageGet(localStorage, "viqa.model"); if (models.some((model) => model.id === savedModel && model.available)) dispatch(modelSelected(savedModel));
        const sessions = await api.listSessions(wid);
        if (!sid) {
          const target = sessions[0]?.id ?? (await api.createSession(wid)).session_id;
          window.location.hash = `#/w/${encodeURIComponent(wid)}/s/${encodeURIComponent(target)}`;
          return;
        }
        if (!sessions.some((session) => session.id === sid)) { onSessionMissing(); return; }
        const results = await api.results(sid);
        dispatch(sessionLoaded({ sid, results, sessions }));
        const source = schema.tables[0]?.name; if (source) await loadPreview(source);
        if (active) setReady(true);
      } catch (error) { if (error instanceof ApiError && error.status === 404) onMissing(); else dispatch(questionFailed(error instanceof Error ? error.message : "Không thể khởi tạo giao diện")); }
    })();
    return () => { active = false; controller.current?.abort(); };
  }, [dispatch, loadPreview, onMissing, onSessionMissing, sid, wid]);
  useEffect(() => { if (app.selectedModel) storageSet(localStorage, "viqa.model", app.selectedModel); }, [app.selectedModel]);
  const ask = useCallback(async (question: string, parentId?: string) => {
    if (!app.session.sid || app.ask.status === "running") return;
    lastQuestion.current = question; dispatch(questionStarted(question)); controller.current = new AbortController();
    try { await postSSE(`/api/sessions/${encodeURIComponent(app.session.sid)}/ask`, { question, model_id: app.selectedModel, ...(parentId ? { parent_id: parentId } : {}) }, (message) => dispatch(eventReceived(message)), controller.current.signal); }
    catch (error) { if (!controller.current.signal.aborted) dispatch(questionFailed(error instanceof ApiError && error.status === 409 && error.detail === "Mô hình chưa sẵn sàng" ? "Mô hình chưa được cấu hình trên máy chủ" : error instanceof Error ? error.message : "Lỗi mạng")); }
  }, [app.ask.status, app.selectedModel, app.session.sid, dispatch]);
  if (!ready || !workspaceSchema) return <p className="loading-page"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải workspace…</p>;
  return <div className="app-shell"><TopBar /><div className="workspace"><DataFlow wid={wid} onSchemaReload={() => void reloadSchema()} onSource={(name) => void loadPreview(name)} onResult={(id) => void loadResult(id)} /><MainPanel wid={wid} workspaceSchema={workspaceSchema} onSchemaReload={reloadSchema} onResult={(id) => void loadResult(id)} /><Assistant onAsk={(question, parentId) => void ask(question, parentId)} onStop={() => { controller.current?.abort(); dispatch(questionStopped()); }} onRetry={() => void ask(lastQuestion.current)} /></div></div>;
}
