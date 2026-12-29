# agy-etf — US & HK ETF Fundamental, Structural & Look-Through Analysis Suite (Antigravity Native)

A standalone, zero-hallucination **US & Hong Kong ETF** due-diligence, look-through holdings, and Hong Kong after-tax TCO analysis suite for **Google Antigravity** and **Gemini Tasks**, completely isolated from individual-stock DCF frameworks (`f43d/agy-zhangstock`, `f43d/agy-usstock`).

Built on a **free, zero-brokerage dual-track data pipeline**:
- **US ETFs**: Direct issuer daily holdings (iShares / Vanguard / SPDR / Invesco) → **`edgartools` SEC EDGAR Form N-PORT** (`Fund(ticker).get_portfolio()`) → `yfinance` fallback + FRED risk-free yields.
- **HK ETFs**: Direct HK issuer holdings & KFS (TraHK / CSOP / Hang Seng / iShares HK) → `akshare` + `yfinance` (`.HK`) fallback.
- **Deterministic 100-Point ETF Fitness Engine** (`scripts/verify_etf_metrics.py`): 6-archetype routing, tracking difference vs. tracking error, HHI effective holdings, pairwise portfolio overlap, Hong Kong investor after-tax TCO (30% US withholding & US estate tax vs. 15% Irish UCITS vs. 0% HK stamp/dividend tax), leveraged volatility decay, and hard caps.

## One-Sentence Trigger

- **Single ETF deep-dive (All-in-One in Antigravity)**:
  - Say **"分析 ETF VOO"** / **"Analyze ETF 2800.HK"** (or `/etf-analysis <TICKER>`).
  - Optional: include peers (`對比 QQQ, QQQM`) or existing holdings for exact overlap calculation.
- **Multi-ETF Head-to-Head Comparison (2–4 ETFs)**:
  - Say **"對比 ETF VOO vs CSPX vs 3110.HK"** (runs per-ETF deterministic extraction + unified comparison report & NotebookLM Markdown).
- **Optional Split Workflow (Quota-Saving, Gemini Tasks + Antigravity)**:
  - Stage 1 (Gemini Tasks / Web): Say **"Draft ETF <TICKER>"** → follow `DRAFT_SOP.md` (Phase 0–3 draft only, pushed to `draft/<TICKER>`).
  - Stage 2 (Antigravity): Say **"Finalize ETF <TICKER>"** (or `/finalize-report <TICKER>`) → follow `.agents/skills/finalize-report/SKILL.md` (Phase 4 independent audit + Phase 5 A4 PDF/HTML/NotebookLM & Drive archive).

## Repository Structure

- `.agents/environment.json` — Cloud Linux auto-setup (`scripts/setup_cloud_env.sh`)
- `.agents/rules/etf-iron-rules.md` — Six non-negotiable ETF forensic & deterministic math rules
- `.agents/skills/etf-analysis/` — Main skill SOP (`SKILL.md`), deterministic Python scripts (`scripts/`), 6-archetype routing matrix (`references/etf-archetype-matrix.md`), v1.1 style standard (`references/etf-style-standard.md`), report & NotebookLM blueprint (`references/etf-report-blueprint.md`), and offline `theme.css` + `echarts.min.js` (`assets/`)
- `.agents/skills/finalize-report/` — Stage 2 split workflow SOP (Phase 4–5)
- `.agents/agents/` — 7 specialized ETF subagents (`etf-extractor`, `etf-forensic`, `etf-market`, `etf-bull`, `etf-bear`, `etf-risk-manager`, strictly read-only `etf-auditor`) + scaffold agents (`planner`, `executor`, `reviewer`)
- `scripts/` → `.agents/skills/etf-analysis/scripts/` (relative symlink, single source of truth)
- `models.yaml` — Lead analyst & subagent model routing
- `etfs/<TICKER>/` — Per-ETF `stance.md` thesis & invalidation tracker (Git-tracked)
- `workspace/<TICKER>/` — Per-ETF isolated plain-text cache (`raw_etf.json`, `market_context.json`, `verified_metrics.json`, `blinded_verdict.md`, `forensic_findings.md`, `bull_case.md`, `bear_case.md`, `risk_verdict.md`, `report_zh_v1.md`, `charts_zh_v1.json`, `number_check.md`, `audit_report.md`)
- `output/` — Local staging for default Traditional Chinese 4-format deliverables (`PDF` & `HTML` gitignored and archived to Google Drive `ETFs/<MARKET>/<TICKER>/<period>/` when `gdrive` is connected; NotebookLM `.md` kept in both Drive and `output/`):
  1. A4 機構級 PDF 報告 (`output/<TICKER>_<period>_etf_zh_report.pdf` → Drive)
  2. 自包含 HTML 報告（內嵌 ECharts SVG）(`output/<TICKER>_<period>_etf_zh_report.html` → Drive)
  3. NotebookLM 專用 Markdown (`output/<TICKER>_<簡稱>_<period>_<rating>_<score>分.md` → Drive + Git)
  4. 原始內容契約與圖表設定 (`workspace/<TICKER>/report_zh_v1.md` ｜ `workspace/<TICKER>/charts_zh_v1.json` → Git)
