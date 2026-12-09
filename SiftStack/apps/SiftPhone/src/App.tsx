import { AuthGate } from "./components/AuthGate";
import { FocusMode } from "./components/FocusMode";
import { Records } from "./components/Records";
import { Settings } from "./components/Settings";
import { Shell } from "./components/Shell";
import { SoftPhone } from "./components/SoftPhone";
import { useStore } from "./state/store";

export default function App() {
  const { view } = useStore();
  const onSettings = view === "settings" || view === "connections";

  return (
    <AuthGate>
      <Shell>
        {onSettings ? <Settings /> : null}
        {view === "records" ? <Records /> : null}
        {view === "focus" ? <FocusMode /> : null}
      </Shell>
      {/* Outside the scroll pane so fixed positioning never fights page layout */}
      <SoftPhone />
    </AuthGate>
  );
}
