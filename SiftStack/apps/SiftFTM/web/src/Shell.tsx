import type { ReactNode } from "react";
import "./core.css";

type Layout = {
  title: string;
  primary: string;
  settings: boolean;
  children: ReactNode;
  actions?: ReactNode;
  brandAction?: ReactNode;
  footer?: ReactNode;
  banner?: ReactNode;
  bodyClass?: string;
  disabled?: boolean;
  onNavigate?: (settings: boolean) => void;
};

export function Shell({ title, primary, settings, children, actions, brandAction, footer, banner,
                        bodyClass = "", disabled = false, onNavigate }: Layout) {
  function item(isSettings: boolean) {
    const active = settings === isSettings;
    const props = {
      className: active ? "nav-item active" : "nav-item",
      "aria-current": active ? "page" as const : undefined,
    };
    const label = <>
      <img src={isSettings ? "/assets/icon-settings-nav.svg" : "/assets/icon-records-nav.svg"} alt="" width={24} height={24} />
      <span>{isSettings ? "Settings" : primary}</span>
    </>;
    return onNavigate
      ? <button {...props} type="button" disabled={!isSettings && disabled} onClick={() => onNavigate(isSettings)}>{label}</button>
      : <a {...props} href={isSettings ? "/settings" : "/"}>{label}</a>;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img src="/assets/datasift-logo.svg" alt="DataSift" className="brand-logo" />
          {brandAction}
        </div>
        <nav className="sidebar-nav-primary" aria-label="Primary">{item(false)}{item(true)}</nav>
        {footer}
      </aside>
      <div className="content">
        {banner}
        <header className="page-header"><h1>{title}</h1>{actions}</header>
        <div className={["page-body", settings && "page-body-settings", bodyClass].filter(Boolean).join(" ")}>
          {children}
        </div>
      </div>
    </div>
  );
}
