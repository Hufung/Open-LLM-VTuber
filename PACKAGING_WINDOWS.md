# 打包成 exe（Windows）

## 現實：這台機做唔到

這台主機是 **Linux ARM (aarch64)**，冇 wine，冇 Windows。**PyInstaller 不能 cross-compile** —— 佢必須在 Windows 上跑。所以 exe 要在你部 Windows 機（或者 GitHub Actions 的 windows runner）上 build。

*（試過：`wine` 搵唔到；`go`/`rust` 都冇裝，所以連「寫個 native loader」這條路都行唔通。）*

## 你部 Windows 機：一個 .bat 就搞掂（唔使 exe）

最簡單：複製整個資料夾過去，雙擊 `launcher_windows.bat`。

**會自動做：**
1. 搵 Python（有 `py` 用 `py -3`，否則 `python`）
2. 第一次跑：建立 `.venv` + `pip install -r requirements.txt` + `pillow pyautogui`
3. 讀 `.game-llm.env`（TypeSafe / OpenRouter keys）
4. 啟動 server → 開 `http://localhost:12393`

**然後用 Chrome 開** `http://localhost:12393/?token=<token>`
（token 在 `.vtuber-auth`，或者睇 server 啟動時印出嚟嗰行）

## 真係要 exe（PyInstaller）

在 Windows 上，於 project 根目錄：

```bat
pip install pyinstaller
pyinstaller mai_vtuber.spec
```

出 `dist\MaiVTuber\MaiVTuber.exe` 連 data 資料夾一齊分發。

**spec 已寫好**（`mai_vtuber.spec`），已經包：
- `run_server.py` 做 entry
- `frontend/ live2d-models/ avatars/ backgrounds/ web_tool/ prompts/ browser_agent/`
- hidden imports: uvicorn / src.open_llm_vtuber / mcp / sherpa_onnx / numpy
- **`models/` 唔包**（ASR 1.1GB；第一次啟動會自己下載）

> 注意：exe 係 **server**，唔係 native 窗口。Live2D 係瀏覽器跑嘅，
> 所以 exe 一開，你要喺 Chrome 開 `http://localhost:12393` 先見到麻衣。

## 讀屏 + 控制：exe 點做

兩個 MCP server 一齊上：

| server | 工具 | 範圍 |
|---|---|---|
| `mai-browser` | `browser_screenshot` / `move` / `click` / `type` / `key` / `scroll` / `navigate` / `text` / `status` | **Chrome 單一個 tab**（靠 Chrome 擴充 + CDP） |
| `mai-desktop` | `desktop_screenshot` / `size` / `move` / `click` / `type` / `key` / `drag` / `scroll` / `windows` | **成個桌面**（PIL.ImageGrab + pyautogui） |

`mai-desktop` 就係 exe「睇到成個畫面 + 控制成部電腦」嗰一層。Windows 上用
`ImageGrab.grab()` 截全屏、`pyautogui` 做 mouse/keyboard。

**已在 conf.yaml `mcp_enabled_servers` 開咗**：
```yaml
mcp_enabled_servers: ["time", "ddg-search", "mai-browser", "mai-desktop"]
```

**已實測（本機）**：4 個 MCP server 全部載入，`mai-desktop` 9 tools 列出，
4 個 server 共 24 個 tools，0 errors。實際截屏要 Windows/X11（本機冇真 X server）。

## 依賴

```
pillow==12.3.0     # 已裝（venv）
pyautogui          # Windows 上用，launcher 會自動裝
```