- `tests/` — Deterministic unit tests & smoke fixtures (US Broad, HK Broad, Leveraged hard-cap, Overlap, Blinded pass, Number gate, HTML build)

## Common Commands

```bash
# 1. Run full unit test suite (stdlib + deterministic verifier + number gate + HTML renderer)
python3 -m unittest discover -s tests -v

# 2. Check AI rules sync
python3 scripts/check_rules_sync.py

# 3. Smoke test deterministic ETF Fitness Engine (US + HK + Leveraged hard cap)
python3 scripts/verify_etf_metrics.py --input tests/sample_us_voo.json --market tests/sample_us_voo_market.json --output /tmp/voo_verified.json
python3 scripts/verify_etf_metrics.py --input tests/sample_hk_2800.json --market tests/sample_hk_2800_market.json --output /tmp/hk2800_verified.json

# 4. Fetch live US/HK ETF holdings (requires EDGAR_IDENTITY for US N-PORT fallback)
uv run --python 3.12 --with edgartools --with yfinance --with requests --with openpyxl python3 scripts/fetch_etf_holdings.py --ticker VOO
uv run --python 3.12 --with yfinance --with requests python3 scripts/fetch_etf_holdings.py --ticker 2800.HK

# 5. Fetch live market snapshot, tracking difference, stress drawdowns & peers
uv run --python 3.12 --with yfinance --with requests python3 scripts/fetch_etf_market.py --ticker VOO --peers IVV,SPY,CSPX.L

# 6. Chicago Booth blinded numeric pass (before reading narrative)
python3 scripts/blind_etf_metrics.py --ticker VOO

# 7. Deterministic number gate & 4-format Traditional Chinese report build
python3 scripts/check_etf_numbers.py --ticker VOO
python3 scripts/build_etf_report.py --ticker VOO
```

## Guardrails

- Never perform mental math for expense tiers, tracking difference, tracking error, HHI, effective holdings, portfolio overlap, Hong Kong after-tax TCO, volatility decay, or Fitness Scores — all numbers MUST come from `scripts/verify_etf_metrics.py`.
- Never fabricate unverified fund metrics; missing figures MUST be recorded as `null` (`未核實`).
- Never evaluate an ETF outside its 6-archetype rubric; always trigger hard caps on leveraged/inverse, ETN, or $>60\%$ redundant overlap.
- Never commit API keys, personal emails, or tokens; pass `EDGAR_IDENTITY="Name email@domain.com"` via environment variable.
- Educational research only — not investment advice.

## Scaffold Provenance & Update Check

Instantiated from `f43d/antigravity-scaffold`; pinned in `SCAFFOLD-VERSION`.
Before changing `AGENTS.md`, `.agents/`, or `scripts/` — or whenever the user asks about scaffold updates — run `python3 scripts/sync_scaffold.py --check --root .` if it exists. Shared files are `.agents/agents/{planner,executor,reviewer}.md`, `.agents/skills/{bootstrap,call-it-a-day,new-project,resume,review-change}/`, `scripts/end-of-day.py`, `scripts/check_rules_sync.py`, `scripts/sync_scaffold.py`, and `CLAUDE.md`. Never overwrite `AGENTS.md` prose, `docs/`, `CHANGELOG.md`, `.github/`, or project code without explicit approval.

## Interaction & Check-In Rules

- **Proactive check-in**: Pause and state what you are about to do and why before any non-trivial change.
- **Multiple-choice format**: Always present all options alongside `(Recommended — <brief reason>)` on the recommended option (plus `Type your own answer`).

## Commits & PRs

- Conventional commits: `<type>(<scope>): <summary>`.
- Push to a feature branch and open a PR; run `/call-it-a-day` (`python3 scripts/end-of-day.py --markdown`) to snapshot session/decision/changelog updates before wrapping up.

## When to Stop and Ask

- Changing schema / deps / auth, contradicting a settled decision in `docs/DECISIONS.md`, or the same verification/audit check failing twice.
