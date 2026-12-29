# Architecture — `agy-etf`

`agy-etf` follows the Antigravity four-layer model (**`AGENTS.md` → `.agents/skills/` & `.agents/agents/` → deterministic Python tools → task prompt**) instantiated from `f43d/antigravity-scaffold`.

## Data & Execution Pipeline

```text
User Trigger ("分析 ETF VOO" / "分析 ETF 2800.HK" / "對比 ETF VOO vs CSPX.L")
  │
  ├─ Phase 0: Market Detection (US / HK / UCITS) & 6-Archetype Routing
  ├─ Phase 1: Dual-Track Fetchers (fetch_etf_holdings.py + fetch_etf_market.py)
  │           → Deterministic 100-Point Engine (verify_etf_metrics.py + tax_rules.yaml)
  ├─ Phase 2A: Chicago Booth Blinded Pass (blind_etf_metrics.py)
  ├─ Phase 2B: Parallel Forensic (etf-forensic) + Market/Peer/Tax (etf-market)
  ├─ Phase 2.5: 2-Round Bull/Bear Debate + Risk Verdict (etf-risk-manager)
  ├─ Phase 3: Traditional Chinese Contract (report_zh_v1.md) + ECharts JSON (charts_zh_v1.json)
  ├─ Phase 4: Two-Layer Audit Gate (check_etf_numbers.py + strictly read-only etf-auditor)
  │           → Single-Pass 4-Format Build (build_etf_report.py → A4 PDF + HTML + NotebookLM MD)
  └─ Phase 5: Update etfs/<SLUG>/stance.md + GitHub text cache + Google Drive archival
```

## Key Design Boundaries

- **Zero Mental Math**: All ratios, concentration metrics (HHI / effective holdings), portfolio overlap, HK after-tax TCO, leveraged volatility decay, and hard caps live exclusively in `scripts/verify_etf_metrics.py`.
- **Single Source of Truth for Scripts**: `scripts/` is a relative symlink to `.agents/skills/etf-analysis/scripts/` containing both scaffold maintenance scripts (`check_rules_sync.py`, `end-of-day.py`, `sync_scaffold.py`) and ETF pipeline scripts.
- **Hybrid Storage**: Git tracks lightweight JSON/Markdown under `workspace/<SLUG>/`, `etfs/<SLUG>/stance.md`, and NotebookLM `.md`; heavy `output/*.pdf` and `output/*.html` stay gitignored and archive to Google Drive.
