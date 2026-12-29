# Optional Split Workflow — Stage 1: Draft Only (for Gemini Tasks / External Runners)

> **Optional Quota-Saving Mode:** For a single ETF with normal Antigravity quota, use the standard all-in-one trigger (`"分析 ETF <TICKER>"` / `"Analyze ETF <TICKER>"`) directly in Antigravity.
> Use this file **only** when you want to offload the token-heavy drafting phases (Phase 0–3) to **Gemini Tasks (Web)** or another runner, and then finish Phase 4–5 in Antigravity with **`Finalize ETF <TICKER>`**.

## Trigger (in Gemini Tasks / Web)

> **`Draft ETF <TICKER>`** *(optional: peers or current holdings, e.g., `Draft ETF VOO, peers: IVV,SPY,CSPX.L` or `Draft ETF 2800.HK, peers: 2828.HK,3110.HK`)*

---

## Mandatory Pre-Read

Before doing any analysis, read these files in full:
1. `AGENTS.md`
2. `.agents/rules/etf-iron-rules.md`
3. `.agents/skills/etf-analysis/SKILL.md`
4. `.agents/skills/etf-analysis/references/etf-archetype-matrix.md`
5. `.agents/skills/etf-analysis/references/etf-style-standard.md`
6. `.agents/skills/etf-analysis/references/etf-report-blueprint.md`

---

## Step-by-Step Execution (Phase 0 → Phase 3 Draft ONLY)

1. **Create & switch to draft branch:**
   ```bash
   git checkout -b draft/<TICKER>
   ```
   *(Normalize ticker slug: e.g., `2800.HK` → `2800_HK`, `VOO` → `VOO`. If `draft/<SLUG>` already exists, check it out and continue incrementally.)*

2. **Phase 0 & Phase 1 — Dual-Track Extraction & Deterministic Verification:**
   - Detect market (`US` vs. `HK` vs. `UCITS`) and route archetype (1 of 6 archetypes in `etf-archetype-matrix.md`).
   - Run `scripts/fetch_etf_holdings.py --ticker <TICKER>` → writes `workspace/<SLUG>/raw_etf.json` (US: issuer CSV → `edgartools` SEC N-PORT → `yfinance`; HK: issuer CSV/KFS → `akshare`/`yfinance`).
   - Run `scripts/fetch_etf_market.py --ticker <TICKER> --peers <PEERS>` → writes `workspace/<SLUG>/market_context.json` (total return, benchmark tracking difference/error, stress drawdowns, AUM/volume, peer metrics).
   - Run `scripts/verify_etf_metrics.py --input workspace/<SLUG>/raw_etf.json --market workspace/<SLUG>/market_context.json --output workspace/<SLUG>/verified_metrics.json` (pass `--portfolio <path>` if user provided current holdings).
   - **Hard Gate:** Confirm `verified_metrics.json` computed `fitness_score_100`, `pillar_scores`, `hk_after_tax_tco`, `concentration`, and `hard_caps_triggered` without errors. Never compute ETF ratios or scores in your head.

3. **Phase 2A — Chicago Booth Blinded Numeric Pass (Mandatory BEFORE reading fund name/marketing narrative):**
   - Run `python3 scripts/blind_etf_metrics.py --ticker <SLUG>` → writes `workspace/<SLUG>/blinded_metrics.json` and `workspace/<SLUG>/blinded_prompt.md`.
   - Evaluate the anonymized metrics **before** reading issuer factsheet prose or marketing narrative, and save the unbiased numeric verdict + 3 forensic questions to `workspace/<SLUG>/blinded_verdict.md`.

4. **Phase 2B — Forensic Deep-Dive & Market Context:**
   - Verify index methodology rules, fee waiver expiry dates, distribution composition (qualified vs. ordinary vs. ROC), securities lending policy, and direct-ownership comparison (ETF vs. buying top-5 holdings) → `workspace/<SLUG>/forensic_findings.md`.
   - Document peer benchmarking (including Irish UCITS equivalent for US ETFs), HK tax impact, and recent issuer notices → `workspace/<SLUG>/market_context.md`.

5. **Phase 2.5 — 2-Round Bull vs. Bear Debate & Risk Verdict:**
   - Write `workspace/<SLUG>/bull_case.md` and `workspace/<SLUG>/bear_case.md` (Round 1 core thesis + Round 2 factual rebuttals, zero mental math).
   - Adjudicate against `blinded_verdict.md` and Iron Rules #1–#6 → `workspace/<SLUG>/risk_verdict.md` (including explicit Thesis Invalidation triggers).

6. **Phase 3 — Draft Traditional Chinese Content Contract & Chart Config:**
   - Strictly following `references/etf-style-standard.md` and `references/etf-report-blueprint.md`, write:
     - `workspace/<SLUG>/report_zh_v1.md`
     - `workspace/<SLUG>/charts_zh_v1.json` (heights strictly `{200, 240, 300}`, single Y-axis per grid, fixed palette `#1A73E8 → #12B5CB → #FA903E → #1E8E3E → #D93025 → #9AA0A6`).

7. **Pre-Handoff Deterministic Number Gate:**
   ```bash
   python3 scripts/check_etf_numbers.py --ticker <SLUG>
   ```
   - Fix any numeric mismatches until `check_etf_numbers.py` reports `0` BLOCKERs, commit `workspace/<SLUG>/` to `draft/<SLUG>`, push, and notify the user to run **`Finalize ETF <TICKER>`** in Antigravity.
