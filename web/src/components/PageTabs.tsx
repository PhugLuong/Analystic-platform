import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, Copy, MoreHorizontal, Pencil, Plus, Trash2 } from "lucide-react";

import type { PageSummary } from "../api/types";

type Props = {
  pages: PageSummary[];
  activeId: string | null;
  onOpen: (id: string) => void;
  onCreate: () => void;
  onRename: (id: string, title: string) => void;
  onDuplicate: (id: string) => void;
  onMove: (id: string, direction: -1 | 1) => void;
  onDelete: (id: string) => void;
};

function MenuItem({ label, icon, run, close, disabled, danger }: { label: string; icon: ReactNode; run: () => void; close: () => void; disabled?: boolean; danger?: boolean }) {
  return <button type="button" role="menuitem" className={danger ? "danger" : undefined} disabled={disabled} onClick={() => { close(); run(); }}>{icon}{label}</button>;
}

/** The page strip at the bottom of the Overview, like the page tabs of Power BI. */
export function PageTabs({ pages, activeId, onOpen, onCreate, onRename, onDuplicate, onMove, onDelete }: Props) {
  const [renaming, setRenaming] = useState("");
  const [draft, setDraft] = useState("");
  const [menu, setMenu] = useState("");
  const [confirming, setConfirming] = useState("");
  const settled = useRef(false);
  const strip = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menu) return;
    const outside = (event: globalThis.MouseEvent) => { if (!(event.target as Element).closest?.(".page-tab-menu-wrap")) setMenu(""); };
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") setMenu(""); };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [menu]);
  useEffect(() => {
    if (!confirming) return;
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") setConfirming(""); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [confirming]);

  const begin = (page: PageSummary) => { settled.current = false; setMenu(""); setRenaming(page.id); setDraft(page.title); };
  const finish = (page: PageSummary, save: boolean) => {
    if (settled.current) return;
    settled.current = true;
    setRenaming("");
    const value = draft.trim();
    if (save && value && value !== page.title) onRename(page.id, value);
  };
  const focusTab = (id: string) => (strip.current?.querySelector(`[data-page-id="${CSS.escape(id)}"]`) as HTMLElement | null)?.focus();
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).tagName === "INPUT") return;
    const focused = (event.target as HTMLElement).closest?.("[data-page-id]")?.getAttribute("data-page-id");
    if (!focused) return;
    const index = pages.findIndex((page) => page.id === focused);
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const next = pages[index + (event.key === "ArrowRight" ? 1 : -1)];
      if (next) focusTab(next.id);
    } else if (event.key === "F2") {
      event.preventDefault();
      begin(pages[index]);
    }
  };
  const context = (event: MouseEvent, page: PageSummary) => { event.preventDefault(); setMenu(page.id); };
  const target = pages.find((page) => page.id === confirming);
  const menuPage = pages.find((page) => page.id === menu);
  const menuIndex = menuPage ? pages.indexOf(menuPage) : -1;
  return <nav className="page-strip" aria-label="Các trang tổng quan">
    <div className="page-strip-tabs" role="tablist" aria-label="Trang tổng quan" ref={strip} onKeyDown={keys}>
      {pages.map((page) => {
        const active = page.id === activeId;
        return <div key={page.id} className={active ? "page-tab-wrap active" : "page-tab-wrap"} role="presentation" onContextMenu={(event) => context(event, page)}>
          {renaming === page.id
            ? <input className="page-tab-input" autoFocus aria-label="Tên trang" value={draft} onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); finish(page, true); } else if (event.key === "Escape") { event.stopPropagation(); finish(page, false); } }}
              onBlur={() => finish(page, true)} />
            : <button type="button" role="tab" data-page-id={page.id} aria-selected={active} tabIndex={active ? 0 : -1} className={active ? "page-tab active" : "page-tab"} title={page.title}
              onClick={() => { if (!active) onOpen(page.id); }} onDoubleClick={() => begin(page)}>{page.title}</button>}
          {active && renaming !== page.id && <span className="page-tab-menu-wrap">
            <button type="button" className="icon-button page-tab-more" aria-label="Tùy chọn trang" title="Tùy chọn trang" aria-haspopup="menu" aria-expanded={menu === page.id} onClick={() => setMenu(menu === page.id ? "" : page.id)}><MoreHorizontal size={14} strokeWidth={1.75} /></button>
          </span>}
        </div>;
      })}
    </div>
    <button type="button" className="icon-button page-add" aria-label="Thêm trang" title="Thêm trang" onClick={onCreate}><Plus size={16} strokeWidth={1.75} /></button>
    {menuPage && <div className="page-tab-menu page-tab-menu-wrap" role="menu" aria-label={`Trang «${menuPage.title}»`}>
      <MenuItem label="Đổi tên" icon={<Pencil size={14} strokeWidth={1.75} aria-hidden />} run={() => begin(menuPage)} close={() => setMenu("")} />
      <MenuItem label="Nhân bản" icon={<Copy size={14} strokeWidth={1.75} aria-hidden />} run={() => onDuplicate(menuPage.id)} close={() => setMenu("")} />
      <MenuItem label="Chuyển sang trái" icon={<ChevronLeft size={14} strokeWidth={1.75} aria-hidden />} run={() => onMove(menuPage.id, -1)} close={() => setMenu("")} disabled={menuIndex <= 0} />
      <MenuItem label="Chuyển sang phải" icon={<ChevronRight size={14} strokeWidth={1.75} aria-hidden />} run={() => onMove(menuPage.id, 1)} close={() => setMenu("")} disabled={menuIndex >= pages.length - 1} />
      <MenuItem label="Xóa" icon={<Trash2 size={14} strokeWidth={1.75} aria-hidden />} run={() => setConfirming(menuPage.id)} close={() => setMenu("")} disabled={pages.length <= 1} danger />
    </div>}
    {target && <div className="dialog-backdrop"><section className="confirm-dialog" role="dialog" aria-modal="true" aria-label="Xóa trang">
      <p>Xóa trang «{target.title}»? Các biểu đồ trên trang này sẽ bị gỡ khỏi Tổng quan, kết quả phân tích gốc vẫn còn.</p>
      <div className="dialog-actions"><button type="button" onClick={() => setConfirming("")}>Hủy</button><button type="button" className="danger-button" onClick={() => { setConfirming(""); onDelete(target.id); }}>Xóa trang</button></div>
    </section></div>}
  </nav>;
}
