function roundTrip(msg, timeoutMs) {
  return new Promise((resolve) => {
    const requestId = Math.random().toString(36).slice(2);
    const timer = setTimeout(() => {
      window.removeEventListener("message", onMsg);
      resolve({
        ok: false,
        pending: true,
        error: "Sign in on the SiftPhone tab and leave it open.",
      });
    }, timeoutMs);
    function onMsg(ev) {
      if (ev.source !== window) return;
      const data = ev.data;
      if (!data || data.source !== "datasift-softphone-page" || data.requestId !== requestId) return;
      clearTimeout(timer);
      window.removeEventListener("message", onMsg);
      resolve({
        ok: Boolean(data.ok),
        pending: Boolean(data.pending),
        error: data.error || "",
        state: data.state || null,
      });
    }
    window.addEventListener("message", onMsg);
    window.postMessage(
      {
        source: "datasift-softphone-ext",
        type: msg.type,
        requestId,
        number: msg.number || "",
        recordUuid: msg.recordUuid || "",
      },
      location.origin,
    );
  });
}

window.addEventListener("message", (ev) => {
  if (ev.source !== window) return;
  const data = ev.data;
  if (!data || data.source !== "datasift-softphone-page" || data.type !== "state") return;
  chrome.runtime.sendMessage({ type: "state", state: data.state });
});

function isPhonePage() {
  return isReady() || Boolean(document.querySelector('meta[name="datasift-softphone"]'));
}

function isReady() {
  return document.documentElement.dataset.datasiftSoftphone === "1";
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === "ping") {
    sendResponse({ ok: isPhonePage(), ready: isReady() });
    return;
  }
  if (msg.type !== "dial" && msg.type !== "hangup") return;
  if (!isPhonePage()) {
    sendResponse({ ok: false, skip: true });
    return;
  }
  if (!isReady()) {
    sendResponse({
      ok: false,
      pending: true,
      error: "Sign in on the SiftPhone tab. It is open.",
    });
    return;
  }
  const wait = msg.type === "dial" ? 1200 : 800;
  void roundTrip(msg, wait).then(sendResponse);
  return true;
});
