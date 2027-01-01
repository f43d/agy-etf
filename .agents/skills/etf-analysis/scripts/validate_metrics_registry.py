#!/usr/bin/env python3
"""
Pure-Stdlib Apache Ossie (v0.3.0.dev0) Metric Registry Validator for f43d/agy-etf.

Zero third-party dependencies (100% Python stdlib):
  1. Parses human-readable block YAML (plus JSON-in-YAML fallback) with duplicate-key detection.
  2. Validates Apache Ossie v0.3.0.dev0 flat semantic-model structure & AGY_CERTIFIED governance metadata.
  3. Verifies exact tax-rule & formula parity between scripts/metrics_registry.yaml, scripts/tax_rules.yaml,
     and scripts/verify_etf_metrics.py without modifying any proprietary 6-archetype scoring curves.

Usage:
  python3 scripts/validate_metrics_registry.py
  python3 scripts/validate_metrics_registry.py --check-fixtures
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent


def _find_repo_root(start: Path) -> Path:
    for p in (start, *start.parents):
        if (p / "tests").is_dir() and (p / "AGENTS.md").is_file():
            return p
    return start.parent


REPO_ROOT = _find_repo_root(SCRIPT_DIR)
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


# ---------------------------------------------------------------------------
# Pure-Stdlib YAML Subset Parser (Block Mappings, Sequences, Scalars, Comments)
# ---------------------------------------------------------------------------

def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _split_top_level(text: str, sep: str = ",") -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == sep and depth == 0:
                parts.append("".join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if val == "":
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        if val.startswith('"'):
            return json.loads(val)
        return val[1:-1].replace("''", "'")
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item) for item in _split_top_level(inner, ",")]
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        out: Dict[str, Any] = {}
        for item in _split_top_level(inner, ","):
            k, v = _split_key_value(item)
            if k in out:
                raise ValueError(f"Duplicate key in inline mapping: {k}")
            out[k] = _parse_scalar(v)
        return out
    low = val.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        if val.startswith(("0x", "0X")):
            return int(val, 16)
        if "." not in val and "e" not in low:
            return int(val)
        return float(val)
    except ValueError:
        return val


def _split_key_value(text: str) -> Tuple[str, str]:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == len(text) or text[idx + 1].isspace():
                key_raw = text[:idx].strip()
                val_raw = text[idx + 1:].strip()
                return str(_parse_scalar(key_raw)), val_raw
    raise ValueError(f"Invalid YAML mapping entry (missing ': '): {text!r}")


def parse_yaml_stdlib(text: str) -> Any:
    stripped = text.lstrip("\ufeff").strip()
    if not stripped:
        return {}
    if stripped.startswith(("{", "[")):
        return json.loads(stripped)

    tokens: List[Tuple[int, str]] = []
    for raw_line in text.lstrip("\ufeff").splitlines():
        cleaned = _strip_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if "\t" in cleaned[:indent]:
            raise ValueError(f"Tab indentation not permitted in YAML: {raw_line!r}")
        tokens.append((indent, cleaned[indent:]))

    def parse_block(idx: int, min_indent: int) -> Tuple[Any, int]:
        if idx >= len(tokens):
            return None, idx
        cur_indent, cur_text = tokens[idx]
        if cur_indent < min_indent:
            return None, idx
        if cur_text == "-" or cur_text.startswith("- "):
            return parse_seq(idx, cur_indent)
        return parse_map(idx, cur_indent)

    def parse_seq(idx: int, seq_indent: int) -> Tuple[List[Any], int]:
        items: List[Any] = []
        while idx < len(tokens):
            indent, text_line = tokens[idx]
            if indent < seq_indent:
                break
            if indent != seq_indent or not (text_line == "-" or text_line.startswith("- ")):
                break
            rest = text_line[1:].strip()
            idx += 1
            if not rest:
                val, idx = parse_block(idx, seq_indent + 1)
                items.append(val)
                continue
            has_kv = False
            try:
                k, v = _split_key_value(rest)
                has_kv = True
            except ValueError:
                has_kv = False
            if has_kv:
                entry: Dict[str, Any] = {}
                item_map_indent = seq_indent + 2
                if v == "":
                    child, idx = parse_block(idx, item_map_indent + 1)
                    entry[k] = child
                else:
                    entry[k] = _parse_scalar(v)
                if idx < len(tokens) and tokens[idx][0] >= item_map_indent:
                    sibling_indent = tokens[idx][0]
                    while idx < len(tokens) and tokens[idx][0] == sibling_indent:
                        s_text = tokens[idx][1]
                        if s_text == "-" or s_text.startswith("- "):
                            break
                        sk, sv = _split_key_value(s_text)
                        if sk in entry:
                            raise ValueError(f"Duplicate YAML key: {sk}")
                        idx += 1
                        if sv == "":
                            child, idx = parse_block(idx, sibling_indent + 1)
                            entry[sk] = child
                        else:
                            entry[sk] = _parse_scalar(sv)
                items.append(entry)
            else:
                items.append(_parse_scalar(rest))
        return items, idx

    def parse_map(idx: int, map_indent: int) -> Tuple[Dict[str, Any], int]:
        mapping: Dict[str, Any] = {}
        while idx < len(tokens):
            indent, text_line = tokens[idx]
            if indent < map_indent:
                break
            if indent != map_indent:
                raise ValueError(f"Unexpected indentation ({indent} vs {map_indent}): {text_line!r}")
            if text_line == "-" or text_line.startswith("- "):
                break
            k, v = _split_key_value(text_line)
            if k in mapping:
                raise ValueError(f"Duplicate YAML key: {k}")
            idx += 1
            if v == "":
                child, idx = parse_block(idx, map_indent + 1)
                mapping[k] = child
            else:
                mapping[k] = _parse_scalar(v)
        return mapping, idx

    result, next_idx = parse_block(0, 0)
    if next_idx != len(tokens):
        raise ValueError(f"Unconsumed trailing YAML content at token {next_idx}: {tokens[next_idx]!r}")
    return result


def load_registry(path: Path) -> Dict[str, Any]:
    data = parse_yaml_stdlib(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Registry root must be a YAML mapping")
    return data


# ---------------------------------------------------------------------------
# Apache Ossie v0.3.0.dev0 Structural & Governance Validator
# ---------------------------------------------------------------------------

def get_agy_extension(metric: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for ext in metric.get("custom_extensions") or []:
        if isinstance(ext, dict) and ext.get("vendor_name") == "AGY_CERTIFIED":
            data = ext.get("data")
            if isinstance(data, dict):
                return data
    return None


def validate_ossie_structure(registry: Dict[str, Any], expected_min_metrics: int = 10) -> List[str]:
    errors: List[str] = []
    if "semantic_model" in registry:
        errors.append("Legacy 'semantic_model' wrapper found; Apache Ossie v0.3.0.dev0 requires flat root keys.")
    for key in ("version", "name", "description", "datasets", "metrics", "ai_context"):
        if key not in registry or registry[key] is None:
            errors.append(f"Missing required Apache Ossie root key: '{key}'")

    version = str(registry.get("version") or "")
    if not version.startswith("0.3."):
        errors.append(f"Expected Apache Ossie 0.3.x version, got '{version}'")

    datasets = registry.get("datasets") or []
    if not isinstance(datasets, list) or not datasets:
        errors.append("'datasets' must be a non-empty list")

    metrics = registry.get("metrics") or []
    if not isinstance(metrics, list) or len(metrics) < expected_min_metrics:
        errors.append(f"Expected at least {expected_min_metrics} certified metrics, found {len(metrics) if isinstance(metrics, list) else 0}")
    else:
        m_names = set()
        for m in metrics:
            mn = m.get("name")
            if not mn:
                errors.append("Metric missing 'name'")
                continue
            if mn in m_names:
                errors.append(f"Duplicate metric name: '{mn}'")
            m_names.add(mn)
            if not m.get("description"):
                errors.append(f"Metric '{mn}' missing 'description'")
            dialects = (m.get("expression") or {}).get("dialects") or []
            dialect_names = {d.get("dialect") for d in dialects if isinstance(d, dict) and d.get("expression")}
            if "ANSI_SQL" not in dialect_names or "PYTHON_STDLIB" not in dialect_names:
                errors.append(f"Metric '{mn}' must define both ANSI_SQL and PYTHON_STDLIB expression dialects")
            if not isinstance(m.get("ai_context"), dict) or not m["ai_context"].get("instructions"):
                errors.append(f"Metric '{mn}' missing structured 'ai_context.instructions'")
            ext = get_agy_extension(m)
            if ext is None:
                errors.append(f"Metric '{mn}' missing AGY_CERTIFIED custom_extension")
            else:
                if ext.get("tier") != "certified":
                    errors.append(f"Metric '{mn}' AGY_CERTIFIED tier must be 'certified'")
                for req_k in ("owner", "unit", "output_json_path", "tolerance", "null_policy"):
                    if req_k not in ext:
                        errors.append(f"Metric '{mn}' AGY_CERTIFIED missing '{req_k}'")

    return errors


# ---------------------------------------------------------------------------
# Deterministic Parity Verification Against verify_etf_metrics.py & tax_rules.yaml
# ---------------------------------------------------------------------------

def _close(a: Optional[float], b: Optional[float], tol: float) -> bool:
    if a is None or b is None:
        return False
    return math.isclose(float(a), float(b), abs_tol=tol)


def verify_etf_parity(
    registry: Dict[str, Any],
    voo_raw: Dict[str, Any],
    voo_mkt: Dict[str, Any],
    hk_raw: Dict[str, Any],
    hk_mkt: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Verify every certified metric in metrics_registry.yaml matches verify_etf_metrics.py."""
    import verify_etf_metrics as vem  # noqa: E402

    tax_rules = vem.load_tax_rules()
    voo_res = vem.verify_etf(
        voo_raw,
        voo_mkt,
        portfolio={"holdings": [{"symbol": "AAPL", "weight_pct": 10.0}, {"symbol": "MSFT", "weight_pct": 10.0}]},
    )
    hk_res = vem.verify_etf(hk_raw, hk_mkt)

    # Synthetic Irish UCITS Physical case derived from VOO inputs to verify 15% WHT path
    ucits_raw = dict(voo_raw)
    ucits_raw["ticker"] = "CSPX.L"
    ucits_raw["domicile"] = "IE_UCITS_PHYSICAL"
    ucits_raw["expense_ratio_pct"] = 0.07
    ucits_res = vem.verify_etf(ucits_raw, voo_mkt)

    # Synthetic 3x Leveraged ETF case to verify volatility decay formula
    lev_raw = {
        "ticker": "TQQQ",
        "name": "3x Leveraged Sample",
        "market": "US",
        "domicile": "US",
        "archetype": "leveraged_inverse",
        "structure": "leveraged_3x",
        "expense_ratio_pct": 0.88,
        "leverage_factor": 3.0,
        "holdings": [],
    }
    lev_mkt = {"trailing_yield_pct": 0.5, "annualized_volatility_pct": 60.0, "aum_usd_m": 20000.0}
    lev_res = vem.verify_etf(lev_raw, lev_mkt)

    metrics_by_name = {m["name"]: m for m in registry.get("metrics") or []}
    checks: List[Dict[str, Any]] = []
    failures: List[str] = []

    def record(name: str, passed: bool, detail: str) -> None:
        checks.append({"metric": name, "passed": passed, "detail": detail})
        if not passed:
            failures.append(f"{name}: {detail}")

    # 1. hk_dividend_withholding_rate_pct (30% US vs 15% IE UCITS Physical vs 0% IE Synthetic vs 0% HK)
    ext = get_agy_extension(metrics_by_name["hk_dividend_withholding_rate_pct"]) or {}
    reg_rates = ext.get("domicile_rates_pct") or {}
    tax_dom = tax_rules.get("domicile_tax_rules") or {}
    rates_ok = True
    for dom, exp_pct in reg_rates.items():
        rule_rate = float(tax_dom[dom]["hk_dividend_withholding_rate"]) * 100.0
        if not _close(float(exp_pct), rule_rate, float(ext["tolerance"])):
            rates_ok = False
    rates_ok = rates_ok and (
        _close(voo_res["hk_after_tax_tco"]["effective_withholding_rate_pct"], float(reg_rates["US"]), 0.01)
        and _close(ucits_res["hk_after_tax_tco"]["effective_withholding_rate_pct"], float(reg_rates["IE_UCITS_PHYSICAL"]), 0.01)
        and _close(hk_res["hk_after_tax_tco"]["effective_withholding_rate_pct"], float(reg_rates["HK"]), 0.01)
    )
    record("hk_dividend_withholding_rate_pct", rates_ok, f"US={voo_res['hk_after_tax_tco']['effective_withholding_rate_pct']}%, IE={ucits_res['hk_after_tax_tco']['effective_withholding_rate_pct']}%, HK={hk_res['hk_after_tax_tco']['effective_withholding_rate_pct']}%")

    # 2. hk_annual_tax_drag_pct
    ext = get_agy_extension(metrics_by_name["hk_annual_tax_drag_pct"]) or {}
    tol = float(ext["tolerance"])
    drag_ok = True
    for label, res in (("US", voo_res), ("IE", ucits_res), ("HK", hk_res)):
        y = res["hk_after_tax_tco"]["trailing_yield_pct"] or 0.0
        wh = res["hk_after_tax_tco"]["effective_withholding_rate_pct"] / 100.0
        exp = round(y * wh, 3)
        act = res["hk_after_tax_tco"]["annual_tax_drag_pct"]
        drag_ok = drag_ok and _close(exp, act, tol)
    record("hk_annual_tax_drag_pct", drag_ok, f"US={voo_res['hk_after_tax_tco']['annual_tax_drag_pct']}%, IE={ucits_res['hk_after_tax_tco']['annual_tax_drag_pct']}%, HK={hk_res['hk_after_tax_tco']['annual_tax_drag_pct']}%")

    # 3. extra_tracking_leak_pct
    ext = get_agy_extension(metrics_by_name["extra_tracking_leak_pct"]) or {}
    tol = float(ext["tolerance"])
    leak_ok = True
    for res in (voo_res, hk_res):
        td = res["cost_and_tracking"]["tracking_diff_3y_pct"]
        if td is None:
            td = res["cost_and_tracking"]["tracking_diff_1y_pct"]
        er = res["cost_and_tracking"]["expense_ratio_pct"]
        exp = round(max(0.0, -(td + er)), 3) if (td is not None and er is not None) else 0.0
        act = res["cost_and_tracking"]["extra_tracking_leak_pct"]
        leak_ok = leak_ok and _close(exp, act, tol)
    record("extra_tracking_leak_pct", leak_ok, f"VOO={voo_res['cost_and_tracking']['extra_tracking_leak_pct']}%, 2800.HK={hk_res['cost_and_tracking']['extra_tracking_leak_pct']}%")

    # 4. hk_after_tax_tco_pct
    ext = get_agy_extension(metrics_by_name["hk_after_tax_tco_pct"]) or {}
    tol = float(ext["tolerance"])
    tco_ok = True
    for res in (voo_res, ucits_res, hk_res):
        er = res["cost_and_tracking"]["expense_ratio_pct"]
        drag = res["hk_after_tax_tco"]["annual_tax_drag_pct"]
        leak = res["cost_and_tracking"]["extra_tracking_leak_pct"]
        exp = round(er + drag + leak, 3)
        act = res["hk_after_tax_tco"]["hk_after_tax_tco_pct"]
        tco_ok = tco_ok and _close(exp, act, tol)
    record("hk_after_tax_tco_pct", tco_ok, f"VOO={voo_res['hk_after_tax_tco']['hk_after_tax_tco_pct']}%, CSPX.L={ucits_res['hk_after_tax_tco']['hk_after_tax_tco_pct']}%, 2800.HK={hk_res['hk_after_tax_tco']['hk_after_tax_tco_pct']}%")

    # 5. us_estate_tax_exposure_contract
    ext = get_agy_extension(metrics_by_name["us_estate_tax_exposure_contract"]) or {}
    est_ok = (
        voo_res["hk_after_tax_tco"]["us_estate_tax_exposed"] is True
        and voo_res["hk_after_tax_tco"]["us_estate_exemption_usd"] == int(ext["us_exemption_usd"])
        and ucits_res["hk_after_tax_tco"]["us_estate_tax_exposed"] is False
        and hk_res["hk_after_tax_tco"]["us_estate_tax_exposed"] is False
    )
    record("us_estate_tax_exposure_contract", est_ok, f"US_exposed={voo_res['hk_after_tax_tco']['us_estate_tax_exposed']}, exemption={voo_res['hk_after_tax_tco']['us_estate_exemption_usd']}")

    # 6-8. hhi_concentration, effective_holdings_count, top10_weight_pct
    voo_weights = sorted([float(h["weight_pct"]) for h in voo_raw["holdings"]], reverse=True)
    exp_hhi = round(sum((w / 100.0) ** 2 for w in voo_weights), 5)
    exp_eff = round(1.0 / exp_hhi, 1)
    exp_top10 = round(sum(voo_weights[:10]), 2)
    record("hhi_concentration", _close(exp_hhi, voo_res["concentration"]["hhi"], float(get_agy_extension(metrics_by_name["hhi_concentration"])["tolerance"])), f"expected={exp_hhi}, actual={voo_res['concentration']['hhi']}")
    record("effective_holdings_count", _close(exp_eff, voo_res["concentration"]["effective_holdings"], float(get_agy_extension(metrics_by_name["effective_holdings_count"])["tolerance"])), f"expected={exp_eff}, actual={voo_res['concentration']['effective_holdings']}")
    record("top10_weight_pct", _close(exp_top10, voo_res["concentration"]["top10_weight_pct"], float(get_agy_extension(metrics_by_name["top10_weight_pct"])["tolerance"])), f"expected={exp_top10}, actual={voo_res['concentration']['top10_weight_pct']}")

    # 9. pairwise_portfolio_overlap_pct
    ext = get_agy_extension(metrics_by_name["pairwise_portfolio_overlap_pct"]) or {}
    w_map = {str(h["symbol"]).upper(): float(h["weight_pct"]) for h in voo_raw["holdings"]}
    exp_ov = round(min(w_map["AAPL"], 10.0) + min(w_map["MSFT"], 10.0), 2)
    act_ov = voo_res["overlap"]["overlap_pct"]
    record("pairwise_portfolio_overlap_pct", _close(exp_ov, act_ov, float(ext["tolerance"])), f"expected={exp_ov}, actual={act_ov}")

    # 10. leveraged_volatility_decay_est_pct
    ext = get_agy_extension(metrics_by_name["leveraged_volatility_decay_est_pct"]) or {}
    b = 3.0
    sigma = (60.0 / 100.0) / abs(b)
    exp_decay = round(0.5 * b * (b - 1.0) * (sigma ** 2) * 100.0, 2)
    act_decay = (lev_res.get("performance_and_risk") or {}).get("leveraged_est_annual_vol_decay_pct")
    record("leveraged_volatility_decay_est_pct", _close(exp_decay, act_decay, float(ext["tolerance"])), f"expected={exp_decay}, actual={act_decay}")

    return checks, failures


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Apache Ossie metrics_registry.yaml for agy-etf.")
    parser.add_argument("--registry", default=str(SCRIPT_DIR / "metrics_registry.yaml"))
    parser.add_argument("--check-fixtures", action="store_true", help="Run formula parity checks against offline fixtures.")
    args = parser.parse_args(argv)

    registry = load_registry(Path(args.registry))
    errors = validate_ossie_structure(registry, expected_min_metrics=10)
    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1

    print(f"[OK] Apache Ossie v{registry['version']} structure valid ({len(registry['metrics'])} certified metrics)")

    if args.check_fixtures:
        tests_dir = REPO_ROOT / "tests"
        voo_raw = json.loads((tests_dir / "sample_us_voo.json").read_text(encoding="utf-8"))
        voo_mkt = json.loads((tests_dir / "sample_us_voo_market.json").read_text(encoding="utf-8"))
        hk_raw = json.loads((tests_dir / "sample_hk_2800.json").read_text(encoding="utf-8"))
        hk_mkt = json.loads((tests_dir / "sample_hk_2800_market.json").read_text(encoding="utf-8"))
        checks, failures = verify_etf_parity(registry, voo_raw, voo_mkt, hk_raw, hk_mkt)
        for chk in checks:
            tag = "PASS" if chk["passed"] else "FAIL"
            print(f"  [{tag}] {chk['metric']} — {chk['detail']}")
        if failures:
            print(f"[FAIL] {len(failures)} parity check(s) failed.", file=sys.stderr)
            return 1
        print(f"[OK] All {len(checks)} certified metric parity checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
