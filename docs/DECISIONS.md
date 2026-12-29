# Architecture Decision Log (`agy-etf`)

| Date | Decision | Rationale |
|---|---|---|
| 2026-12-29 | **ADR-001: Hybrid Option C Architecture** | Combine `agy-usstock` Phase 0–5 multi-agent & 4-format rendering backbone, `InvestSkill` 9-phase ETF Fitness scoring & hard caps, `Holdnote` primary-document discipline, and `domechn/etf-overlap` + `edgartools` zero-cost data pipeline. |
| 2026-12-29 | **ADR-002: Dual-Market US & HK Scope + HK Tax Lens** | Focus natively on US and HK ETFs, while automatically computing Hong Kong investor after-tax TCO (30% US dividend withholding + US estate tax above `US$60,000` vs. 15% Irish UCITS vs. 0% HK stamp/dividend tax) and suggesting Irish UCITS equivalents in US ETF peer tables. |
| 2026-12-29 | **ADR-003: Separate ETF Wrapper Fitness from Commodity/Market Forecasting** | `agy-etf` scores wrapper efficiency, liquidity, look-through exposure, overlap, tax, and structure — never market or precious-metals price forecasts (precious metals macro analysis will be a separate future repository). |
| 2026-12-29 | **ADR-004: Stdlib-Only Deterministic Core** | `verify_etf_metrics.py`, `blind_etf_metrics.py`, `check_etf_numbers.py`, and `build_etf_report.py` require zero third-party packages so CI and offline verification run reliably anywhere; live data fetchers run via `uv run --with ...`. |
| 2026-12-29 | **ADR-005: Dedicated NotebookLM Markdown Output** | `build_etf_report.py` automatically strips layout directives, inserts a structured top index card, and expands `charts_zh_v1.json` data into plain-text summaries for Google NotebookLM cross-ETF Q&A and Audio Overviews. |
