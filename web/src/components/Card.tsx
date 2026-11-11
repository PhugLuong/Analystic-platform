import type { JSX, KeyboardEvent, ReactNode } from "react";

export function Card({ title, subtitle, actions, selected = false, id, onSelect, children }: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  selected?: boolean;
  id?: string;
  onSelect?: () => void;
  children: ReactNode;
}): JSX.Element {
  const selectOnKey = (event: KeyboardEvent<HTMLElement>) => {
    if (onSelect && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      onSelect();
    }
  };
  return <section className={selected ? "card selected" : "card"} id={id}>
    <header className="card-header" onClick={onSelect} onKeyDown={selectOnKey} role={onSelect ? "button" : undefined} tabIndex={onSelect ? 0 : undefined}>
      <div className="card-heading"><div className="card-title">{title}</div>{subtitle && <div className="card-subtitle">{subtitle}</div>}</div>
      {actions && <div className="card-actions" onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>{actions}</div>}
    </header>
    <div className="card-body">{children}</div>
  </section>;
}
