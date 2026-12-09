import { useState } from "react";

export function ChromeExtension() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/extension.zip");
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { error?: string } | null;
        throw new Error(body?.error || "Could not download the extension");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "siftphone-extension.zip";
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not download the extension");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settings-panel">
      <div className="settings-panel-intro">
        <h2>Chrome</h2>
        <p>
          Download the extension from this phone. After it is on Fly, each person
          signs in there and downloads it from this page. They do not need the
          code. Unzip it on their computer and load it in Chrome. DataSift gets a
          Call button. Clicking it brings this tab to the front and places the
          call. Hang up on this phone.
        </p>
      </div>
      <section className="settings-card">
        <ol className="chrome-steps">
          <li>Download the extension from this page and unzip it on your computer.</li>
          <li>
            In Chrome, open <span className="mono">chrome://extensions</span>.
          </li>
          <li>Turn on Developer mode.</li>
          <li>
            Load unpacked, and pick the unzipped folder that contains{" "}
            <span className="mono">manifest.json</span>.
          </li>
          <li>Stay signed in on this tab. A click on DataSift brings it forward and dials.</li>
        </ol>
        <button type="button" className="btn" disabled={busy} onClick={() => void download()}>
          {busy ? "Preparing…" : "Download extension"}
        </button>
        {error ? <div className="banner error">{error}</div> : null}
        <p className="muted">
          This is not in the Chrome Web Store. The microphone stays on this tab.
        </p>
      </section>
    </div>
  );
}
