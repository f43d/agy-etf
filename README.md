# agy-etf — 美港 ETF 法證與穿透分析系統（Antigravity Native）

> 教育性研究用途，非投資建議。

專為 **Google Antigravity** 與 **Gemini Tasks** 打造、零幻覺的美股與港股 ETF 深度盡職調查系統，承襲 [`f43d/agy-zhangstock`](https://github.com/f43d/agy-zhangstock)（港股）與 [`f43d/agy-usstock`](https://github.com/f43d/agy-usstock)（美股）的工程紀律與 v1.1 視覺標準，並基於 [`f43d/antigravity-scaffold`](https://github.com/f43d/antigravity-scaffold) 初始化。

---

## 核心特色

- **美港雙市場原生支援（`\$0` 零付費 API、零券商帳號）**：
  - **美股 ETF（如 `VOO`, `QQQ`, `SCHD`, `TLT`, `JEPI`, `GLD`）**：三層持倉回退（發行商每日官方文件 iShares/Vanguard/SPDR/Invesco → **`edgartools` SEC Form N-PORT** 完整穿透 → `yfinance`）。
  - **港股 ETF（如 `2800.HK`, `3033.HK`, `3110.HK`, `2828.HK`, `3067.HK`, `7200.HK`）**：雙層持倉與資訊（港股主流發行商官方持倉／KFS ＋ `akshare`/`yfinance`）。
- **香港投資人稅後 TCO 透視**：自動計算香港非美居民買美股 ETF 的 **30% 股息預扣稅** 與 **美國遺產稅（超過 `\$60,000`）** 提示，並在同業對標表自動並列愛爾蘭 UCITS 參考品（如分析 `VOO` 時自動對照 `CSPX.L`）。
- **6 大 ETF 品類自動路由**：寬基股票、行業／主題／Smart Beta、債券固收、高息／Covered Call 期權收益、商品載體、槓桿／反向（自動觸發短線警告與 30 分硬上限）。
- **零幻覺確定性引擎 ＋ 芝加哥盲測 ＋ 兩層獨立審計**：所有比率、HHI 有效持股數、組合重疊度、追蹤差距、稅後 TCO 與 100 分制適配度評分全由 Python 計算，報告經 `check_etf_numbers.py` 確定性閘門與嚴格唯讀 `etf-auditor` 複核。
- **繁體中文 4 格式交付（含 Google NotebookLM 專用 `.md`）**：一鍵輸出 A4 機構級 PDF、自包含 ECharts HTML、專為 NotebookLM Audio Overview 與跨檔橫向對比優化的結構化 `.md`，以及 Git 追蹤的 `stance.md`。

---

## 快速上手（雲端或本地皆可跑）

### 方式 A：Antigravity 雲端（Remote Agents，推薦）

1. 在 Antigravity App（或瀏覽器打開 `antigravity.google.com`）掛載 `f43d/agy-etf`。
2. 雲端容器自動執行 `.agents/environment.json`（`scripts/setup_cloud_env.sh`），安裝 `uv`、`Noto Sans CJK TC` 字體與 Chromium。
3. 在 **Project Settings → Environment → Environment variables** 設定（僅美股 SEC N-PORT 禮貌性標頭所需，完全免費）：
   - `EDGAR_IDENTITY="YourName your@email.com"`

### 方式 B：一句話觸發全流程

- **單檔美股／港股 ETF 深挖（Antigravity 全自動 Phase 0–5）**：
  > **分析 ETF VOO** 或 **分析 ETF 2800.HK**
- **2–4 檔同類 ETF 橫向對決**：
  > **對比 ETF VOO vs CSPX.L vs 3110.HK**
- **帶入個人現有持股精算重疊度**：
  > **分析 ETF QQQ，我現有持股 VOO 60%, 2800.HK 40%**
- **省額度雙環境拆分模式（Gemini Tasks ＋ Antigravity）**：
  1. 在 Gemini Tasks 輸入 **`Draft ETF VOO`** → 執行 `DRAFT_SOP.md`（Phase 0–3 並推上 `draft/VOO` 分支）。
  2. 回 Antigravity 輸入 **`Finalize ETF VOO`** → 執行 Phase 4 獨立審計與 Phase 5 四格式交付與 Google Drive 歸檔。

---

## 常用驗證與開發指令

```bash
# 1. 執行完整單元測試與冒煙測試
python3 -m unittest discover -s tests -v

# 2. 檢查規則同步
python3 scripts/check_rules_sync.py

# 3. 確定性評分引擎離線冒煙測試（美股 VOO / 港股 2800.HK / 槓桿 TQQQ 硬上限）
python3 scripts/verify_etf_metrics.py --input tests/sample_us_voo.json --market tests/sample_us_voo_market.json --output /tmp/voo_verified.json
python3 scripts/verify_etf_metrics.py --input tests/sample_hk_2800.json --market tests/sample_hk_2800_market.json --output /tmp/hk2800_verified.json

# 4. 單檔渲染 4 格式交付物
python3 scripts/check_etf_numbers.py --ticker VOO
python3 scripts/build_etf_report.py --ticker VOO
```

---

## 授權與免責

MIT License。本工具與所有產出報告僅供教育與研究用途，不構成任何投資建議。
