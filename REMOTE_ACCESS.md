# 遠端訪問 + 安全（2026-12-21）

## 公開網址（Cloudflare quick tunnel）

```
https://added-ratios-twin-streets.trycloudflare.com/?token=<密碼>
```

- 密碼在 `/root/Open-LLM-VTuber/.vtuber-auth`（chmod 600，不要外傳）
- **quick tunnel URL 在 tunnel process 重啟／reboot 後會變**，要重新開 tunnel 並取新 hostname
- 手機：直接用 Chrome 開上面 URL（帶 `?token=`）即可，會自動設 cookie 再跳轉

## 安全設計（已實測）

改動：
1. `src/open_llm_vtuber/auth_middleware.py`（新）— **raw ASGI** Basic Auth middleware
   - 同時管 HTTP 同 WebSocket（**Starlette 的 BaseHTTPMiddleware 會跳過 WebSocket scope**，所以必須用 raw ASGI，否則 ws 直接繞過）
   - 認證方式：HTTP Basic（Authorization header）**或** `?token=<密碼>` query **或** cookie
   - `?token=` 登入成功 → 307 redirect（保留 `?token=`）+ 設 `vtuber_auth` cookie（HttpOnly / SameSite=Lax / https 時 Secure）
   - cookie 值 = `sha256("vtuber-cookie:" + 密碼)`，**不是**密碼本身
   - `/healthz` 免認證（只回 `{"status":"ok"}`）
   - 失敗：HTTP 401 + `WWW-Authenticate: Basic`；WS 直接 `websocket.close(1008)`
2. `src/open_llm_vtuber/server.py`
   - 掛 `BasicAuthMiddleware`
   - CORS `allow_credentials` 改 `False`（原本 `["*"]` + `allow_credentials=True` 係反模式）
   - 新增 `/healthz`
3. `frontend/assets/main-nu7uwxNJ.js`（改；原檔備份 `.bak-orig`）
   - `DEFAULT_BASE_URL` / `DEFAULT_WS_URL` 由 `location.origin` / `location.search` 推導
   - 手機透過 tunnel 開 → 自動用 `wss://<host>/client-ws?token=<...>`
4. `src/open_llm_vtuber/service_context.py`
   - `logger.debug(... character_config)` 會把 LLM/translator API key 打進 `logs/debug_*.log`
     → 已加 regex 遮罩（api_key / llm_api_key / secret_key / secret_id / password）
5. 檔案權限：`conf.yaml`、`conf.yaml.backup`、`.vtuber-auth`、`logs/*.log` 全部 `chmod 600`
6. 已洗走舊 log / backup 內的 API key 明文（`***REDACTED***`）

## 實測結果

```
無認證： /            → 401
無認證： /healthz     → 200
無認證： /assets/*    → 401
無認證： /live2d-models/... → 401
無認證： /cache/      → 401
錯 token              → 401
?token=<pw>           → 307 設 cookie，跟隨後 200
有 cookie             → JS/model 200
WS 無 token           → 403（connection rejected）
WS 有 token（wss）    → 連上，完整對話可用
```
- 經 tunnel 的完整對話：日文語音 + 中文字幕（4 段字幕：早安／……你，有好好睡嗎？／你眼下有點累呢。／別太勉強自己啦。）
- key 洩漏掃描：`/conf.yaml`、`/../conf.yaml`、`/.vtuber-auth`、`/vtuber-auth`、`/logs/`、
  `/config_templates/conf.default.yaml` 全部 404；served JS 內無 key；log 無 key

## 缺口 / 注意

- **quick tunnel 會變 URL**；想固定域要 Cloudflare named tunnel（要 account + DNS）
- quick tunnel 的月流量限制以外，混着 `trycloudflare.com` 域名會被一些網絡 filter 擋（手機門戶可試 Chrome）
- 如果 token 洩漏：改 `.vtuber-auth` 內容再重啟 server（舊 cookie 即刻失效，因為 cookie 係由密碼 hash 出嚟）
- irodori TTS（8080）**只在 127.0.0.1**，無暴露，good
- ASR / 麥克風：手機要 HTTPS — tunnel 係 https，OK
- cloudflared 目前係背景 process（pid 互相關），reboot 後要重開；想自動就放入 service.d

## 安全加固（2026-12-21 第二次 pass）

已修 6 項：

