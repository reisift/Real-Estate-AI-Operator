import { useStore } from "../state/store";
import { useTeam } from "../state/team";
import type { SettingsTab } from "../types";
import { ChromeExtension } from "./ChromeExtension";
import { Connections } from "./Connections";
import { DispositionSettings } from "./DispositionSettings";
import { FocusModeSettings } from "./FocusModeSettings";
import { MessagingSettings } from "./MessagingSettings";
import { NumberSettings } from "./NumberSettings";
import { ProfileSettings } from "./ProfileSettings";
import { UsersSettings } from "./UsersSettings";

const TABS: { id: SettingsTab; label: string; admin?: boolean }[] = [
  { id: "connections", label: "Connections" },
  { id: "profile", label: "Profile" },
  { id: "numbers", label: "Numbers", admin: true },
  { id: "users", label: "Users", admin: true },
  { id: "focus", label: "Focus mode" },
  { id: "messaging", label: "Messaging" },
  { id: "dispositions", label: "Dispositions" },
  { id: "chrome", label: "Chrome" },
];

export function Settings() {
  const { settingsTab, setSettingsTab } = useStore();
  const { config, profile } = useTeam();
  const admin = !config.configured || profile.role === "admin";
  const tabs = TABS.filter((tab) => admin || !tab.admin);

  return (
    <div className="settings-page">
      {/* Same pattern as DataSift Settings: underline tabs, content stays left. */}
      <nav className="settings-tabs" role="tablist" aria-label="Settings sections">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={settingsTab === tab.id}
            className={`settings-tab ${settingsTab === tab.id ? "active" : ""}`}
            onClick={() => setSettingsTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      <div className="settings-tab-panel" role="tabpanel">
        {settingsTab === "connections" ? <Connections /> : null}
        {settingsTab === "profile" ? <ProfileSettings /> : null}
        {settingsTab === "numbers" && admin ? <NumberSettings /> : null}
        {settingsTab === "users" && admin ? <UsersSettings /> : null}
        {settingsTab === "focus" ? <FocusModeSettings /> : null}
        {settingsTab === "messaging" ? <MessagingSettings /> : null}
        {settingsTab === "dispositions" ? <DispositionSettings /> : null}
        {settingsTab === "chrome" ? <ChromeExtension /> : null}
      </div>
    </div>
  );
}
