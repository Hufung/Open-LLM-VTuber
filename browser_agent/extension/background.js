// Mai Browser Operator — service worker.
// Connects to the Open-LLM-VTuber server's /browser-ws endpoint and executes
// CDP commands on the active tab. Runs on the user's real, signed-in Chrome.

const DEFAULT_SERVER = "http://127.0.0.1:12393";
let ws = null;
let token = "";
let tabId = null;
let attached = false;
let reconnectTimer = null;

async function loadSettings() {
  const s = await chrome.storage.local.get(["server", "token"]);
  token = s.token || "";
  return s.server || DEFAULT_SERVER;
}

function log(...a) { console.log("[Mai]", ...a); }

async function getActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs[0] || null;
}

async function ensureAttached(tab) {
  if (!tab) tab = await getActiveTab();
  if (!tab) throw new Error("no active tab");
  if (attached && tabId === tab.id) return tab;
  if (attached) {
    try { await chrome.debugger.detach({ tabId }); } catch (e) {}
    attached = false;
  }
  await chrome.debugger.attach({ tabId: tab.id }, "1.3");
  tabId = tab.id;
  attached = true;
  log("attached to tab", tab.id, tab.url);
  return tab;
}

async function cdp(method, params = {}) {
  const tab = await ensureAttached();
  return await chrome.debugger.sendCommand({ tabId: tab.id }, method, params);
}

/* ---------------- operations ---------------- */

async function shot() {
  const r = await cdp("Page.captureScreenshot", { format: "png" });
  return { type: "screenshot", data: r.data };   // base64 png
}

async function meta() {
  const tab = await ensureAttached();
  return {
    type: "tab",
    url: tab.url,
    title: tab.title,
    width: 1280, height: 720,
  };
}

async function mouseMove(x, y) {
  await cdp("Input.dispatchMouseEvent", {
    type: "mouseMoved", x, y, button: "none", buttons: 0, clickCount: 0
  });
  return { type: "ok", op: "move", x, y };
}

async function mouseClick(x, y, opts = {}) {
  await cdp("Input.dispatchMouseEvent", {
    type: "mouseMoved", x, y, button: "none", buttons: 0
  });
  await new Promise(r => setTimeout(r, 60));
  await cdp("Input.dispatchMouseEvent", {
    type: "mousePressed", x, y,
    button: opts.button || "left", buttons: 1, clickCount: opts.count || 1
  });
  await cdp("Input.dispatchMouseEvent", {
    type: "mouseReleased", x, y,
    button: opts.button || "left", buttons: 0, clickCount: opts.count || 1
  });
  return { type: "ok", op: "click", x, y };
}

async function typeText(text) {
  for (const ch of String(text)) {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", text: ch });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", text: ch });
  }
  return { type: "ok", op: "type" };
}

async function keyPress(key) {
  const map = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, ArrowDown: 40, ArrowUp: 38 };
  const vk = map[key] || 0;
  await cdp("Input.dispatchKeyEvent", {
    type: "rawKeyDown", windowsVirtualKeyCode: vk, key
  });
  await cdp("Input.dispatchKeyEvent", {
    type: "keyUp", windowsVirtualKeyCode: vk, key
  });
  return { type: "ok", op: "key", key };
}

async function scroll(dy) {
  await cdp("Input.dispatchMouseEvent", {
    type: "mouseWheel", x: 640, y: 360, deltaX: 0, deltaY: dy
  });
  return { type: "ok", op: "scroll" };
}

async function navigate(url) {
  const tab = await ensureAttached();
  await chrome.tabs.update(tab.id, { url });
  return { type: "ok", op: "navigate", url };
}

async function domText() {
  // grab visible text through the debugger ✔
  const r = await cdp("Runtime.evaluate", {
    expression: "document.body ? document.body.innerText.slice(0, 8000) : ''",
    returnByValue: true,
  });
  return { type: "text", text: (r.result && r.result.value) || "" };
}

const OPS = { shot, meta, mouseMove, mouseClick, typeText, keyPress, scroll, navigate, domText };

/* ---------------- websocket ---------------- */

async function connect() {
  const server = await loadSettings();
  // tolerate a missing leading "h" (users paste "ttps://…" from chat)
  let clean = String(server || "").trim().replace(/\/$/, "");
  if (/^ttps?:\/\//i.test(clean)) clean = "h" + clean;
  if (clean && !/^https?:\/\//i.test(clean)) clean = "http://" + clean;

  const base = clean.replace(/^http/, "ws").replace(/\/$/, "");
  // Token goes in Sec-WebSocket-Protocol, not the URL — so it never shows up
  // in proxy/tunnel access logs (cloudflared logs the full dest URL).
  const url = `${base}/browser-ws`;
  log("connecting to", url, "(token in subprotocol)");
  try {
    ws = new WebSocket(url, token || undefined);
  } catch (e) {
    log("ws new failed", e);
    scheduleReconnect();
    return;
  }
  ws.onopen = () => log("ws connected", url);
  ws.onmessage = async (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    const { id, op, args } = msg;
    if (!id || !op) return;
    try {
      const fn = OPS[op];
      if (!fn) throw new Error("unknown op " + op);
      const res = await fn(...(args || []));
      ws.send(JSON.stringify({ id, ok: true, result: res }));
    } catch (e) {
      ws.send(JSON.stringify({ id, ok: false, error: String(e) }));
    }
  };
  ws.onclose = () => { log("ws closed"); scheduleReconnect(); };
  ws.onerror = () => { log("ws error"); };
}

function scheduleReconnect() {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(async () => {
    reconnectTimer = null;
    const server = await loadSettings();
    if (server && token) connect();
  }, 3000);
}

chrome.debugger.onDetach.addListener((src) => {
  if (src.tabId === tabId) { attached = false; tabId = null; }
});

chrome.runtime.onMessage.addListener((m, _s, send) => {
  if (m && m.type === "reconnect") {
    loadSettings().then(() => { if (ws) try { ws.close(); } catch {} connect(); send({ ok: true }); });
    return true;
  }
  if (m && m.type === "status") {
    send({ ok: true, connected: ws && ws.readyState === 1, attached, tabId });
    return true;
  }
});

connect();
