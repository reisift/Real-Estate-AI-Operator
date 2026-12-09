import { useEffect, useState, type ReactNode } from "react";
import { loadBlurPii, saveBlurPii } from "../lib/storage";
import { useStore } from "../state/store";
import { useTeam } from "../state/team";

export function Shell({ children }: { children: ReactNode }) {
  const {
    view,
    setView,
    session,
    openDialpad,
    softphoneMode,
  } = useStore();
  const { config, signOut } = useTeam();
  const canBrowse = Boolean(
    session?.siftConnected || session?.demoMode || session?.readyForRecords,
  );
  const canDial = Boolean(
    session && (session.demoMode || session.twilioConnected),
  );
  const onSettings = view === "settings" || view === "connections";
  const onRecords = view === "records" || view === "focus";
  const [blurPii, setBlurPii] = useState(loadBlurPii);

  useEffect(() => {
    document.documentElement.classList.toggle("blur-pii", blurPii);
    saveBlurPii(blurPii);
    return () => document.documentElement.classList.remove("blur-pii");
  }, [blurPii]);
  const title =
    view === "focus" ? "Records · Focus" : onSettings ? "Settings" : "Records";

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img
            src="/assets/datasift-logo.svg"
            alt="DataSift"
            className="brand-logo"
          />
          <button
            type="button"
            className="sidebar-collapse"
            aria-label="Collapse sidebar"
            tabIndex={-1}
          >
            <img src="/assets/icon-collapse.svg" alt="" width={24} height={24} />
          </button>
        </div>

        <nav className="sidebar-nav-primary" aria-label="Primary">
          <NavItem
            icon="/assets/icon-records-nav.svg"
            label="Records"
            active={onRecords}
            disabled={!canBrowse}
            onClick={() => setView(view === "focus" ? "focus" : "records")}
          />
          <NavItem
            icon="/assets/icon-settings-nav.svg"
            label="Settings"
            active={onSettings}
            onClick={() => setView("settings")}
          />
        </nav>

        <div className="sidebar-footer">
          {config.configured ? (
            <button
              type="button"
              className="nav-item nav-item-muted"
              onClick={() => void signOut()}
            >
              <img src="/assets/icon-logout.svg" alt="" width={24} height={24} />
              <span>Log out</span>
            </button>
          ) : null}
        </div>
      </aside>

      <div className="content">
        <p className="temporary-banner">
          Temporary. SiftPhone is for dispositions until this phone is inside
          DataSift. Cheaper than renting a dialer. When it ships in the
          platform, you will not need this app. It runs on its own machine,
          apart from the AI employees. An agent may use it later. It is not
          part of the platform yet.
        </p>
        <header className="page-header">
          <h1>{title}</h1>
          <div className="header-actions">
            <div className="header-pii">
              <span>Blur PII</span>
              <button
                type="button"
                className={`sift-toggle ${blurPii ? "is-on" : ""}`}
                role="switch"
                aria-checked={blurPii}
                aria-label="Blur phone numbers, addresses, and names"
                title="Hide phone numbers, addresses, and names for a presentation"
                onClick={() => setBlurPii((on) => !on)}
              >
                <span className="sift-toggle-thumb" />
              </button>
            </div>
            {canDial ? (
              <button
                type="button"
                className={`btn btn-secondary header-dialpad ${softphoneMode === "dialpad" ? "is-active" : ""}`}
                onClick={() => openDialpad()}
              >
                SiftPhone
              </button>
            ) : null}
          </div>
        </header>
        <div
          className={[
            "page-body",
            onSettings ? "page-body-settings" : "",
            onRecords && view !== "focus" ? "page-body-records" : "",
            view === "focus" ? "page-body-focus" : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          {children}
        </div>
      </div>
    </div>
  );
}

function NavItem({
  icon,
  label,
  active,
  disabled,
  onClick,
}: {
  icon: string;
  label: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`nav-item ${active ? "active" : ""}`}
      disabled={disabled}
      onClick={onClick}
    >
      <img src={icon} alt="" width={24} height={24} />
      <span>{label}</span>
    </button>
  );
}
