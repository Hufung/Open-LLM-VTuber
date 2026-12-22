# Mai AI VTuber — 已建好的 stack（2026-12-21）

## 狀態：跑通

| 元件 | 設定 | 狀態 |
|---|---|---|
| 引擎 | Open-LLM-VTuber v1.2.1（`/root/Open-LLM-VTuber`） | ✅ 跑喺 localhost:12393 |
| Live2D | `live2d-models/mai/`（Cubism 3，6 表情 / 5 動作） | ✅ set-model-and-conf name=mai |
| LLM | `openai_compatible_llm` → `https://yuanyuaicloud.cn/v1`，model `deepseek-v4.1-flash`，key = `HERMES_CUSTOM_YUANYUAICLOUD_CN_API_KEY`（從 `/root/.hermes/.env` 讀） | ✅ 實測回覆正常（**日文**） |
| TTS | `openai_tts` → `http://127.0.0.1:8080/v1`，model `irodori-tts-v5-mf`，voice `mai`（= `mai-clip-clean.voice.gguf`） | ✅ 實測 2.16s WAV 出到 |
| 字幕 | `translator_config.translate_provider = 'deepseek_zh'`（自寫：只翻 display_text ja→zh） | ✅ 實測中文逐句字幕 |
| ASR | `sherpa_onnx_asr`（SenseVoiceSmall zh/en/ja/ko/yue，999MB 已下載） | ✅ 已載入 |
| 角色 | 櫻島麻衣 persona prompt（**用日文說話**，中文字幕自動翻） | ✅ |

## Japanese voice + Chinese subtitles（2026-12-21 加）

要求：麻衣講日文，畫面上中文字幕。

做法（自寫 translator，因為內建 deeplx/tencent 係反方向：翻 tts_text）:
1. `src/open_llm_vtuber/translate/deepseek_zh.py` — 新 translator（**async** `atranslate`）
2. `translate_factory.py` — 加 `deepseek_zh` provider
3. `config_manager/tts_preprocessor.py` — 加 `DeepSeekZhConfig` + Literal 值
4. `conversations/conversation_utils.py` — `handle_sentence_output`：當 translator 係
   `DeepSeekZhTranslate` 時翻 **display_text**（書面語字幕），`tts_text` 保留日文
5. `conf.yaml`：`translate_provider: 'deepseek_zh'` + `deepseek_zh:` base_url/api_key/model
6. `persona_prompt`：改成「必須用日文說話」

**實測（2026-12-21 06:36）**:
- TTS 收到：`なに、その顔。` / `覚えておきなさい。` / `あなたバカ。` / `仕事の話なら任せて。` ← 日文 ✅
- WebSocket `display_text`：`剛才不是才說過嗎……真是的。` / `我是櫻島麻衣。` / `你旁邊的人。` / `給我記好了，你才是最重要的。` ← 繁體中文 ✅

> 踩過的坑：`httpx.post` 同步呼叫喺 asyncio loop 內會 block 整個 loop（load avg 12 時
> timeout 30s → 字幕 fallback 變日文）。已改 async。另外 `conversation_utils.py` 的
> `translate_engine.translate(...)` 是 sync，必須用 `await translate_engine.atranslate(...)`。

## STT（語音輸入）— 2026-12-21 加

- **引擎**：`sherpa_onnx_asr` / **SenseVoiceSmall**（`models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17`, int8 onnx）
  - 支援 zh / en / ja / ko / **yue（粵語）**，自動判斷語言
  - 實測（官方 test_wavs）：yue 0.4s、en 0.7s、ja 1.0s、zh 0.5s、ko 0.6s，**全部正確**
  - 例：`yue.wav` → `呢幾個字都表達唔到我想講嘅意思。`
- **粵語 → 繁體輸出**：SenseVoice 對中文／粵語出**簡體**，已加轉換
  - `src/open_llm_vtuber/asr/sherpa_onnx_asr.py` → `transcribe_np()` 尾加 `_to_traditional()`
  - 用 `zhconv`（`uv pip install zhconv`, 1.4.3）轉 `zh-hk`
  - 含假名（日文）就 skip，避免誤改日語漢字
  - 實測：`呢几个字都表达唔到我想讲嘅意思。` → `呢幾個字都表達唔到我想講嘅意思。`
