import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { workspaceIdentity } from "./api/identity";
import { Cpu, LayoutDashboard, Loader2, PanelLeft } from "lucide-react";

import { ApiError, api } from "./api/client";
import type { ModelInfo, WorkspaceSchema } from "./api/types";
import { postSSE } from "./api/sse";
import { Assistant } from "./components/Assistant";
import { DataFlow } from "./components/DataFlow";
import { DataLoader } from "./components/DataLoader";
import { MainPanel } from "./components/MainPanel";
import { NotesEditor } from "./components/NotesEditor";
import { ProposalsPanel } from "./components/ProposalsPanel";
import { Rail } from "./components/Rail";
import { RelationDiagram } from "./components/RelationDiagram";
import { TopBar } from "./components/TopBar";
import { WorkspaceList } from "./components/WorkspaceList";
import { parseRoute, routeHref, type Route, type Screen } from "./routing";
import { useAppDispatch, useAppSelector } from "./store";
import { bootstrapped, eventReceived, modelSelected, previewLoaded, questionFailed, questionStarted, questionStopped, resultLoaded, sessionLoaded, viewSource, workspaceChanged } from "./store/appSlice";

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
  const content = route.kind === "list" ? <Standalone><Rail /><WorkspaceList /></Standalone> : route.kind === "new" ? <Standalone><Rail /><NewWorkspace /></Standalone>
    : route.kind === "add" ? <Standalone><Rail wid={route.wid} screen="data" /><AddRoute wid={route.wid} onMissing={missingWorkspace} /></Standalone>
      : <WorkspaceRoute key={`${route.wid}:${route.kind === "session" ? route.sid : ""}`} wid={route.wid} sid={route.kind === "session" ? route.sid : undefined} onMissing={missingWorkspace}
        screen={route.screen} onSessionMissing={() => { setFlash("Phiên không còn tồn tại"); window.location.hash = routeHref({ kind: "workspace", wid: route.wid, screen: route.screen }); }} />;
  return <>{flash && <div className="notice error route-flash">{flash}</div>}{content}</>;
}

function Standalone({ children }: { children: ReactNode }) {
  return <div className="standalone-shell">{children}</div>;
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

function WorkspaceRoute({ wid, sid, screen, onMissing, onSessionMissing }: { wid: string; sid?: string; screen: Screen; onMissing: () => void; onSessionMissing: () => void }) {
  const dispatch = useAppDispatch(); const app = useAppSelector((state) => state.app);
  const [workspaceSchema, setWorkspaceSchema] = useState<WorkspaceSchema | null>(null); const [ready, setReady] = useState(false);
  const [assistantHidden, setAssistantHidden] = useState(() => storageGet(localStorage, "viqa.assistant-hidden") === "1");
  const [flowOpen, setFlowOpen] = useState(() => storageGet(localStorage, "viqa.flow-open") === "1");
  const [initialScreen] = useState(screen);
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
          window.location.hash = routeHref({ kind: "session", wid, sid: target, screen: initialScreen });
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
  }, [dispatch, initialScreen, loadPreview, onMissing, onSessionMissing, sid, wid]);
  useEffect(() => { if (app.selectedModel) storageSet(localStorage, "viqa.model", app.selectedModel); }, [app.selectedModel]);
  const ask = useCallback(async (question: string, parentId?: string) => {
    if (!app.session.sid || app.ask.status === "running") return;
    lastQuestion.current = question; dispatch(questionStarted(question)); controller.current = new AbortController();
    try { await postSSE(`/api/sessions/${encodeURIComponent(app.session.sid)}/ask`, { question, model_id: app.selectedModel, ...(parentId ? { parent_id: parentId } : {}) }, (message) => dispatch(eventReceived(message)), controller.current.signal); }
    catch (error) { if (!controller.current.signal.aborted) dispatch(questionFailed(error instanceof ApiError && error.status === 409 && error.detail === "Mô hình chưa sẵn sàng" ? "Mô hình chưa được cấu hình trên máy chủ" : error instanceof Error ? error.message : "Lỗi mạng")); }
  }, [app.ask.status, app.selectedModel, app.session.sid, dispatch]);
  if (!ready || !workspaceSchema) return <p className="loading-page"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải workspace…</p>;
  const assistantVisible = (screen === "data" || screen === "page") && !assistantHidden;
  const navigateToData = (name: string) => {
    dispatch(viewSource(name)); void loadPreview(name);
    window.location.hash = routeHref(sid ? { kind: "session", wid, sid, screen: "data" } : { kind: "workspace", wid, screen: "data" });
  };
  const screenContent = screen === "data" ? <div className="data-screen">
    <div className="screen-toolbar"><button className="icon-button" type="button" aria-label={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} title={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} onClick={() => { const open = !flowOpen; setFlowOpen(open); storageSet(localStorage, "viqa.flow-open", open ? "1" : ""); }}><PanelLeft size={18} strokeWidth={1.75} /></button></div>
    <div className={flowOpen ? "data-layout flow-open" : "data-layout"}>{flowOpen && <DataFlow wid={wid} onSchemaReload={() => void reloadSchema()} onSource={(name) => void loadPreview(name)} onResult={(id) => void loadResult(id)} />}<MainPanel wid={wid} workspaceSchema={workspaceSchema} onResult={(id) => void loadResult(id)} /></div>
  </div> : screen === "model" ? <main className="screen-content"><ScreenHead title="Model View" description="Quan hệ giữa các bảng trong workspace" /><RelationDiagram schema={workspaceSchema} onSelect={navigateToData} /></main>
    : screen === "page" ? <main className="screen-content"><ScreenHead title="Page View" description="Tổng hợp các biểu đồ bạn đã thêm" /><div className="page-empty"><LayoutDashboard size={32} strokeWidth={1.75} aria-hidden /><p>Chưa có biểu đồ nào. Thêm biểu đồ từ tab Phân tích bằng nút ⊕.</p></div></main>
      : <main className="screen-content"><ScreenHead title="Tri thức" description="Ý nghĩa các trường và quy tắc nghiệp vụ của workspace" /><ProposalsPanel wid={wid} schema={workspaceSchema} onSchemaReload={reloadSchema} modelId={app.selectedModel || undefined} /><NotesEditor wid={wid} schema={workspaceSchema} onSchemaReload={reloadSchema} /></main>;
  return <div className={assistantVisible ? "app-shell" : "app-shell assistant-hidden"}>
    <Rail wid={wid} sid={sid} screen={screen} />
    <section className="workspace-center"><TopBar wid={wid} screen={screen} assistantHidden={assistantHidden} onAssistantHiddenChange={setAssistantHidden} /><div className="screen-scroll">{screenContent}</div></section>
    {assistantVisible && <div className="assistant-column"><Assistant onAsk={(question, parentId) => void ask(question, parentId)} onStop={() => { controller.current?.abort(); dispatch(questionStopped()); }} onRetry={() => void ask(lastQuestion.current)} /><div className="model-row"><label className="model-picker"><Cpu size={16} strokeWidth={1.75} aria-hidden />Mô hình<select aria-label="Mô hình" value={app.selectedModel} onChange={(event) => dispatch(modelSelected(event.target.value))}>{app.models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>{model.label}{model.available ? "" : " — Chưa cấu hình"}</option>)}</select></label></div></div>}
  </div>;
}

function ScreenHead({ title, description }: { title: string; description: string }) {
  return <header className="screen-head"><h1>{title}</h1><p>{description}</p></header>;
}