| # | 問題 | 修法 | 實測 |
|---|---|---|---|
| 1 | **token 明文入 log**（`GET /?token=xxx` 寫進 /tmp/olv.log） | `run_server.py` 加 `install_token_scrubber()`，uvicorn access/error logger 加 logging.Filter，把 token 替 `***` | log 現為 `GET /?token=***`；`grep -c $PW` = 0 |
| 2 | **無 rate limit**（可無限試密碼） | `auth_middleware` 加滑動窗：15 次失敗/5 分鐘 → lock 10 分鐘 → 429 + Retry-After（WS → close 1013） | 16 次 bad → 429；**正確密碼仍 307**（好人不會被鎖死） |
| 3 | **無安全 header** | 每個 response 注入 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Permissions-Policy`、`Cache-Control: no-store` | 本地＋tunnel 都見到 |
| 4 | **CORS wildcard**（`allow_origins=["*"]`、StaticFiles 硬寫 `ACAO:*`） | `allow_origins=[]`；`CORSStaticFiles` 改同源 only（反射 Origin 僅當 `origin.endswith("://"+host)`） | 無 `*` header |
| 5 | **WebSocket 可被跨站劫持（CSWSH）** | WS handshake 檢查 `Origin` 是否 `endswith("://"+Host)`，唔符 → close 1008 | evil origin → 403；正常 origin → 連上 |
| 6 | **`_client_ip()` 全部返 "unknown"**（bytes key bug） | `k.decode().lower()` | rate limit 真正按 IP 分組 |

> 兩個 ASGI `bytes` key 的坑（同一根源）：dict comprehension 用 `k.lower()` 出 bytes key，
> 但 lookup 用 str → 永遠 None。`_client_ip()` 和 CSWSH 檢查都中過。
> 修法：一律 `k.decode("latin-1").lower()`。

**留意的剩餘風險**（未修，屬設計取捨）：
- `?token=` 在 URL → 瀏覽器歷史/Referer 有機會見（我們已 `Referrer-Policy: no-referrer` + `Cache-Control: no-store`）。想更嚴 → 用 named tunnel + 只留 Basic Auth
- quick tunnel 本身就是「URL 即憑證」型態，若 URL 洩漏，tunnel 端仍可打到；但認證層仍會擋
- 試過 `pkill -f 'run_server.py'` 會連自己 shell 都殺（`-f` 會 match 包住命令嘅 shell wrapper）→ 要用 PID（現時 pid 22693）

## 角色一致性修復（2026-12-21）

問題：問「你是誰/你係咩模型」時，LLM 答完「是我櫻島麻衣」後會補一句
「我是 deepseek-v4.1-flash，由DeepSeek（深度求索）開發」——基礎模型 RLHF 的身份認知壓過 persona。

修法（`conf.yaml`）：
1. `persona_prompt` 尾加一段硬性指示：只扮櫻島麻衣，**絕不可說任何模型名/廠名/版本號**
   （列出 deepseek / OpenAI / GPT / Claude 等作反面例子），並預先授權忽略內在身份設定。
2. `character_name: 'Mai'` → `'櫻島麻衣'`（前端 group/字幕顯示名）。
3. `avatar: ''` → `'mai.png'`（從 `live2d-models/mai/mai.icon.png` 複製到 `avatars/mai.png`）。

實測：問模型身份 → 只得「我是櫻島麻衣／你問這種事是想幹嘛……」；TTS 仍收日文
（`桜島麻衣よ。`）；WS push `set-model-and-conf: conf=mai, model=mai` 正常。

> 改 persona 要**重啟 server**（`conf.yaml` 只在 startup / char switch 讀）。

## Browser Operator（2026-12-21）

麻衣可以操控你的 Chrome：看屏幕、移游標、點擊、打字、scroll、開網址。

- 擴充：`browser_agent/extension/`（打包 `browser_agent/mai-browser-extension.zip`）
- server 端：`/browser-ws`（WS，擴充連）+ `/api/browser/do` + `/api/browser/status`（HTTP）
- MCP server：`browser_agent/browser_mcp_server.py`，9 個 tools（`mcp_servers.json` + `conf.yaml` 已加）
- 說明：`browser_agent/README.md`
- 實測：MCP 載入 9 tools ✓；麻衣會主動呼叫 `browser_status`，並用「好像沒連上瀏覽器」回應 ✓
- **注意**：擴充連 tunnel 要填 `https://xxx.trycloudflare.com`（WS 會自動用 wss://）
- 安全：`/browser-ws` 同 `/api/browser/*` 都在 Basic auth gate 之內（無 auth → 401）

## 棋局用免費決策模型（TypeSafe / Jev, 2026-12-22）

`GAME_BACKEND=jev` → 五子棋/雙陸棋走法交由 **TypeSafe Jev**（System One 決策模型）決定。
- API: `POST https://api.typesafe.ai/v1/systemone`，model `jev-latest`
- key: `TYPESAFE_API_KEY`（`.game-llm.env` 內，chmod 600）
- 實作: `src/open_llm_vtuber/game_engine_jev.py`
  - 五子棋：state = 棋盤文字；question = choice，criteria = 候選格 `"(r,c)"`
  - 雙陸棋：state = points/bar/dice；criteria = 合法走法 `"a->b"`
  - 全部非法/失敗 → fallback 回 LLM（`game_engine.py`）
- 實測：gomo (7,7) → Jev 回 (7,6)；backgammon 回 23->17（合法）；連下 4 步皆合法
- Jev 係 **決策模型**，答 choice 唔會講嘢 → `say` 為空，字幕要靠 `game_say` 另叫 LLM
