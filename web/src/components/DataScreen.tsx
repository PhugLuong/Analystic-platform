import { useEffect, useState } from "react";
import { NotebookText, PanelLeft, Plus, Table2 } from "lucide-react";

import type { WorkspaceSchema } from "../api/types";
import { formatNumber } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { viewSource } from "../store/appSlice";
import { Card } from "./Card";
import { DataFlow } from "./DataFlow";
import { TableView } from "./TableView";

type Tab = "data" | "analysis";

export function DataScreen({ wid, workspaceSchema, flowOpen, onFlowOpenChange, onSchemaReload, onSource, onResult }: {
  wid: string;
  workspaceSchema: WorkspaceSchema;
  flowOpen: boolean;
  onFlowOpenChange: (open: boolean) => void;
  onSchemaReload: () => void;
  onSource: (name: string) => void;
  onResult: (id: string) => void;
}) {
  const dispatch = useAppDispatch();
  const { ask, view, workspace } = useAppSelector((state) => state.app);
  const [tab, setTab] = useState<Tab>(() => view.kind === "result" ? "analysis" : "data");
  useEffect(() => setTab(view.kind === "result" ? "analysis" : "data"), [view]);
  useEffect(() => { if (ask.status === "running") setTab("analysis"); }, [ask.status]);

  const selectedName = view.kind === "source" ? view.table : workspaceSchema.tables[0]?.name;
  const selectedTable = workspaceSchema.tables.find((table) => table.name === selectedName) ?? workspaceSchema.tables[0];
  const selectTable = (name: string) => { dispatch(viewSource(name)); onSource(name); };
  return <div className="data-screen">
    <div className="screen-toolbar">
      <button className="icon-button" type="button" aria-label={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} title={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} onClick={() => onFlowOpenChange(!flowOpen)}><PanelLeft size={18} strokeWidth={1.75} /></button>
      <div className="data-tabs" role="tablist" aria-label="Nguồn dữ liệu">
        <button type="button" role="tab" aria-selected={tab === "data"} className={tab === "data" ? "active" : ""} onClick={() => setTab("data")}><Table2 size={16} strokeWidth={1.75} />Dữ liệu</button>
        <button type="button" role="tab" aria-selected={tab === "analysis"} className={tab === "analysis" ? "active" : ""} onClick={() => setTab("analysis")}><NotebookText size={16} strokeWidth={1.75} />Phân tích</button>
      </div>
    </div>
    <div className={flowOpen ? "data-layout flow-open" : "data-layout"}>
      {flowOpen && <DataFlow wid={wid} onSchemaReload={onSchemaReload} onSource={onSource} onResult={onResult} />}
      <main className="data-content">
        {tab === "data" ? <div className="data-tab">
          <div className="table-chips" role="group" aria-label="Bảng dữ liệu">
            {workspaceSchema.tables.map((table) => <button type="button" className={table.name === selectedTable?.name ? "active" : ""} aria-pressed={table.name === selectedTable?.name} key={table.name} onClick={() => selectTable(table.name)}>{table.name} · {formatNumber(table.row_count)}</button>)}
            {workspace?.origin === "upload" && <a className="add-data-link" href={`#/w/${encodeURIComponent(wid)}/add`}><Plus size={15} strokeWidth={1.75} />Thêm dữ liệu</a>}
          </div>
          {selectedTable ? <Card title={<code>{selectedTable.name}</code>} subtitle={`${formatNumber(selectedTable.row_count)} dòng × ${selectedTable.columns.length} cột`}>
            {selectedTable.description_vi && <p className="table-description">{selectedTable.description_vi}</p>}
            <TableView wid={wid} table={selectedTable} />
          </Card> : <p className="data-empty">Workspace chưa có bảng.</p>}
        </div> : <div className="analysis-tab" />}
      </main>
    </div>
  </div>;
}
