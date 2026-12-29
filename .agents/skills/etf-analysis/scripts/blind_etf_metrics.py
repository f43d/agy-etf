#!/usr/bin/env python3
"""
Chicago Booth Blinded Numeric Pass for ETF Analysis (Anti-Brand-Bias Gate)

Strips ticker, fund name, issuer, and benchmark brand from verified_metrics.json
so the analyst evaluates the raw wrapper economics BEFORE reading issuer prose.

Usage:
  python3 scripts/blind_etf_metrics.py --ticker VOO
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def build_blinded(verified: Dict[str, Any]) -> Dict[str, Any]:
    conc = dict(verified.get("concentration") or {})
    conc.pop("top10_list", None)
    conc.pop("max_single_holding", None)
    hk_tco = dict(verified.get("hk_after_tax_tco") or {})
    hk_tco.pop("suggested_peers", None)
    return {
        "anonymized_id": "ETF_CANDIDATE_X",
        "market": verified.get("market"),
        "domicile": verified.get("domicile"),
        "archetype": verified.get("archetype"),
        "structure": verified.get("structure"),
        "horizon": verified.get("horizon"),
        "scorecard": verified.get("scorecard"),
        "cost_and_tracking": verified.get("cost_and_tracking"),
        "hk_after_tax_tco": hk_tco,
        "liquidity": verified.get("liquidity"),
        "concentration": conc,
        "overlap": verified.get("overlap"),
        "performance_and_risk": verified.get("performance_and_risk"),
        "archetype_specific": verified.get("archetype_specific"),
        "flags": verified.get("flags"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Chicago Booth blinded numeric pass for ETFs")
    parser.add_argument("--ticker", required=True, help="Ticker or workspace slug (e.g., VOO, 2800_HK)")
    parser.add_argument("--workspace", default=None, help="Explicit workspace dir")
    args = parser.parse_args()

    slug = normalize_slug(args.ticker)
    ws = Path(args.workspace) if args.workspace else Path("workspace") / slug
    verified_path = ws / "verified_metrics.json"
    if not verified_path.exists():
        print(f"ERROR: {verified_path} not found", file=sys.stderr)
        return 1

    verified = json.loads(verified_path.read_text(encoding="utf-8"))
    blinded = build_blinded(verified)

    (ws / "blinded_metrics.json").write_text(json.dumps(blinded, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    prompt = (
        "# Phase 2A — 芝加哥學派盲測任務（ETF_CANDIDATE_X）\n\n"
        "請**僅依據 `blinded_metrics.json` 中的純數字**，在閱讀基金名稱、發行商與宣傳文件前，完成以下輸出並存檔至 `blinded_verdict.md`：\n"
        "1. **純數字載體初判**：不看品牌，這個殼的費用、追蹤、流動性、集中度、香港稅後 TCO 與結構是否具競爭力？\n"
        "2. **最大隱患識別**：純看指標（例如 HHI、追蹤漏損、30% 稅損、AUM 或硬上限），最致命的 1–2 個風險是什麼？\n"
        "3. **三個必查法證問題**：列出在 Phase 2B 打開發行商 Factsheet / 指數編製規則時必須核查的 3 個具體問題。\n"
    )
    (ws / "blinded_prompt.md").write_text(prompt, encoding="utf-8")
    print(f"[OK] Blinded pass written -> {ws / 'blinded_metrics.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
