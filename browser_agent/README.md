# Mai Browser Operator — 安裝

讓櫻島麻衣操控你的 Chrome：讀屏幕、移動游標、點擊、打字、滾動、開網址。

## 架構

```
你的 Chrome（你已登入的真實 browser）
   └─ 擴充功能 extension/  (chrome.debugger = CDP)
         │  WebSocket: /browser-ws?token=<vtuber-auth>
         ▼
   Open-LLM-VTuber server (127.0.0.1:12393)
         │  HTTP: /api/browser/do   (Basic auth)
         ▼
   mai-browser MCP server (browser_agent/browser_mcp_server.py)
         └─ 9 個 tools → 麻衣的 LLM 可以呼叫
```

因為擴充在你的 Chrome 裡用 `chrome.debugger`，所以它可以看見你自己登入的頁面（server 本身看不到的）。

## 1. 安裝擴充

1. Chrome 打開 `chrome://extensions`
2. 右上角 **開發者模式** 打開
3. **載入未打包擴充** → 選 `/root/Open-LLM-VTuber/browser_agent/extension`（或者解壓 `mai-browser-extension.zip` 的 `extension/` 資料夾）
4. 點擴充圖示 → 填 **Server URL** 和 **Token**
   - Server URL：`http://127.0.0.1:12393`（如果 server 在你的 Android 上，用你手機的 LAN IP / tunnel URL，例如 `https://xxxx.trycloudflare.com`）
   - Token：即 `/root/Open-LLM-VTuber/.vtuber-auth` 的內容
5. 點「儲存並連接」→ 見「已連接 ✓」

`chrome.google.com` 會首次問你「這擴充要 debug your browser」→ **允許**（這是 chrome.debugger 權限，正常）。

## 2. 確認 server 端

```bash
curl -u "mai:$(cat /root/Open-LLM-VTuber/.vtuber-auth)" \
     http://127.0.0.1:12393/api/browser/status
# → {"connected":true}
```

## 3. 用

直接對麻衣講：
- 「幫我睇下我個畫面而家有咩」
- 「幫我點 (520,300)」
- 「幫我打『hello』然後 Enter」
- 「幫我 scroll 落少少」
- 「幫我打開 google.com 搜 XXX」

麻衣的 LLM 會自己決定用邊個 tool。

## 4. 9 個 tools

| tool | 作用 |
|---|---|
| `browser_screenshot` | 截圖（base64 PNG），讓麻衣「看」你的畫面 |
| `browser_text` | 讀頁面可見文字（比圖片省 token） |
| `browser_move(x,y)` | 移動游標到 (x,y) |
| `browser_click(x,y)` | 在 (x,y) 點擊（left/right/middle, count） |
| `browser_type(text)` | 在聚焦的輸入框打字 |
| `browser_key(key)` | 按鍵（Enter/Tab/Escape/Backspace/箭頭） |
| `browser_scroll(delta_y)` | 滾動頁面 |
| `browser_navigate(url)` | 在 active tab 開新網址 |
| `browser_status` | 擴充有無連上 |

## 5. 安全

- `/browser-ws` 與 `/api/browser/*` 都受既有 **Basic auth / token** 保護（同 VTuber 同一組密碼）
- 擴充只能連你填的 server URL
- 截圖經 server relay，**不落地**（回應後即丟）
- 要停：在 `chrome://extensions` 關掉擴充，或在 server 移除 `mai-browser` from `mcp_enabled_servers`

## 6. 原理（為何用 chrome.debugger）

Chrome 擴充普通 API **做不到**移動 OS 游標或注入輸入。只有 `chrome.debugger`（CDP）有：
- `Input.dispatchMouseEvent`（mouseMoved/mousePressed/mouseReleased）→ 真移動、真點擊
- `Page.captureScreenshot` → 截圖
- `Input.dispatchKeyEvent` → 打字

這正是 Claude for Chrome 用的同一個機制。

## 7. 自主決策（麻衣自己決定）

`conf.yaml` 的 `persona_prompt` 已加一行說明她有 mai-browser 工具、可以幫用戶點擊/看屏幕。
`mcp_servers.json` 已加 `mai-browser` server；`mcp_enabled_servers` 已包含它。

## 令她真正「看到」畫面（2026-12-22）

原本 `browser_screenshot` 返 `data:image/png;base64,...` 字串 → LLM 只見到一堆 base64，
等於睇唔到。三處改動令張圖變成真．image：

1. `browser_mcp_server.py`：`browser_screenshot` 改返 MCP `ImageContent`
   (`type="image"`, `data=<b64>`, `mimeType="image/png"`)。
2. `tool_executor.py` `run_single_tool` 之後，OpenAI 模式有 image items →
   組 `[{type:text},{type:image_url,image_url:{url:data:...}}]` 俾
   `format_tool_result`（之前一律降級成 `status_content` 純文字）。
3. `tool_executor.py` `format_tool_result` OpenAI 分支接受 list（multipart）。

`conf.yaml` persona 亦加咗流程指示：唔確定畫面就 `browser_screenshot` →
睇到再 `browser_move` + `browser_click` → 完咗用一句日文講。

**實測**（fake extension 回張 mai avatar 圖）：
- MCP call_tool → `content types: ['image']`, mime `image/png`, 106452 bytes ✓
- 跟麻衣講「畫面上面有咩？」→ 佢回「畫面裡只有一個穿著制服的女孩……這該不會是我吧？」
  （即係佢真係認到張圖係自己）✓

**限制**：`Page.captureScreenshot` 只截**當前 tab**，唔係成個桌面。
想連其他視窗都要，要另加 OS-level screen capture（例如用 nokvnc/PIL 截 X/Wayland）。
