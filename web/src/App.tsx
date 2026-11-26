import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { workspaceIdentity } from "./api/identity";
import { thumbnailCache } from "./chart/thumbnailCache";
import { Loader2 } from "lucide-react";

import { ApiError, api, setUnauthorizedHandler } from "./api/client";
import type { AskRequest, AuthMe, ReportRequestBody, ResultRecord, WorkspaceSchema } from "./api/types";
import { postSSE } from "./api/sse";
import { Assistant } from "./components/Assistant";
import { AssistantResizer, useAssistantWidth } from "./components/AssistantResizer";
import { DataLoader } from "./components/DataLoader";
import { DataScreen } from "./components/DataScreen";
import { LoginScreen } from "./components/LoginScreen";
import { CatalogScreen } from "./components/CatalogScreen";
import { PageScreen } from "./components/PageScreen";
import { Rail } from "./components/Rail";
import { ModelScreen } from "./components/ModelScreen";
import { TopBar } from "./components/TopBar";
import { UsersScreen } from "./components/UsersScreen";
import { HomeScreen, LAST_WORKSPACE_KEY, PENDING_ASK_KEY } from "./components/HomeScreen";
import { pickPage } from "./page/activePage";
import { parseRoute, routeHref, type Route, type Screen } from "./routing";
import { useAppDispatch, useAppSelector } from "./store";
import { authLost, authResolved, bootstrapped, eventReceived, modelSelected, pageLoaded, pagesLoaded, previewLoaded, questionFailed, questionStarted, questionStopped, resultLoaded, resultsMerged, sessionLoaded, signedOut, viewResult, workspaceChanged } from "./store/appSlice";

const PENDING_ASK_TTL_MS = 2 * 60 * 1000;

type RetryRequest = { kind: "ask"; question: string; parentId?: string; noClarify?: boolean } | { kind: "report"; body: ReportRequestBody };

function storageGet(storage: Storage, key: string): string { try { return storage.getItem(key) ?? ""; } catch { return ""; } }
function storageSet(storage: Storage, key: string, value: string): void { try { storage.setItem(key, value); } catch { /* private mode */ } }

export function App() {
  const dispatch = useAppDispatch(); const auth = useAppSelector((state) => state.app.auth); const [offline, setOffline] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    void api.me().then((me) => { if (live) dispatch(authResolved(me)); })
      .catch((error: unknown) => { if (!live) return; if (error instanceof ApiError && error.status === 401) dispatch(authLost("")); else setOffline(true); });
    return () => { live = false; };
  }, [attempt, dispatch]);
  useEffect(() => { setUnauthorizedHandler(() => dispatch(authLost("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."))); return () => setUnauthorizedHandler(null); }, [dispatch]);
  const signedIn = (me: AuthMe) => { if (auth.username && auth.username !== me.username) { thumbnailCache.clear(); dispatch(signedOut()); } dispatch(authResolved(me)); };
  if (auth.status === "checking") return offline
    ? <div className="auth-page"><div className="auth-offline"><p>Không kết nối được máy chủ.</p><button type="button" onClick={() => { setOffline(false); setAttempt(attempt + 1); }}>Thử lại</button></div></div>
    : <div className="auth-page"><p className="muted">Đang tải…</p></div>;
  if (auth.status === "anonymous") return <LoginScreen notice={auth.notice} onSignedIn={signedIn} />;
  return <AppRoutes />;
}

