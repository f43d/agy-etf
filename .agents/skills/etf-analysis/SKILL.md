---
name: etf-analysis
description: Comprehensive, zero-hallucination US & Hong Kong ETF due-diligence, look-through holdings, and Hong Kong after-tax TCO analysis workflow (Phase 0–5). Supports single-ETF deep-dives ("分析 ETF VOO", "分析 ETF 2800.HK") and 2–4 ETF head-to-head comparisons ("對比 ETF VOO vs CSPX.L vs 3110.HK"), producing 4 standardized Traditional Chinese deliverables including A4 institutional PDF, offline ECharts HTML, and Google NotebookLM-optimized Markdown.
---

# US & HK ETF Fundamental, Structural & Look-Through Analysis SOP (`agy-etf`)

> **Core Premise — Vehicle Fitness ≠ Market Call**: This SOP evaluates whether an **ETF wrapper** is an efficient, liquid, tax-smart, structurally sound vehicle for its stated exposure and portfolio fit — NOT a crystal-ball price forecast for the underlying index or commodity.
> **Strict Compliance**: Read `.agents/rules/etf-iron-rules.md` and `references/etf-archetype-matrix.md` before executing.

## Triggers & Modes

1. **Single-ETF Deep-Dive**: `"分析 ETF <TICKER>"` / `"Analyze ETF <TICKER>"` / `"/etf-analysis <TICKER>"`
   - Optional arguments in user prompt: peer tickers (`對比 ...`), existing portfolio holdings for overlap calculation (`現有持股 ...`), intended purchase weight (`預計倉位 10%`), holding horizon (`長期持有` vs `短線波段`).
2. **Multi-ETF Head-to-Head Comparison (2–4 ETFs)**: `"對比 ETF <T1> vs <T2> [vs <T3>]"`
   - Runs Phase 0–1 extraction & deterministic verification for each ticker independently, computes pairwise holdings overlap matrix, and renders a unified comparison report under `workspace/<T1>_vs_<T2>/`.

---

## Phase 0: Environment Self-Check, Market Detection & 6-Archetype Routing

1. **Slug & Workspace**: Normalize ticker (`VOO` → `VOO`, `2800.HK` → `2800_HK`). Create `workspace/<SLUG>/` and `etfs/<SLUG>/`.
2. **Environment Check**: Confirm `python3`, `uv`, `EDGAR_IDENTITY` (for US N-PORT fallback), Chromium + `Noto Sans CJK TC` (for Phase 4C PDF render). If missing in cloud, run `bash scripts/setup_cloud_env.sh`.
3. **Incremental Cache Check**: Check if `workspace/<SLUG>/verified_metrics.json` and `etfs/<SLUG>/stance.md` already exist and whether their `as_of` date is fresh.
4. **Market & Archetype Detection**: Identify Market (`US` / `HK` / `UCITS`) and route to 1 of 6 archetypes in `references/etf-archetype-matrix.md`:
   - `broad_equity` | `sector_thematic_factor` | `fixed_income` | `dividend_option_income` | `commodity` | `leveraged_inverse`

---

## Phase 1: Dual-Track Extraction & Deterministic Verification (`etf-extractor`)

Dispatch `etf-extractor` (`Model: "flash"`) or execute directly:

1. **Dual-Track Holdings & Fund Card**:
   ```bash
   uv run --python 3.12 --with edgartools --with yfinance --with requests --with openpyxl \
     python3 scripts/fetch_etf_holdings.py --ticker <TICKER> --out workspace/<SLUG>/raw_etf.json
   ```
   - **US Track**: Issuer daily holdings (iShares / Vanguard / SPDR / Invesco) → `edgartools` SEC Form N-PORT (`Fund(ticker).get_portfolio()`) → `yfinance` Top-10 fallback.
   - **HK Track**: HK issuer holdings (TraHK / CSOP / Hang Seng / iShares HK) → `akshare` / `yfinance` (`.HK`) fallback.
2. **Market, Tracking Difference, Stress Drawdowns & Peers**:
   ```bash
   uv run --python 3.12 --with yfinance --with requests \
     python3 scripts/fetch_etf_market.py --ticker <TICKER> --peers <PEERS> --out workspace/<SLUG>/market_context.json
   ```
   *(If user did not specify peers, `fetch_etf_market.py` automatically pulls default peers from `scripts/tax_rules.yaml`, including an Ireland-domiciled UCITS equivalent for US-domiciled ETFs.)*
3. **Deterministic 100-Point ETF Fitness Engine (Hard Gate)**:
   ```bash
   python3 scripts/verify_etf_metrics.py \
     --input workspace/<SLUG>/raw_etf.json \
     --market workspace/<SLUG>/market_context.json \
     --output workspace/<SLUG>/verified_metrics.json
   ```
   *(Pass `--portfolio <path>` when user supplies existing holdings; pass `--horizon short|long` when specified.)*
   - Verify `fitness_score_100`, `pillar_scores`, `hk_after_tax_tco`, `concentration`, `hard_caps_triggered`, and `data_warnings`. Never override or hand-edit deterministic outputs.

---

## Phase 2A: Chicago Booth Blinded Numeric Pass (Mandatory BEFORE Narrative Reading)