- **協議**：`mic-audio-data`（`{"type":"mic-audio-data","audio":[float...]}`，16kHz float32 陣列）
  → `{"type":"mic-audio-end"}` 觸發
  → `full-text Thinking...` → `audio`（display_text 中文）→ `backend-synth-complete`
- **修了一個 LLM bug**：`openai_compatible_llm.py` 在 `chunk.choices == []`（keepalive chunk）時
  `IndexError: list index out of range`，會令整個 turn 死掉（yuanyuaicloud.cn 有送這種 chunk）。
  加了 `choices = getattr(chunk,"choices",None) or []` 早退。
- **實測完整鏈路（經 tunnel, mic-audio-data）**：粵語 wav → ASR 繁體 —→ LLM —→ 日文 TTS + 中文字幕 ✅
  （User input 記錄：`呢幾個字都表達唔到…`）

## 跑起兩個 service

```sh
# 1) TTS（irodori-cpu，127.0.0.1:8080）
/root/.local/bin/irodori-cpu serve irodori-tts-v5-mf \
  --add-voice mai=/root/mai-clip-clean.voice.gguf \
  --threads 2 --precision int8

# 2) Open-LLM-VTuber（localhost:12393）
cd /root/Open-LLM-VTuber && uv run run_server.py
# 開 http://localhost:12393 （Chrome）
```

## 實測紀錄

- `curl /v1/audio/speech` voice=mai → 200，318KB wav，3.32s
- WebSocket `text-input` → `full-text Thinking...` → 4–5 段 `audio`（RIFF WAV）→ `backend-synth-complete`
- 最後一段 audio base64 decode → `wav,2.160000` 秒，207,404 bytes
- 日誌：`openai_tts.generate_audio: Successfully generated audio file via compatible endpoint`

## 改過咩

- `conf.yaml`：tts_model `edge_tts` → `openai_tts`；llm_provider → `openai_compatible_llm`
- `model_dict.json`：加 mai（emotionMap: neutral/joy/smile→0, sadness→1, anger→2, surprise→3, shy→4, sleepy→5）
- `live2d-models/mai/`：從你個 zip 解出嘅 18 個檔
- 裝咗：`uv sync`（torch 2.6）、`irodori-cpu 0.2.1`（arm64）、模型 `irodori-tts-v5-mf` Q8_0 1.65GB

## 已知問題 / 待做

- **edge-tts 403**：微軟封鎖咗呢個 IP 的 wss → 已改用 irodori-cpu（本來就是為 mai 聲音）
- **Irodori 是日語模型**：中文會有日語口音；英文帶日語口音。中文對話改用其他 TTS（或接受）
- 平板 4GB RAM：Open-LLM-VTuber 進程 ~740MB、irodori ~?；兩個一齊跑要留意
- 未做 VNC 桌面 / 桌寵模式
- 未接麥克風 ASR 實測（只載入了 model）
- 未做自動啟動（開機拉 irodori + olv）

## 2026-12-21 修：`/undefined/undefined.model3.json` 404

**症狀**：瀏覽器 console 見 `GET .../undefined/undefined.model3.json 404`，Live2D 模型唔顯示。

**成因**：server 送 `set-model-and-conf` 嘅 `model_info.url` 係相對路徑
（`/live2d-models/mai/mai.model3.json`）。前端 `parseModelUrl()` 用
`new URL(i)` —— 相對路徑會 throw → 回傳 `{baseUrl:"", modelDir:""}`
→ `if(Ct && kt)` 為 false → `updateModelConfig()` 永不執行 →
前端 `ModelDir` 空陣列 → `ModelDir[0]` = undefined →
`"undefined/undefined.model3.json"`。

**修法**：`websocket_handler.py` 加 `_model_info_absolute(model_info, websocket)`，
用 WS 嘅 `host` header + scheme 砌成絕對 URL 再送出去。

實測：
- localhost → `http://localhost:12393/live2d-models/mai/mai.model3.json`
- tunnel → `https://added-ratios-twin-streets.trycloudflare.com/live2d-models/mai/mai.model3.json`
- 該 URL 200；moc3 / physics3 / cdi3 / exp3 / texture 全部 200
