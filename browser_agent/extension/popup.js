const $ = (id) => document.getElementById(id);

function normalizeServer(v) {
  let s = String(v || "").trim().replace(/\/$/, "");
  if (/^ttps?:\/\//i.test(s)) s = "h" + s;            // pasted without the h
  if (s && !/^https?:\/\//i.test(s)) s = "http://" + s;
  return s;
}

chrome.storage.local.get(["server", "token"]).then((s) => {
  $("server").value = normalizeServer(s.server || "http://127.0.0.1:12393");
  $("token").value = s.token || "";
});

$("save").onclick = async () => {
  const server = normalizeServer($("server").value);
  $("server").value = server;                          // show the corrected URL
  await chrome.storage.local.set({ server, token: $("token").value.trim() });
  $("st").textContent = "已儲存，重新連接中…";
  chrome.runtime.sendMessage({ type: "reconnect" }, () => {
    setTimeout(() => {
      chrome.runtime.sendMessage({ type: "status" }, (r) => {
        if (r && r.connected) { $("st").textContent = "已連接 ✓"; }
        else { $("st").textContent = "未連接 — 檢查 server URL / token（F12 看 console）"; }
      });
    }, 900);
  });
};
