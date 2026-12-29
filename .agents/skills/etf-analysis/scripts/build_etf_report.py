#!/usr/bin/env python3
"""
Unified 4-Format Traditional Chinese ETF Report Builder (agy-etf)

Produces from workspace/<SLUG>/report_zh_v1.md + charts_zh_v1.json + verified_metrics.json:
  1. A4 機構級 PDF 報告:          output/<SLUG>_<period>_etf_zh_report.pdf
  2. 自包含 HTML 報告 (ECharts):   output/<SLUG>_<period>_etf_zh_report.html
  3. Google NotebookLM 專用 MD:   output/<SLUG>_<簡稱>_<period>_<rating>_<score>分.md
  4. 原始內容契約與圖表設定:        workspace/<SLUG>/report_zh_v1.md | charts_zh_v1.json

Usage:
  python3 scripts/build_etf_report.py --ticker VOO
  python3 scripts/build_etf_report.py --ticker 2800.HK --no-pdf
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
PDF_BUILDER = SCRIPT_DIR / "build_etf_pdf_report.py"


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def safe_filename_part(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "", text or "").strip()
    return (cleaned or "ETF")[:max_len]


def render_notebooklm_markdown(
    report_md: str,
    charts_data: Dict[str, Any],
    verified: Dict[str, Any],
) -> str:
    """Convert report_zh_v1.md + charts_zh_v1.json into a clean Google NotebookLM-optimized Markdown."""
    sc = verified.get("scorecard") or {}
    ct = verified.get("cost_and_tracking") or {}
    tco = verified.get("hk_after_tax_tco") or {}
    liq = verified.get("liquidity") or {}
    conc = verified.get("concentration") or {}
    caps = sc.get("hard_caps_triggered") or []

    # Strip frontmatter from report_md
    body = report_md
    if body.lstrip().startswith("---"):
        parts = body.split("\n---", 1)
        body = parts[1].lstrip("-").strip() if len(parts) > 1 else body

    # Replace layout directives with NotebookLM-friendly plain headings
    body = re.sub(r"^\[\[(?:kpi|cards)\]\]\s*$", "", body, flags=re.MULTILINE)
    body = re.sub(r"^>\s*\[!TLDR\]\s*", "**【本章重點】** ", body, flags=re.MULTILINE)
    body = re.sub(r"^>\s*\[!VERDICT\]\s*", "**【核心適配結論】** ", body, flags=re.MULTILINE)
    body = re.sub(r"^>\s*\[!WARN\]\s*", "**【風險警示】** ", body, flags=re.MULTILINE)
    body = re.sub(r"^>\s*\[!NEG\]\s*", "**【結構紅燈警告】** ", body, flags=re.MULTILINE)
    body = re.sub(r"^>\s*\[!NOTE\]\s*", "**【補充說明】** ", body, flags=re.MULTILINE)

    # Replace [[fig:ID]] placeholders with plain-text chart data summaries for NotebookLM
    if isinstance(charts_data, dict) and isinstance(charts_data.get("charts"), list):
        charts_by_id = {c.get("id"): c for c in charts_data["charts"] if isinstance(c, dict)}
    elif isinstance(charts_data, dict):
        charts_by_id = {k: v for k, v in charts_data.items() if isinstance(v, dict)}
    else:
        charts_by_id = {}

    def _expand_fig(m: re.Match[str]) -> str:
        fid = m.group(1)
        ch = charts_by_id.get(fid)
        if not ch:
            return f"*(圖表 {fid})*"
        title = ch.get("title") or fid
        note = ch.get("note") or ch.get("caption") or ""
        source = ch.get("source") or ""
        lines = [f"\n#### 圖表數據摘要：{title}"]
        if note:
            lines.append(f"- 解讀：{note}")
        if source:
            lines.append(f"- 來源：{source}")
        opt = ch.get("option") or {}
        cats = []
        for axis_key in ("xAxis", "yAxis"):
            ax = opt.get(axis_key)
            if isinstance(ax, dict) and isinstance(ax.get("data"), list):
                cats = [str(x) for x in ax["data"]]
                break
        series = opt.get("series") or []
        if isinstance(series, list) and series:
            for s in series:
                sname = s.get("name") or "數值"
                sdata = s.get("data") or []
                if cats and len(cats) == len(sdata):
                    pairs = ", ".join(f"{c}: {v}" for c, v in zip(cats, sdata))
                    lines.append(f"- {sname}：{pairs}")
                elif isinstance(sdata, list) and sdata:
                    preview = ", ".join(
                        f"{item.get('name')}: {item.get('value')}" if isinstance(item, dict) else str(item)
                        for item in sdata[:12]
                    )
                    lines.append(f"- {sname}：{preview}")
        return "\n".join(lines) + "\n"

    body = re.sub(r"\[\[fig:([A-Za-z0-9_-]+)\]\]", _expand_fig, body)

    # Build top NotebookLM structured index header
    cap_text = "；".join(c.get("reason", "") for c in caps) if caps else "無"
    header = [
        f"# {verified.get('ticker')}（{verified.get('name')}）— ETF 穿透與適配度研究（NotebookLM 專用版）",
        "",
        "## 結構化索引卡（供 NotebookLM 跨檔橫向對比）",
        "",
        "| 欄位 | 核實數值 |",
        "|---|---|",
        f"| 標的代碼 / 市場 | `{verified.get('ticker')}` / {verified.get('market')} |",
        f"| 註冊地 / 複製結構 | {verified.get('domicile_label_zh')} / {verified.get('structure')} |",
        f"| 6 大品類路由 | `{verified.get('archetype')}` |",
        f"| 適配總分與等級 | **{sc.get('fitness_score_100')} / 100（{sc.get('rating_zh')}）**（信心：{sc.get('confidence')}） |",
        f"| 觸發硬上限 | {cap_text} |",
        f"| 內扣費用率（TER） | {ct.get('expense_ratio_pct')}%（{ct.get('er_tier')}） |",
        f"| 香港投資人稅後實質 TCO | **{tco.get('hk_after_tax_tco_pct')}%**（預扣稅率 {tco.get('effective_withholding_rate_pct')}%；美遺產稅風險：{'有' if tco.get('us_estate_tax_exposed') else '無'}） |",
        f"| 資產規模（AUM） | US\\${liq.get('aum_usd_m')}M |",
        f"| 集中度與有效持股數 | Top-10：{conc.get('top10_weight_pct')}%｜有效持股數（1/HHI）：{conc.get('effective_holdings')}｜覆蓋率：{conc.get('holdings_coverage_pct')}% |",
        f"| 數據截止日 / 持倉來源 | {verified.get('as_of')} / `{verified.get('holdings_source')}` |",
        "",
        "---",
        "",
    ]
    return "\n".join(header) + body.strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 4-format Traditional Chinese ETF report deliverables")
    parser.add_argument("--ticker", required=True, help="Ticker or workspace slug (e.g., VOO, 2800.HK)")
    parser.add_argument("--workspace", default=None, help="Workspace directory (default: workspace/<SLUG>)")
    parser.add_argument("--out-dir", default="output", help="Output directory (default: output)")
    parser.add_argument("--no-pdf", action="store_true", help="Skip Chromium PDF generation (render HTML + NotebookLM MD only)")
    args = parser.parse_args()

    slug = normalize_slug(args.ticker)
    ws = Path(args.workspace) if args.workspace else Path("workspace") / slug
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    md_path = ws / "report_zh_v1.md"
    charts_path = ws / "charts_zh_v1.json"
    verified_path = ws / "verified_metrics.json"

    for p in (md_path, verified_path):
        if not p.exists():
            print(f"ERROR: Required file missing: {p}", file=sys.stderr)
            return 1

    verified = json.loads(verified_path.read_text(encoding="utf-8"))
    charts_data = json.loads(charts_path.read_text(encoding="utf-8")) if charts_path.exists() else {"charts": []}
    report_md = md_path.read_text(encoding="utf-8")

    as_of = str(verified.get("as_of") or dt.date.today().isoformat())
    period = as_of[:7]  # YYYY-MM
    base_out = out_dir / f"{slug}_{period}_etf_zh_report"

    # 1 & 2. Render HTML (+ A4 PDF unless --no-pdf); suppress duplicate generic NBMD
    cmd = [sys.executable, str(PDF_BUILDER), "--md", str(md_path), "--out", str(base_out), "--no-notebook"]
    if charts_path.exists():
        cmd.extend(["--charts", str(charts_path)])
    if args.no_pdf:
        cmd.append("--no-pdf")

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if not args.no_pdf and ("Chromium" in res.stderr or "chrome" in res.stderr.lower() or "playwright" in res.stderr.lower()):
            print(f"[WARN] Chromium unavailable; retrying HTML-only render: {res.stderr.strip()}", file=sys.stderr)
            cmd_html = [*cmd, "--no-pdf"]
            res2 = subprocess.run(cmd_html, capture_output=True, text=True)
            if res2.returncode != 0:
                print(res2.stderr, file=sys.stderr)
                return res2.returncode
        else:
            print(res.stdout)
            print(res.stderr, file=sys.stderr)
            return res.returncode

    # 3. Render Google NotebookLM-optimized Markdown
    sc = verified.get("scorecard") or {}
    short_name = safe_filename_part(str(verified.get("name") or slug))
    rating_zh = safe_filename_part(str(sc.get("rating_zh") or "評級"))
    score_str = f"{sc.get('fitness_score_100', 0):.1f}".rstrip("0").rstrip(".")
    nb_path = out_dir / f"{slug}_{short_name}_{period}_{rating_zh}_{score_str}分.md"
    nb_md = render_notebooklm_markdown(report_md, charts_data, verified)
    nb_path.write_text(nb_md, encoding="utf-8")

    print(f"[OK] HTML:        {base_out}.html")
    if (Path(f"{base_out}.pdf")).exists():
        print(f"[OK] A4 PDF:      {base_out}.pdf")
    print(f"[OK] NotebookLM:  {nb_path}")
    print(f"[OK] Contract:    {md_path} | {charts_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
