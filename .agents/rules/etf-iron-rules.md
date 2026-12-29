# US & HK ETF Forensic & Look-Through Analysis — Iron Rules

## One-Sentence Trigger (Highest Priority)

When the user says **"分析 ETF <TICKER>"** / **"Analyze ETF <TICKER>"** / **"對比 ETF <T1> vs <T2>"** or invokes `/etf-analysis`:
- Immediately launch the full Phase 0–5 SOP in `.agents/skills/etf-analysis/SKILL.md`.
- Run Phase 0 environment self-check first (Python/`uv`, `EDGAR_IDENTITY` for US N-PORT, `edgartools`/`yfinance`, Chromium + `Noto Sans CJK TC` for A4 PDF). If anything blocking is missing, report all missing items once before stopping.
- Isolate every ETF's working files under `workspace/<SLUG>/` (e.g., `VOO` → `workspace/VOO/`, `2800.HK` → `workspace/2800_HK/`, comparison `VOO_vs_CSPX_L` → `workspace/VOO_vs_CSPX_L/`).
- **Default Output Mode (Traditional Chinese / 繁體中文, `agy-zhangstock` v1.1 Standard)**: Unless the user explicitly requests English only, produce all 4 standard formats via `scripts/build_etf_report.py --ticker <SLUG>`:
  1. A4 機構級 PDF 報告 (`output/<SLUG>_<period>_etf_zh_report.pdf`)
  2. 自包含 HTML 報告（內嵌 ECharts SVG）(`output/<SLUG>_<period>_etf_zh_report.html`)
  3. NotebookLM 專用 Markdown (`output/<SLUG>_<簡稱>_<period>_<rating>_<score>分.md`)
  4. 原始內容契約與圖表設定 (`workspace/<SLUG>/report_zh_v1.md` ｜ `workspace/<SLUG>/charts_zh_v1.json`)

## Six Non-Negotiable Iron Rules

1. **Zero Mental Math**: Expense tier classification, Tracking Difference (TD), Tracking Error (TE), Tracking Gap flag, HHI, effective holdings (`1/HHI`), portfolio overlap (`Σ min(w_A, w_B)`), Hong Kong after-tax TCO (`TER + Tax Drag + Spread/TD`), leveraged volatility decay, and the 100-point ETF Fitness Score MUST be computed by `scripts/verify_etf_metrics.py` and written to `workspace/<SLUG>/verified_metrics.json`. Never calculate or estimate in prose.
2. **Zero Unsourced Numbers (`Not Verified` Over Guessing)**: Every statistic MUST trace to `verified_metrics.json`, `market_context.json`, or an exact primary issuer filing citation (e.g., `SEC Form N-PORT`, `Issuer Factsheet`, `HKEX KFS`). Never invent expense ratios, AUM, holdings, or tracking figures from LLM memory; missing fields MUST remain `null` and render as `未核實`.
3. **Vehicle Fitness ≠ Market Call**: This skill evaluates whether the **ETF wrapper** is an efficient, liquid, tax-smart, structurally safe vehicle for the stated exposure — NOT a price forecast for the underlying asset class. For commodity ETFs (e.g., `GLD`, `SLV`, `2840.HK`), evaluate custody, fees, tracking, and structure only; never fabricate macro price predictions.
4. **Archetype-Aware Routing & Mandatory Hard Caps**: Never score a Bond, Covered Call, Commodity, or Leveraged ETF with an Equity-Index checklist. Always route via `references/etf-archetype-matrix.md` and enforce hard caps from `verify_etf_metrics.py` (Leveraged/Inverse/Single-Stock long-term horizon ≤ 30/100; ETN ≤ 50/100; >60% redundant portfolio overlap ≤ 50/100).
5. **Hong Kong Investor Tax-Domicile Lens (Mandatory for US ETFs)**: For every US-domiciled ETF, always disclose and quantify the Hong Kong non-US resident **30% US dividend withholding tax drag** (`Trailing Yield × 30%`) and **US estate tax exposure** (`>$60,000` US-situs threshold), and include at least one Ireland-domiciled UCITS equivalent (when one exists, e.g., `CSPX.L` for `VOO`) in the peer comparison table. For HK-domiciled ETFs, disclose 0% HK stamp duty/dividend tax while noting any Level-1 fund-level withholding on underlying stocks (e.g., 10% H-share dividend tax).
6. **Holdings Coverage & Data-Lag Honesty**: Always report exact holdings coverage (`holdings_coverage_pct`) and as-of date. If overlap or HHI is computed from Top-10 holdings only, explicitly label it as a **Lower Bound (`下界估計`)**. If sourced from SEC Form N-PORT, explicitly disclose the quarterly (~60-day) reporting lag.

## Independent Audit Gate (Mandatory)

Every report must pass a two-layer audit before PDF rendering and delivery:
1. **Deterministic Number Gate**: `python3 scripts/check_etf_numbers.py --ticker <SLUG>` (0.015 tolerance) → `workspace/<SLUG>/number_check.md`.
2. **Read-Only Model Audit**: Dispatch `.agents/agents/etf-auditor.md` (`model: flash`, strictly read-only, fresh context) → `workspace/<SLUG>/audit_report.md`.
3. **Appendix Disclosure**: Explicitly state that the audit uses a deterministic verification script plus a same-family/different-model read-only auditor (`pro` vs. `flash`), not a cross-vendor audit.

## Security & Scope Guardrails

- Never commit or print API keys, tokens, or personal credentials. SEC EDGAR requires only `EDGAR_IDENTITY="Name email@domain.com"` via environment variable.
- Educational financial research only — not investment advice.
