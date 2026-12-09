const PHONE =
  /(?<!\d)(?:\+?1[\s.-]*)?(?:\(\d{3}\)|\d{3})[\s.-]*\d{3}[\s.-]*\d{4}(?!\d)/g;

function digits(value) {
  return String(value || "").replace(/\D/g, "");
}

function recordUuid() {
  const match = location.pathname.match(
    /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i,
  );
  return match ? match[0] : "";
}

function blocked(node) {
  const el = node.parentElement;
  if (!el) return true;
  let parent = el;
  while (parent) {
    const name = parent.nodeName;
    if (
      name === "INPUT" ||
      name === "TEXTAREA" ||
      name === "SELECT" ||
      name === "BUTTON" ||
      name === "SCRIPT" ||
      name === "STYLE" ||
      name === "NOSCRIPT"
    ) {
      return true;
    }
    if (parent.getAttribute && parent.getAttribute("data-softphone")) return true;
    if (parent.isContentEditable) return true;
    parent = parent.parentElement;
  }
  return false;
}

function already(node, number) {
  const next = node.nextElementSibling;
  return Boolean(
    next &&
      next.getAttribute("data-softphone") === "call" &&
      next.getAttribute("data-number") === number,
  );
}

function makeButton(number) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Call";
  button.setAttribute("data-softphone", "call");
  button.setAttribute("data-number", number);
  button.style.cssText = [
    "margin:0 0 0 6px",
    "padding:1px 8px",
    "font:600 11px/16px system-ui,sans-serif",
    "border:1px solid #1d4ed8",
    "background:#1d4ed8",
    "color:#fff",
    "border-radius:999px",
    "cursor:pointer",
    "vertical-align:baseline",
  ].join(";");
  button.addEventListener("mousedown", (event) => {
    event.preventDefault();
    event.stopPropagation();
  });
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    chrome.runtime.sendMessage(
      { type: "dial", number, recordUuid: recordUuid() },
      (res) => {
        const failed = chrome.runtime.lastError || !res || !res.ok;
        if (!failed) return;
        const message =
          (res && res.error) ||
          (chrome.runtime.lastError && chrome.runtime.lastError.message) ||
          "Could not open SiftPhone.";
        showError(message);
      },
    );
  });
  return button;
}

function decorate(node) {
  if (node.nodeType !== Node.TEXT_NODE || blocked(node)) return;
  const text = node.nodeValue || "";
  PHONE.lastIndex = 0;
  const matches = [...text.matchAll(PHONE)];
  if (!matches.length) return;
  if (matches.length === 1 && already(node, digits(matches[0][0]))) return;
  const parent = node.parentNode;
  if (!parent) return;
  const frag = document.createDocumentFragment();
  let cursor = 0;
  matches.forEach((match) => {
    const start = match.index || 0;
    const raw = match[0];
    const number = digits(raw);
    if (number.length < 10) return;
    frag.append(text.slice(cursor, start));
    const phoneText = document.createTextNode(raw);
    frag.append(phoneText);
    frag.append(makeButton(number));
    cursor = start + raw.length;
  });
  if (!cursor) return;
  frag.append(text.slice(cursor));
  parent.replaceChild(frag, node);
}

let scanning = false;
function scan(root) {
  if (!root || scanning) return;
  scanning = true;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach(decorate);
  scanning = false;
}

let barHost = null;
let hideTimer = 0;
function showError(message) {
  if (!barHost) {
    barHost = document.createElement("div");
    barHost.setAttribute("data-softphone", "bar");
    barHost.style.cssText = "position:fixed;z-index:2147483647;right:16px;bottom:16px;";
    const shadow = barHost.attachShadow({ mode: "open" });
    shadow.innerHTML =
      "<style>p{margin:0;font:13px/1.4 system-ui,sans-serif;background:#0f172a;color:#fff;border-radius:12px;padding:12px 14px;max-width:320px;box-shadow:0 10px 30px rgba(0,0,0,.28)}</style><p></p>";
    document.documentElement.appendChild(barHost);
  }
  const line = barHost.shadowRoot.querySelector("p");
  line.textContent = message;
  barHost.hidden = false;
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => {
    if (barHost) barHost.hidden = true;
  }, 4000);
}

let timer = 0;
const observer = new MutationObserver(() => {
  clearTimeout(timer);
  timer = setTimeout(() => scan(document.body), 250);
});

function start() {
  scan(document.body);
  observer.observe(document.documentElement, {
    childList: true,
    subtree: true,
    characterData: true,
  });
}

if (document.body) start();
else document.addEventListener("DOMContentLoaded", start);
