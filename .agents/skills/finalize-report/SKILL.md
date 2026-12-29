---
name: finalize-report
description: Optional Stage 2 of the split workflow — pulls a draft/<SLUG> branch prepared in Gemini Tasks (or another runner), runs the deterministic number gate, dispatches the isolated read-only etf-auditor subagent, renders the 4-format Traditional Chinese A4 PDF/HTML/NotebookLM deliverables, checks visual density, updates stance.md, archives to Google Drive, and opens a PR. Triggered when the user says "Finalize ETF <TICKER>" or "/finalize-report <TICKER>".
---

# Finalize ETF Report (Optional Split Workflow — Stage 2)

> **When to use:** Only when Stage 1 (`DRAFT_SOP.md`) has already pushed `workspace/<SLUG>/` to `draft/<SLUG>` (e.g., from Gemini Tasks). For single-ETF full runs, use `"分析 ETF <TICKER>"` / `"Analyze ETF <TICKER>"` instead.
> **Recommended Antigravity UI model:** `Gemini Helium (Medium)` to minimize quota burn while preserving full D4 audit independence and exact A4 PDF fidelity.

## Trigger

- `"Finalize ETF <TICKER>"` / `"/finalize-report <TICKER>"` / `"Finalize draft/<SLUG>"`

---

## Execution Steps (Phase 4 & Phase 5 Only)

1. **Fetch & Checkout Draft Branch:**
   ```bash
   git fetch origin
   git checkout draft/<SLUG>
   git pull --ff-only origin draft/<SLUG>
   ```
   Confirm `workspace/<SLUG>/verified_metrics.json`, `workspace/<SLUG>/report_zh_v1.md`, and `workspace/<SLUG>/charts_zh_v1.json` exist. If any required draft artifact is missing, report the exact missing files and stop.

2. **Phase 4A — Deterministic Number Gate:**
   ```bash
   python3 scripts/check_etf_numbers.py --ticker <SLUG>
   ```
   Inspect `workspace/<SLUG>/number_check.md`.

3. **Phase 4B — Independent Read-Only Audit (`etf-auditor`):**
   - Dispatch `etf-auditor` (`TypeName: "etf-auditor"`, `Model: "flash"`, strictly read-only, fresh isolated context).
   - Save its verbatim audit output to `workspace/<SLUG>/audit_report.md`.

4. **Revision Loop (max 2 rounds, BEFORE Chromium PDF render):**
   - If `number_check.md` or `etf-auditor` flags any `BLOCKER`, fix `workspace/<SLUG>/report_zh_v1.md` or `workspace/<SLUG>/charts_zh_v1.json`, re-run `check_etf_numbers.py`, and re-dispatch `etf-auditor` until `AUDIT_VERDICT: PASS`.

5. **Phase 4C — Single-Pass 4-Format Deliverables & Visual Density Check:**
   ```bash
   python3 scripts/build_etf_report.py --ticker <SLUG>
   ```
   Verify:
   - `output/<SLUG>_<period>_etf_zh_report.pdf` (A4 institutional PDF)
   - `output/<SLUG>_<period>_etf_zh_report.html` (self-contained HTML with ECharts SVG)
   - `output/<SLUG>_<簡稱>_<period>_<rating>_<score>分.md` (Google NotebookLM Markdown)
   - Zero tofu/missing CJK glyphs, crisp SVG charts, average bottom blank `≤ 18%`, max single-page blank `≤ 35%`.

6. **Phase 5 — Stance Update, Hybrid Archival & PR:**
   - Update `etfs/<SLUG>/stance.md` with date, price, archetype, fitness score, HK after-tax TCO, and thesis invalidation triggers from `risk_verdict.md`.
   - If `gdrive` CLI is connected, upload `PDF`, `HTML`, and `NotebookLM MD` to Google Drive `ETFs/<MARKET>/<SLUG>/<period>/`. If disconnected, degrade gracefully and keep local `output/`.
   - Commit updated `workspace/<SLUG>/`, `etfs/<SLUG>/stance.md`, and NotebookLM `.md` (`output/*.pdf` and `output/*.html` stay gitignored), push `draft/<SLUG>`, and open a PR into `main`.
   - Present a concise executive summary with all 4 deliverable paths, Google Drive link (if uploaded), audit verdict, and 3–5 next-review triggers.
