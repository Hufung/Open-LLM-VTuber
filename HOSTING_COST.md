# 把 AI VTuber 搬去付費 server 的成本評估

量測日期：2026-12-21（本機 = Android ARM Cortex-A55，8 核 aarch64，5.8GB RAM）

## 1. 實際用量（量測出來的，不是估）

| 組件 | 記憶體 | 備註 |
|---|---|---|
| **irodori TTS**（Irodori-TTS-1.3B-MF-v5-Q8_0） | **714 MB** | 最大食客；模型檔案 1.6GB |
| VTuber server（含 ASR SenseVoice int8） | ~269 MB | server 本身只有 29MB，ASR 228MB |
| OS + sshd + systemd | ~300 MB | |
| Python venv / 快取 | ~80 MB | |
| **合計** | **≈ 1.33 GB** | |

**TTS 速度**（本機 8 核 ARM）：
- 5.8 秒音頻 → 8.2 秒（多核 cold）、7.2 秒（單核）
- 短句 warm → 1.9 秒
- 官方 x86 AMD EPYC 數據：4 threads int8 **RTFx 23.2**（1 秒音頻只用 0.043 秒 CPU）
  → x86 2 vCPU 大約快 **10 倍**（且不用等模型載入）

**結論：2GB RAM 會爆（TTS 一個就 714MB），4GB 是底線，8GB 舒服。**

## 2. 方案與月費

| 方案 | 規格 | 月費 | 可行 |
|---|---|---|---|
| **Hetzner CX23** ⭐ | 2 vCPU / 4GB / 40GB NVMe / 20TB | €5.49 + IPv4 €0.50 = **€5.99 ≈ HK$53** | ✅ 推薦 |
| Hetzner CX43 | 4 vCPU / 8GB / 80GB | €8.99 + €0.50 ≈ **HK$84** | ✅ 快、寬裕 |
| Oracle Always Free (ARM) | 2 OCPU / 12GB | **HK$0** | ⚠️ 2026-06 由 4 OCPU 砍到 2，開通難、會被回收 |
| Hetzner CPX12 | 1 vCPU / 2GB | €11.49 ≈ HK$102 | ❌ 2GB 會 OOM |
| Hetzner CPX22 | 2 vCPU / 4GB | €19.49 ≈ HK$173 | ✅ 但貴，無腦選擇 |
| DigitalOcean 4GB | 2 vCPU / 4GB / 80GB | $24 ≈ **HK$187** | ✅ 但貴一倍以上 |

> Hetzner **IPv4 要另外收 €0.50/月**（2026 年起）；用 IPv6-only 可省但 tunnel 會麻煩。

## 3. 其他每月成本

- **LLM**：現在走 `yuanyuaicloud.cn` 的 deepseek-v4.1-flash（外部 API，**不食 server CPU**）→ 已經付的費用，搬遷不變
- **TTS**：自己 host（irodori-cpu），**0 API 費**（這就是我們選它的原因）
- **ASR**：自己 host（sherpa-onnx SenseVoice int8），**0 API 費**
- **Tunnel**：cloudflared quick tunnel 免費；named tunnel 也免費（要 Cloudflare 帳號 + 域名）
- **流量**：CX23 已包 20TB/月，1 對 1 語音聊天根本用不到 1%

## 4. 一次性遷移成本

不用上傳 5GB：三個模型都可重下，只要寫 script。
- `git clone` Open-LLM-VTuber + `uv sync`（~2.2GB，自動）
- ASR model 1.1GB → sherpa-onnx 下載 script
- TTS model 1.6GB → `irodori-cpu pull irodori-tts-v5-mf`
- 要手動搬的只有：`conf.yaml`（含 API key）、`.vtuber-auth`、`live2d-models/mai/`（1.1MB）、`mai-clip-clean.voice.gguf`（26KB）

## 5. 搬過去要做什麼

1. Hetzner 開 CX23（德國 FSN1/NBG1），**OS = Debian 12 或 Ubuntu 24.04（x86_64）**
2. `apt install` python3-venv ffmpeg + `curl -fsSL …/irodori install.sh | sh`
3. 還原 `conf.yaml`（**記得把那兩個 API key 用環境變數，唔好硬塞 yaml**）
4. systemd service：
   - `irodori-cpu serve`（port 8080, 只聽 127.0.0.1）
   - `run_server.py`（port 12393, 只聽 127.0.0.1）
   - 因為是 **x86**，`.venv` 要重裝（唔可以照 copy）
5. cloudflared tunnel（或 named tunnel + 自定域）→ 同樣的 auth middleware 已經寫好，照用
6. 安全層（2026-12-21 加固那 6 項）全部會跟過去，因為在 git repo 裡

## 6. 風險 / 注意

- **x86 vs ARM**：TTS 二進位有分平台，`irodori-cpu` 要重抓 x86 版；`uv sync` 要重跑
- **CPU 共享型**：CX23 是 Intel shared vCPU，可能被鄰居影響 → 想穩定就用 CX43（4 vCPU）或 CPX22（AMD 專核）
- **2 vCPU 夠唔夠**：官方 2 threads RTFx 9.7，一句 5.8 秒音頻約 0.6 秒算完 → 夠即時，但如果 LLM 回覆很長（>30 秒音頻）會追不上
- **便宜 = 德國**：香港連德國 RTT ~250ms → 語音來回會有感。想低延遲要揀新加坡（Hetzner 新加坡最平 plan 貴一截）或 Oracle 日本/韓國 region
- **VAT**：以上係 ex-VAT；個人買家在香港地區可能仍要按登記資料收，實際以帳單為準

## 7. 建議

| 情境 | 選擇 | 月費 |
|---|---|---|
| 只想試／個人用 | **Hetzner CX23** | **≈ HK$53** |
| 想順、想穩定、要 8GB 空間 | Hetzner CX43 | ≈ HK$84 |
| 完全免費（接受不穩定） | Oracle Always Free ARM | HK$0 |
| 想低延遲近香港 | Hetzner 新加坡（價較高）或 Oracle 東京 | 要再報價 |
