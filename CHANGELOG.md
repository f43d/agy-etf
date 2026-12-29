# Changelog

All notable changes to `agy-etf` will be documented in this file.

## [1.0.0] - 2026-12-29

### Added
- Instantiated from `f43d/antigravity-scaffold` (`v1.0.0`, `python` template) with full scaffold governance (`AGENTS.md`, `CLAUDE.md`, `SCAFFOLD-VERSION`, `scripts/{check_rules_sync,end-of-day,sync_scaffold}.py`, shared subagents & skills).
- **Option C Hybrid US & HK ETF Analysis Suite** (`.agents/skills/etf-analysis/`, `.agents/skills/finalize-report/`, `.agents/rules/etf-iron-rules.md`, `DRAFT_SOP.md`, `models.yaml`).
- **Dual-Track Zero-Cost Data Pipeline**:
  - `scripts/fetch_etf_holdings.py`: US 3-tier fallback (Issuer CSV/JSON/XLSX → `edgartools` SEC Form N-PORT → `yfinance`) & HK 2-tier fallback (TraHK/CSOP/Hang Seng/iShares HK → `akshare`/`yfinance`).
  - `scripts/fetch_etf_market.py`: Total return, benchmark tracking difference & tracking error, historical stress drawdowns (2020 COVID / 2022 Rate Shock), AUM/liquidity, peers, and FRED risk-free yields.
- **Deterministic 100-Point ETF Fitness Engine** (`scripts/verify_etf_metrics.py` + `scripts/tax_rules.yaml`): 6-archetype routing, HHI effective holdings, portfolio overlap arithmetic, Hong Kong investor after-tax TCO (30% US withholding & estate tax vs. 15% Irish UCITS vs. 0% HK stamp/dividend tax), leveraged volatility decay, weight renormalization, and hard caps.
- **Anti-Bias & Two-Layer Audit Stack**: `scripts/blind_etf_metrics.py`, `scripts/check_etf_numbers.py`, and strictly read-only `.agents/agents/etf-auditor.md`.
- **Standardized 4-Format Traditional Chinese Renderer**: `scripts/build_etf_report.py` & `scripts/build_etf_pdf_report.py` with v1.1 `assets/theme.css`, offline `assets/echarts.min.js`, A4 PDF, interactive HTML, and Google NotebookLM-optimized Markdown output.
- Comprehensive deterministic unit test & fixture suite (`tests/test_etf_pipeline.py`).