function AppRoutes() {
  const auth = useAppSelector((state) => state.app.auth);
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash)); const [flash, setFlash] = useState(""); const denied = useRef(false);
  useEffect(() => {
    if (!window.location.hash) window.location.hash = "#/";
    const change = () => { setRoute(parseRoute(window.location.hash)); if (denied.current) { denied.current = false; setFlash("Cần quyền quản trị viên."); } }; window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const closeCreate = useCallback(() => { window.location.hash = "#/"; }, []);
  // Stable callbacks: WorkspaceRoute reloads (and aborts a running stream) when these change, and a report opens the analysis screen while it is still streaming.
  const missingWorkspace = useCallback(() => { setFlash("Không tìm thấy workspace"); window.location.hash = "#/"; }, []);
  const routeRef = useRef(route);
  useEffect(() => { routeRef.current = route; }, [route]);
  const sessionMissing = useCallback(() => {
    const current = routeRef.current;
    if (current.kind !== "workspace" && current.kind !== "session") return;
    setFlash("Phiên không còn tồn tại"); window.location.hash = routeHref({ kind: "workspace", wid: current.wid, screen: current.screen });
  }, []);
  const blockedUsers = route.kind === "users" && (auth.status === "disabled" || auth.role !== "admin");
  useEffect(() => {
    if (!blockedUsers) return;
    denied.current = auth.status !== "disabled";
    window.location.hash = "#/";
  }, [auth.status, blockedUsers]);
  const content = route.kind === "users" ? (blockedUsers ? null : <Standalone><Rail /><UsersScreen /></Standalone>) : route.kind === "list" ? <Standalone><Rail /><HomeScreen /></Standalone> : route.kind === "new" ? <Standalone><Rail /><HomeScreen createOpen onCloseCreate={closeCreate} /></Standalone>
    : route.kind === "add" ? <AddRoute wid={route.wid} onMissing={missingWorkspace} />
      : <WorkspaceRoute key={`${route.wid}:${route.kind === "session" ? route.sid : ""}`} wid={route.wid} sid={route.kind === "session" ? route.sid : undefined} onMissing={missingWorkspace}
        screen={route.screen} onSessionMissing={sessionMissing} />;
  return <>{flash && <div className="notice error route-flash">{flash}</div>}{content}</>;
}

function Standalone({ children }: { children: ReactNode }) {
  return <div className="standalone-shell">{children}</div>;
}

function AddRoute({ wid, onMissing }: { wid: string; onMissing: () => void }) {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => { void api.workspaceSchema(wid).then((schema) => { if (schema.readonly) window.location.hash = `#/w/${encodeURIComponent(wid)}`; else setName(schema.display_name || schema.dataset); }).catch(onMissing); }, [onMissing, wid]);
  return <div className="app-shell assistant-hidden">
    <Rail wid={wid} screen="data" />
    <section className="workspace-center">
      <header className="topbar"><nav className="crumbs" aria-label="Đường dẫn"><a className="crumb-root" href="#/">Workspace</a><span className="crumb-sep" aria-hidden>›</span><span className="crumb-ws">{name ?? "…"}</span><span className="crumb-sep" aria-hidden>›</span><span className="crumb-screen">Thêm dữ liệu</span></nav></header>
      <div className="screen-scroll">{name === null ? <p className="loading-page"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải…</p> : <DataLoader wid={wid} />}</div>
    </section>
  </div>;
}

