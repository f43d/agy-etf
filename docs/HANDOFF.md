# Handoff — `agy-etf`

Current state only — permanent conventions live in `AGENTS.md` and `.agents/rules/etf-iron-rules.md`.

## Current State (2026-12-29)

- **`v1.0.0` initial release** instantiated from `f43d/antigravity-scaffold` (`v1.0.0`, `python` template) and pushed to `f43d/agy-etf` (`main`).
- Full **Option C US & HK ETF Analysis Suite** is live:
  - Dual-track zero-cost fetchers (`fetch_etf_holdings.py` + `fetch_etf_market.py`)
  - Deterministic 100-point ETF Fitness Engine (`verify_etf_metrics.py` + `tax_rules.yaml`) with 6-archetype routing, Hong Kong after-tax TCO, HHI, overlap arithmetic, and hard caps
  - Anti-bias & two-layer audit stack (`blind_etf_metrics.py`, `check_etf_numbers.py`, strictly read-only `etf-auditor`)
  - 4-format Traditional Chinese renderer (`build_etf_report.py` + `build_etf_pdf_report.py` → A4 PDF, offline ECharts HTML, Google NotebookLM `.md`, content contract)
  - Optional Gemini Tasks split workflow (`DRAFT_SOP.md` → `finalize-report`)
- All deterministic unit & integration tests (`tests/test_etf_pipeline.py`, 5/5), `check_rules_sync.py`, and `end-of-day.py` passing.
- Remote Antigravity Project for `agy-etf` is up and running its first live ETF analysis report.

## Open Items

1. **Review first live ETF report**: Inspect data retrieval quality (especially US N-PORT / issuer CSV and HK `.HK` coverage), PDF visual density, and Google NotebookLM `.md` readability; log any refinements in `CHANGELOG.md` and `docs/DECISIONS.md`.
2. **Expand direct HK issuer adapters**: Add dedicated daily holdings parsers for TraHK (`2800.HK`), CSOP (`3033.HK`), Hang Seng (`2828.HK` / `3110.HK`), and iShares HK (`3067.HK`) if `yfinance` Top-10 fallback proves too narrow on live runs.
3. **Separate future track**: Plan the independent **Gold + Silver (貴金屬)** analysis repo once `agy-etf` settles.
