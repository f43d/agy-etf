#!/usr/bin/env python3
"""
Deterministic Post-Draft Number Gate for US & HK ETF Reports (0.015 tolerance)

Extracts numeric figures (%, pp, bps, $M/$B, HK$, 分, 檔) from
workspace/<SLUG>/report_zh_v1.md and verifies them against
verified_metrics.json and market_context.json.

Usage:
  python3 scripts/check_etf_numbers.py --ticker VOO
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, List, Tuple

NUM_PATTERN = re.compile(
    r"(?P<val>-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<unit>%|pp|bps|B|M|億美元|億港元|億|倍|分|檔|年)\b"
    r"|\b(?:US\$|HK\$|\$)(?P<dollar>-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<dunit>B|M|billion|million)?\b",
    re.IGNORECASE,
)

# Common structural policy constants referenced in prose (not fund-specific outputs)
ALLOWED_POLICY_CONSTANTS = {
    0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.35, 0.45, 0.50, 0.75, 0.95, 1.0,
    3.0, 5.0, 8.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 80.0, 100.0,
    250.0, 1000.0, 60000.0, 2020.0, 2022.0,
}


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def flatten_numbers(obj: Any, prefix: str = "") -> List[Tuple[str, float]]:
    items: List[Tuple[str, float]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            items.extend(flatten_numbers(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            items.extend(flatten_numbers(v, f"{prefix}[{i}]"))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        fval = float(obj)
        items.append((prefix, fval))
        # Expose billions / 億美元 equivalents for *_usd_m / *_local_m fields
        if prefix.endswith("_m"):
            items.append((f"{prefix}[B]", round(fval / 1000.0, 3)))
            items.append((f"{prefix}[100M]", round(fval / 100.0, 2)))
        # Expose bps equivalent for *_pct fields
        if prefix.endswith("_pct"):
            items.append((f"{prefix}[bps]", round(fval * 100.0, 1)))
    return items


def match_number(val: float, ref_nums: List[Tuple[str, float]], tol: float = 0.015) -> Tuple[bool, str]:
    for key, rval in ref_nums:
        if abs(val - rval) <= tol or (abs(rval) >= 10 and abs(val - rval) <= max(tol, abs(rval) * 0.002)):
            return True, f"{key} ({rval})"
        if abs(val - round(rval, 1)) <= 0.05 and abs(rval) >= 1.0:
            return True, f"{key} ({rval}, rounded)"
        if abs(val - abs(rval)) <= tol and rval < 0:
            return True, f"{key} (|{rval}|)"
    if val in ALLOWED_POLICY_CONSTANTS:
        return True, "POLICY_THRESHOLD_CONSTANT"
    return False, "UNMATCHED"


def check_report(ws: Path, report_path: Path) -> Tuple[int, str]:
    verified_path = ws / "verified_metrics.json"
    market_path = ws / "market_context.json"
    if not report_path.exists():
        raise FileNotFoundError(f"Report draft not found: {report_path}")
    if not verified_path.exists():
        raise FileNotFoundError(f"Verified metrics not found: {verified_path}")

    ref_nums = flatten_numbers(json.loads(verified_path.read_text(encoding="utf-8")), "verified")
    if market_path.exists():
        ref_nums.extend(flatten_numbers(json.loads(market_path.read_text(encoding="utf-8")), "market"))

    lines = report_path.read_text(encoding="utf-8").splitlines()
    matched_rows: List[str] = []
    unmatched_rows: List[str] = []

    in_frontmatter = False
    for idx, line in enumerate(lines, start=1):
        if idx == 1 and line.strip() == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if line.strip() == "---":
                in_frontmatter = False
            continue
        for m in NUM_PATTERN.finditer(line):
            raw_str = m.group("val") or m.group("dollar")
            unit = m.group("unit") or m.group("dunit") or "$"
            if not raw_str:
                continue
            try:
                val = float(raw_str.replace(",", ""))
            except ValueError:
                continue
            ok, src = match_number(val, ref_nums)
            snippet = line.strip()[:90].replace("|", "/")
            if ok:
                matched_rows.append(f"| L{idx} | `{raw_str}{unit}` | `{src}` | {snippet} |")
            else:
                unmatched_rows.append(f"| L{idx} | `{raw_str}{unit}` | **UNMATCHED** | {snippet} |")

    # Cross-check [[fig:ID]] references against charts_zh_v1.json
    charts_path = ws / "charts_zh_v1.json"
    missing_figs: List[str] = []
    fig_refs = re.findall(r"\[\[fig:([A-Za-z0-9_-]+)\]\]", report_path.read_text(encoding="utf-8"))
    if fig_refs and charts_path.exists():
        raw_charts = json.loads(charts_path.read_text(encoding="utf-8"))
        if isinstance(raw_charts, dict) and isinstance(raw_charts.get("charts"), list):
            chart_ids = {c.get("id") for c in raw_charts["charts"] if isinstance(c, dict)}
        elif isinstance(raw_charts, dict):
            chart_ids = set(raw_charts.keys())
        else:
            chart_ids = set()
        missing_figs = [fid for fid in fig_refs if fid not in chart_ids]
    elif fig_refs and not charts_path.exists():
        missing_figs = fig_refs

    status = "PASS" if (len(unmatched_rows) == 0 and len(missing_figs) == 0) else "REVIEW_REQUIRED"
    md = [
        f"# Deterministic Number Gate — `{report_path.name}`",
        "",
        f"- **Gate Status**: `{status}`",
        f"- **Matched Figures**: {len(matched_rows)}",
        f"- **Unmatched Figures**: {len(unmatched_rows)}",
        f"- **Missing Chart IDs**: {', '.join(missing_figs) if missing_figs else 'None'}",
        "",
        "## Unmatched Figures (Verify or Fix Before Audit)",
        "",
        "| Line | Figure | Match Status | Context |",
        "|---|---|---|---|",
        *(unmatched_rows or ["| — | None | PASS | All extracted numbers traced to verified JSON or policy thresholds |"]),
        "",
        "## Matched Sample (first 40)",
        "",
        "| Line | Figure | Source Field | Context |",
        "|---|---|---|---|",
        *matched_rows[:40],
        "",
    ]
    report_md = "\n".join(md)
    (ws / "number_check.md").write_text(report_md, encoding="utf-8")
    return (0 if status == "PASS" else 2), report_md


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic number gate for ETF reports")
    parser.add_argument("--ticker", required=True, help="Ticker or workspace slug (e.g., VOO, 2800_HK)")
    parser.add_argument("--workspace", default=None, help="Explicit workspace path")
    parser.add_argument("--md", default=None, help="Explicit report markdown path")
    args = parser.parse_args()

    slug = normalize_slug(args.ticker)
    ws = Path(args.workspace) if args.workspace else Path("workspace") / slug
    report_path = Path(args.md) if args.md else (ws / "report_zh_v1.md")

    try:
        rc, _ = check_report(ws, report_path)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"[{'PASS' if rc == 0 else 'WARN'}] Number gate written -> {ws / 'number_check.md'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