function WorkspaceRoute({ wid, sid, screen, onMissing, onSessionMissing }: { wid: string; sid?: string; screen: Screen; onMissing: () => void; onSessionMissing: () => void }) {
  const dispatch = useAppDispatch(); const app = useAppSelector((state) => state.app);
  const [workspaceSchema, setWorkspaceSchema] = useState<WorkspaceSchema | null>(null); const [ready, setReady] = useState(false);
  const [assistantHidden, setAssistantHidden] = useState(() => storageGet(localStorage, "viqa.assistant-hidden") === "1");
  const assistantWidth = useAssistantWidth();
  const [presenting, setPresenting] = useState(false); const [pageLoadError, setPageLoadError] = useState("");
  const [initialScreen] = useState(screen);
  const controller = useRef<AbortController | null>(null); const lastRequest = useRef<RetryRequest | null>(null);
  const loadPreview = useCallback(async (name: string) => { try { dispatch(previewLoaded(await api.workspacePreview(wid, name))); } catch { /* table remains selectable */ } }, [dispatch, wid]);
  const loadResult = useCallback(async (id: string) => { if (!app.session.sid) return; if (app.session.records[id]?.rows) return app.session.records[id]; try { const value = await api.result(app.session.sid, id); dispatch(resultLoaded(value)); return value; } catch { return undefined; } }, [app.session.records, app.session.sid, dispatch]);
  const loadPage = useCallback(async () => {
    setPageLoadError("");
    try {
      const { pages } = await api.pages(wid);
      dispatch(pagesLoaded(pages));
      const pid = pickPage(wid, pages);
      if (!pid) throw new Error("Không có trang tổng quan nào");
      dispatch(pageLoaded(await api.pageById(wid, pid)));
    } catch (error) { setPageLoadError(error instanceof ApiError ? error.detail : error instanceof Error ? error.message : "Không thể tải Tổng quan"); }
  }, [dispatch, wid]);
  const reloadSchema = useCallback(async () => { const value = await api.workspaceSchema(wid); setWorkspaceSchema(value); dispatch(bootstrapped({ health: app.health ?? { status: "ok", dataset: value.dataset, tables: value.tables.length, fake_llm: false }, schema: value, models: app.models })); }, [app.health, app.models, dispatch, wid]);
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [health, schema, models] = await Promise.all([api.health(), api.workspaceSchema(wid), api.models()]);
        if (!active) return;
        const identity = workspaceIdentity(wid, schema);
        dispatch(workspaceChanged(identity)); setWorkspaceSchema(schema); dispatch(bootstrapped({ health, schema, models }));
        void loadPage();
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
        if (active) { storageSet(localStorage, LAST_WORKSPACE_KEY, wid); setReady(true); }
      } catch (error) { if (error instanceof ApiError && error.status === 404) onMissing(); else dispatch(questionFailed(error instanceof Error ? error.message : "Không thể khởi tạo giao diện")); }
    })();
    return () => { active = false; controller.current?.abort(); };
  }, [dispatch, initialScreen, loadPage, loadPreview, onMissing, onSessionMissing, sid, wid]);
  useEffect(() => { if (app.selectedModel) storageSet(localStorage, "viqa.model", app.selectedModel); }, [app.selectedModel]);
  const ask = useCallback(async (question: string, parentId?: string, noClarify?: boolean) => {
    if (!app.session.sid || app.ask.status === "running") return;
    lastRequest.current = { kind: "ask", question, parentId, noClarify }; dispatch(questionStarted(question)); controller.current = new AbortController();
    let finalAnswer: ResultRecord | undefined;
    try { await postSSE(`/api/sessions/${encodeURIComponent(app.session.sid)}/ask`, { question, model_id: app.selectedModel, ...(parentId ? { parent_id: parentId } : {}), ...(noClarify ? { no_clarify: true } : {}) } satisfies AskRequest, (message) => { if (message.event === "answer") finalAnswer = message.data as unknown as ResultRecord; dispatch(eventReceived(message)); }, controller.current.signal); }
    catch (error) { if (!controller.current.signal.aborted) dispatch(questionFailed(error instanceof ApiError && error.status === 409 && error.detail === "Mô hình chưa sẵn sàng" ? "Mô hình chưa được cấu hình trên máy chủ" : error instanceof Error ? error.message : "Lỗi mạng")); }
    finally { if (finalAnswer?.question_type === "report" || controller.current.signal.aborted) { try { dispatch(resultsMerged(await api.results(app.session.sid))); } catch { /* keep streamed records */ } } }
  }, [app.ask.status, app.selectedModel, app.session.sid, dispatch]);
  useEffect(() => {
    if (!ready || !app.session.sid) return;
    const raw = storageGet(sessionStorage, PENDING_ASK_KEY); if (!raw) return;
    try { sessionStorage.removeItem(PENDING_ASK_KEY); } catch { /* private mode */ }
    let pending: { wid?: unknown; question?: unknown; at?: unknown } | null;
    try { pending = JSON.parse(raw) as { wid?: unknown; question?: unknown; at?: unknown } | null; } catch { return; }
    if (!pending || pending.wid !== wid || typeof pending.question !== "string" || !pending.question.trim() || typeof pending.at !== "number" || Date.now() - pending.at > PENDING_ASK_TTL_MS) return;
    void ask(pending.question);
  }, [ask, app.session.sid, ready, wid]);
  const writeReport = useCallback(async (body: ReportRequestBody) => {
    if (!app.session.sid || app.ask.status === "running") return;
    const question = body.focus || "Báo cáo từ trang tổng quan";
    lastRequest.current = { kind: "report", body }; dispatch(questionStarted(question)); controller.current = new AbortController();
    // The analysis screen opens as soon as the server starts streaming, so the text can be read while it is written; a refused request stays where it was.
    let opened = false;
    try {
      await postSSE(`/api/sessions/${encodeURIComponent(app.session.sid)}/report`, { ...body, model_id: app.selectedModel }, (message) => {
        if (!opened) { opened = true; window.location.hash = routeHref({ kind: "session", wid, sid: app.session.sid, screen: "data" }); }
        dispatch(eventReceived(message));
      }, controller.current.signal);
    } catch (error) {
      if (!controller.current.signal.aborted) dispatch(questionFailed(error instanceof ApiError ? error.detail : error instanceof Error ? error.message : "Lỗi mạng"));
    } finally {
      try { dispatch(resultsMerged(await api.results(app.session.sid))); } catch { /* keep streamed records */ }
    }
  }, [app.ask.status, app.selectedModel, app.session.sid, dispatch, wid]);
  // Repeat the exact request that failed: follow-up context, no_clarify flag, or the report body.
  const retry = () => { const last = lastRequest.current; if (!last) return; if (last.kind === "ask") void ask(last.question, last.parentId, last.noClarify); else void writeReport(last.body); };
  if (!ready || !workspaceSchema) return <p className="loading-page fill"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải workspace…</p>;
  const assistantVisible = (screen === "data" || screen === "page") && !assistantHidden;
  const openResult = (id: string) => {
    dispatch(viewResult(id));
    void loadResult(id);
    if (screen !== "data") window.location.hash = routeHref(sid ? { kind: "session", wid, sid, screen: "data" } : { kind: "workspace", wid, screen: "data" });
  };
  const screenContent = screen === "data" ? <DataScreen wid={wid} workspaceSchema={workspaceSchema} onSchemaReload={() => void reloadSchema()} onSource={(name) => void loadPreview(name)} onResult={loadResult}
    onAsk={(question, parentId, noClarify) => void ask(question, parentId, noClarify)} />
    : screen === "model" ? <main className="screen-content model-content"><ModelScreen wid={wid} sid={sid} schema={workspaceSchema} onSchemaReload={reloadSchema} /></main>
    : screen === "page" ? <PageScreen wid={wid} presenting={presenting} onExitPresenting={() => setPresenting(false)} loadError={pageLoadError} onRetry={() => void loadPage()} onReport={writeReport} />
      : <CatalogScreen wid={wid} schema={workspaceSchema} onSchemaReload={reloadSchema} modelId={app.selectedModel || undefined} />;
  if (presenting && screen === "page") return <div className="presentation-shell">{screenContent}</div>;
  const shellClass = ["app-shell", assistantVisible ? "" : "assistant-hidden", assistantVisible && assistantWidth.resizing ? "resizing" : ""].filter(Boolean).join(" ");
  const shellStyle = assistantVisible && assistantWidth.width !== null ? { "--assistant-width": `${assistantWidth.width}px` } as CSSProperties : undefined;
  return <div className={shellClass} style={shellStyle}>
    <Rail wid={wid} sid={sid} screen={screen} />
    <section className="workspace-center"><TopBar wid={wid} screen={screen} assistantHidden={assistantHidden} onAssistantHiddenChange={setAssistantHidden} onPresent={() => setPresenting(true)} /><div className="screen-scroll">{screenContent}</div></section>
    {assistantVisible && <div className="assistant-column"><Assistant wid={wid} screen={screen} onAsk={(question, parentId, noClarify) => void ask(question, parentId, noClarify)} onStop={() => { controller.current?.abort(); dispatch(questionStopped()); }} onRetry={retry} onResult={loadResult} onOpen={openResult} /><AssistantResizer control={assistantWidth} /></div>}
  </div>;
}