```bash
python3 scripts/blind_etf_metrics.py --ticker <SLUG>
```
- Reads `workspace/<SLUG>/blinded_metrics.json` (ticker, fund name, and issuer stripped).
- Write an unbiased numeric-only preliminary verdict + 3 sharp forensic questions to `workspace/<SLUG>/blinded_verdict.md` **before** reading issuer factsheet prose or marketing claims.

---

## Phase 2B: Forensic Deep-Dive & Market Context (Parallel Subagents)

Dispatch in parallel:
- **`etf-forensic`** (`Model: "inherit"`): Index methodology audit, fee waiver expiry, look-through & style drift, archetype-specific forensics (duration/OAS, ROC, contango, daily reset decay), ETF vs. buying top-5 holdings directly, 4-part red-flag discipline → `workspace/<SLUG>/forensic_findings.md`.
- **`etf-market`** (`Model: "flash"`): Direct peer comparison table, Hong Kong after-tax TCO & UCITS equivalence, stress-period drawdowns, recent issuer notices → `workspace/<SLUG>/market_context.md`.

---

## Phase 2.5: 2-Round Bull vs. Bear Debate & Risk Verdict

1. Dispatch **`etf-bull`** and **`etf-bear`** (`Model: "flash"`) for Round 1 core thesis/objections and Round 2 factual rebuttals → `workspace/<SLUG>/bull_case.md` and `workspace/<SLUG>/bear_case.md`.
2. Dispatch **`etf-risk-manager`** (`Model: "flash"`) to reconcile against `blinded_verdict.md`, enforce hard caps, determine final suitability rating (`核心優選` / `適配配置` / `觀察備選` / `謹慎避開` / `結構不適配`), and set concrete Thesis Invalidation triggers → `workspace/<SLUG>/risk_verdict.md`.

---

## Phase 3: Traditional Chinese Content Contract & Offline Chart Config

Strictly following `references/etf-style-standard.md` and `references/etf-report-blueprint.md`:
1. Lead analyst (`pro`) drafts **`workspace/<SLUG>/report_zh_v1.md`**.
2. Concurrently generate **`workspace/<SLUG>/charts_zh_v1.json`** (heights strictly `{200, 240, 300}`, single Y-axis per grid, fixed palette `#1A73E8 → #12B5CB → #FA903E → #1E8E3E → #D93025 → #9AA0A6`).
3. Confirm every `[[fig:figN]]` in `report_zh_v1.md` exists in `charts_zh_v1.json`. **Do not render the Chromium PDF yet** — pass Phase 4 audit first.

---

## Phase 4: Mandatory Two-Layer Audit Gate → Single-Pass 4-Format Rendering

1. **Phase 4A — Deterministic Number Gate**:
   ```bash
   python3 scripts/check_etf_numbers.py --ticker <SLUG>
   ```
   Writes `workspace/<SLUG>/number_check.md`.
2. **Phase 4B — Independent Read-Only Audit**:
   - Dispatch `etf-auditor` (`TypeName: "etf-auditor"`, `Model: "flash"`, strictly read-only, fresh isolated context).
   - Save its verbatim report to `workspace/<SLUG>/audit_report.md`.
3. **Revision Loop (max 2 rounds, BEFORE PDF render)**:
   - If `number_check.md` or `etf-auditor` flags any `BLOCKER`, fix `report_zh_v1.md` / `charts_zh_v1.json`, re-run `check_etf_numbers.py`, and re-audit until `AUDIT_VERDICT: PASS`.
4. **Phase 4C — Single-Pass 4-Format Build & Visual Pagination Check**:
   ```bash
   python3 scripts/build_etf_report.py --ticker <SLUG>
   ```
   Produces:
   1. **A4 機構級 PDF 報告**: `output/<SLUG>_<period>_etf_zh_report.pdf`
   2. **自包含 HTML 報告（內嵌 ECharts SVG）**: `output/<SLUG>_<period>_etf_zh_report.html`
   3. **Google NotebookLM 專用 Markdown**: `output/<SLUG>_<簡稱>_<period>_<rating>_<score>分.md`
   4. **原始內容契約與圖表設定**: `workspace/<SLUG>/report_zh_v1.md` ｜ `workspace/<SLUG>/charts_zh_v1.json`

---

## Phase 5: Delivery & Hybrid Archival

1. Update `etfs/<SLUG>/stance.md` with date, market, archetype, price, fitness score, HK after-tax TCO, and invalidation triggers.
2. **Hybrid Storage Archive**:
   - **GitHub**: Commit lightweight plain-text cache (`etfs/<SLUG>/stance.md`, `workspace/<SLUG>/*.json`, `workspace/<SLUG>/*.md`, and NotebookLM `.md`). Heavy `output/*.pdf` and `output/*.html` remain gitignored.
   - **Google Drive (when `gdrive` CLI is connected)**: Upload `PDF`, `HTML`, and `NotebookLM MD` to `ETFs/<MARKET>/<SLUG>/<period>/`. If disconnected, degrade gracefully and keep local `output/`.
3. Present a crisp executive summary to the user with all **4 deliverable paths**, scorecard breakdown, HK after-tax TCO vs. UCITS/peer highlight, blinded-vs-final reconciliation, audit verdict, and 3–5 review triggers.
