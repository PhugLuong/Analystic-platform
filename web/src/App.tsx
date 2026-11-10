import { useCallback, useEffect, useRef } from "react";

import { ApiError, api } from "./api/client";
import { postSSE } from "./api/sse";
import { Assistant } from "./components/Assistant";
import { DataFlow } from "./components/DataFlow";
import { MainPanel } from "./components/MainPanel";
import { TopBar } from "./components/TopBar";
import { useAppDispatch, useAppSelector } from "./store";
import { bootstrapped, eventReceived, modelSelected, previewLoaded, questionFailed, questionStarted, questionStopped, resultLoaded, sessionLoaded } from "./store/appSlice";

function storageGet(storage: Storage, key: string): string { try { return storage.getItem(key) ?? ""; } catch { return ""; } }
function storageSet(storage: Storage, key: string, value: string): void { try { storage.setItem(key, value); } catch { /* private mode */ } }

export function App() {
  const dispatch = useAppDispatch(); const app = useAppSelector((state) => state.app); const initialized = useRef(false); const controller = useRef<AbortController | null>(null); const lastQuestion = useRef("");
  const loadPreview = useCallback(async (name: string) => { try { dispatch(previewLoaded(await api.preview(name))); } catch { /* source remains selectable */ } }, [dispatch]);
  const loadResult = useCallback(async (id: string) => {
    if (!app.session.sid || app.session.records[id]?.rows) return;
    try { dispatch(resultLoaded(await api.result(app.session.sid, id))); } catch { /* summary remains visible */ }
  }, [app.session.records, app.session.sid, dispatch]);
  useEffect(() => {
    if (initialized.current) return; initialized.current = true;
    void (async () => {
      try {
        const [health, schema, models] = await Promise.all([api.health(), api.schema(), api.models()]);
        dispatch(bootstrapped({ health, schema, models }));
        const savedModel = storageGet(localStorage, "viqa.model"); if (models.some((model) => model.id === savedModel && model.available)) dispatch(modelSelected(savedModel));
        let sid = storageGet(sessionStorage, "viqa.sid"); let results: import("./api/types").ResultRecord[] = [];
        if (sid) { try { results = await api.results(sid); } catch (error) { if (!(error instanceof ApiError) || error.status !== 404) throw error; sid = ""; } }
        if (!sid) { sid = (await api.createSession()).session_id; storageSet(sessionStorage, "viqa.sid", sid); }
        dispatch(sessionLoaded({ sid, results }));
        const source = schema.tables.find((table) => table.name === "orders")?.name ?? schema.tables[0]?.name; if (source) await loadPreview(source);
      } catch (error) { dispatch(questionFailed(error instanceof Error ? error.message : "Không thể khởi tạo giao diện")); }
    })();
  }, [dispatch, loadPreview]);
  useEffect(() => { if (app.selectedModel) storageSet(localStorage, "viqa.model", app.selectedModel); }, [app.selectedModel]);
  const ask = useCallback(async (question: string) => {
    if (!app.session.sid || app.ask.status === "running") return;
    lastQuestion.current = question; dispatch(questionStarted(question)); controller.current = new AbortController();
    try { await postSSE(`/api/sessions/${encodeURIComponent(app.session.sid)}/ask`, { question, model_id: app.selectedModel }, (message) => dispatch(eventReceived(message)), controller.current.signal); }
    catch (error) { if (!controller.current.signal.aborted) dispatch(questionFailed(error instanceof ApiError && error.status === 409 ? "Mô hình chưa được cấu hình trên máy chủ" : error instanceof Error ? error.message : "Lỗi mạng")); }
  }, [app.ask.status, app.selectedModel, app.session.sid, dispatch]);
  const stop = () => { controller.current?.abort(); dispatch(questionStopped()); };
  return <div className="app-shell"><TopBar /><div className="workspace"><DataFlow onSource={(name) => void loadPreview(name)} onResult={(id) => void loadResult(id)} /><MainPanel /><Assistant onAsk={(question) => void ask(question)} onStop={stop} onRetry={() => void ask(lastQuestion.current)} /></div></div>;
}
