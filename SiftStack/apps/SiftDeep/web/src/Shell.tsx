import type { ReactNode } from "react";

export function Shell({
  title,
  active,
  children,
}: {
  title: string;
  active: "queue" | "settings";
  children: ReactNode;
}) {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img src="/assets/datasift-logo.svg" alt="DataSift" className="brand-logo" />
        </div>
        <nav className="sidebar-nav-primary" aria-label="Primary">
          <a className={active === "queue" ? "nav-item active" : "nav-item"} href="/" aria-current={active === "queue" ? "page" : undefined}>
            <img src="/assets/icon-records-nav.svg" alt="" width={24} height={24} />
            <span>Queue</span>
          </a>
          <a
            className={active === "settings" ? "nav-item active" : "nav-item"}
            href="/settings"
            aria-current={active === "settings" ? "page" : undefined}
          >
            <img src="/assets/icon-settings-nav.svg" alt="" width={24} height={24} />
            <span>Settings</span>
          </a>
        </nav>
      </aside>
      <div className="content">
        <header className="page-header">
          <h1>{title}</h1>
        </header>
        <div className={active === "settings" ? "page-body page-body-settings" : "page-body"}>{children}</div>
      </div>
    </div>
  );
}
