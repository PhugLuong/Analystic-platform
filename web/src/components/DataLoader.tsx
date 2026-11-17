import { useMemo, useRef, useState } from "react";
import { ArrowLeft, ClipboardPaste, Cloud, FileSpreadsheet, Loader2, Upload, X } from "lucide-react";

import type { ModelInfo } from "../api/types";
import { ApiError, api, apiFetch } from "../api/client";

const ACCEPTED = new Set(["csv", "tsv", "json", "xlsx"]);
const MAX = 50 * 1024 * 1024;

function validate(files: File[]): string {
  if (files.length > 10) return "Cần từ 1 đến 10 file";
  const unsupported = files.find((file) => !ACCEPTED.has(file.name.split(".").pop()?.toLowerCase() ?? ""));
  if (unsupported) return `File "${unsupported.name}": chỉ nhận CSV, TSV, JSON hoặc XLSX`;
  const large = files.find((file) => file.size > MAX);
  return large ? `File "${large.name}" vượt quá 50 MB` : "";
}

export function DataLoader({ wid, models = [], selectedModel = "", embedded = false, onCancel, onDone }: { wid?: string; models?: ModelInfo[]; selectedModel?: string; embedded?: boolean; onCancel?: () => void; onDone?: (tables: string[]) => void }) {
  const [name, setName] = useState(""); const [files, setFiles] = useState<File[]>([]);
  const [tab, setTab] = useState<"files" | "paste">("files"); const [paste, setPaste] = useState("");
  const [tableName, setTableName] = useState("du_lieu_dan"); const [serverError, setServerError] = useState("");
  const [nameInteracted, setNameInteracted] = useState(false); const [submitted, setSubmitted] = useState(false);
  const [useAi, setUseAi] = useState(true); const [inferring, setInferring] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [sending, setSending] = useState(false); const controller = useRef<AbortController | null>(null);
  const cloudModel = models.find((model) => model.id === selectedModel && model.hosting === "cloud");
  const fileError = useMemo(() => validate(files), [files]);
  const invalidName = !wid && (name.trim().length < 1 || name.trim().length > 80);
  const nameError = invalidName && (nameInteracted || submitted) ? "Tên workspace phải từ 1 đến 80 ký tự" : "";
  const missing = tab === "files" ? files.length === 0 : paste.trim().length === 0;
  const disabled = Boolean(fileError || missing || sending);
  const addFiles = (incoming: FileList | File[]) => {
    const values = [...files];
    for (const file of Array.from(incoming)) { const index = values.findIndex((value) => value.name === file.name); if (index >= 0) values[index] = file; else values.push(file); }
    setFiles(values);
  };
  const submit = async () => {
    setSubmitted(true); if (disabled || invalidName) return; setSending(true); setServerError(""); controller.current = new AbortController();
    const body = new FormData(); if (!wid) body.append("name", name.trim());
    if (tab === "files") files.forEach((file) => body.append("files", file));
    else { body.append("paste_text", paste); body.append("paste_table_name", tableName.trim() || "du_lieu_dan"); }
    try {
      const response = await apiFetch(wid ? `/api/workspaces/${encodeURIComponent(wid)}/tables` : "/api/workspaces", { method: "POST", body, signal: controller.current.signal });
      if (!response.ok) { const payload = await response.json() as { detail?: string }; throw new ApiError(response.status, payload.detail ?? "Không thể nạp dữ liệu"); }
      const payload = await response.json() as { id?: string; tables?: unknown[] };
      if (wid && onDone) { onDone(payload.tables?.map((table) => typeof table === "string" ? table : (table as { name?: string }).name ?? "").filter(Boolean) ?? []); return; }
      const destination = wid ?? payload.id;
      const infer = !wid && useAi && Boolean(payload.id);
      if (infer) { setInferring(true); try { await api.inferWorkspace(destination!, selectedModel || undefined); } catch { /* the notes tab shows the retry option */ } }
      if (destination) window.location.hash = `#/w/${encodeURIComponent(destination)}/${infer ? "catalog" : "model"}`;
    } catch (caught) { if (!(caught instanceof DOMException && caught.name === "AbortError")) setServerError(caught instanceof ApiError ? caught.detail : "Không thể kết nối máy chủ"); }
    finally { setSending(false); setInferring(false); }
  };
  const Shell = embedded ? "div" : "main";
  return <Shell className={embedded ? "loader-embedded" : "loader-page"}>{!embedded && <a className="back-link" href={wid ? `#/w/${encodeURIComponent(wid)}` : "#/"}><ArrowLeft size={16} strokeWidth={1.75} aria-hidden />Quay lại</a>}
    <div className="loader-panel">{!embedded && <h1>{wid ? "Thêm bảng" : "Tạo workspace mới"}</h1>}<p className="loader-sub">Tải CSV, TSV, JSON, XLSX hoặc dán bảng từ Excel.</p>
    {!wid && <label>Tên workspace<input aria-label="Tên workspace" value={name} maxLength={80} onBlur={() => setNameInteracted(true)} onChange={(event) => { setName(event.target.value); setNameInteracted(true); }} /></label>}
    {nameError && <p className="field-error">{nameError}</p>}
    <div className="loader-tabs" role="tablist"><button type="button" role="tab" aria-selected={tab === "files"} className={tab === "files" ? "active" : ""} onClick={() => setTab("files")}><Upload size={16} strokeWidth={1.75} aria-hidden />Tải file</button><button type="button" role="tab" aria-selected={tab === "paste"} className={tab === "paste" ? "active" : ""} onClick={() => setTab("paste")}><ClipboardPaste size={16} strokeWidth={1.75} aria-hidden />Dán dữ liệu</button></div>
    {tab === "files" ? <><div className={dragging ? "drop-zone dragging" : "drop-zone"} data-testid="drop-zone" onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files); }}>
      <Upload size={24} strokeWidth={1.75} aria-hidden /><span className="drop-title">Kéo thả file vào đây</span><span className="drop-or">hoặc <label className="file-choice">chọn file<input aria-label="Chọn file" type="file" multiple accept=".csv,.tsv,.json,.xlsx" onChange={(event) => event.target.files && addFiles(event.target.files)} /></label></span><small>CSV, TSV, JSON, XLSX · tối đa 10 file · mỗi file ≤ 50 MB</small>
    </div><div className="selected-files">{files.map((file) => { const label = `Xóa ${file.name}`; return <div className="selected-file" key={file.name}><FileSpreadsheet size={16} strokeWidth={1.75} aria-hidden /><span>{file.name}</span><span className="file-size">{Math.ceil(file.size / 1024)} kB</span><button className="icon-button danger-button" aria-label={label} title={label} onClick={() => setFiles((values) => values.filter((value) => value.name !== file.name))}><X size={14} strokeWidth={1.75} /></button></div>; })}</div></>
      : <><p>Dán bảng từ Excel (phân cách bằng tab), CSV hoặc JSON</p><label>Tên bảng<input value={tableName} onChange={(event) => setTableName(event.target.value)} /></label><label>Dữ liệu<textarea aria-label="Dữ liệu dán" value={paste} onChange={(event) => setPaste(event.target.value)} /></label></>}
    {fileError && <p className="field-error">{fileError}</p>}{serverError && <div className="notice error">{serverError}</div>}
    {!wid && <div className="ai-box"><label className="ai-option"><input type="checkbox" aria-label="Để AI đề xuất mô tả cột và quy tắc sau khi tải lên" checked={useAi} onChange={(event) => setUseAi(event.target.checked)} />Để AI đề xuất mô tả cột và quy tắc sau khi tải lên</label>
      {useAi && cloudModel && <p className="muted">Lược đồ và vài giá trị mẫu sẽ được gửi tới {cloudModel.label}</p>}</div>}
    <p className="privacy-note"><Cloud size={14} strokeWidth={1.75} aria-hidden />Dữ liệu được lưu trên máy chủ ViSight. Khi hỏi đáp, lược đồ và vài giá trị mẫu được gửi tới mô hình ngôn ngữ đã chọn.</p>
    <div className="loader-actions"><button type="button" onClick={() => sending ? controller.current?.abort() : onCancel ? onCancel() : history.back()}>Hủy</button><button type="button" className="primary" disabled={disabled} onClick={() => void submit()}>{inferring ? <><Loader2 className="spin" size={14} strokeWidth={1.75} aria-hidden />Đang để AI đọc dữ liệu…</> : sending ? "Đang nạp…" : wid ? "Thêm bảng" : "Tạo workspace"}</button></div>
    </div>
  </Shell>;
}
