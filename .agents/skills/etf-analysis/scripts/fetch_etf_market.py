#!/usr/bin/env python3
"""
US & HK ETF Market, Benchmark Tracking Difference, Stress Drawdown & Peer Fetcher

Fetches:
- Latest price, 1Y & 3Y annualized total return, annualized volatility, ADDV
- Benchmark total-return proxy comparison (Tracking Difference & Tracking Error)
- Historical stress-period drawdowns (2020 COVID shock, 2022 rate shock, max drawdown)
- Direct peer comparison metrics (auto-loading UCITS/HK peers from tax_rules.yaml)
- HKD/USD FX rate and US 10Y Treasury risk-free yield

Usage:
  uv run --python 3.12 --with yfinance --with requests \
    python3 scripts/fetch_etf_market.py --ticker VOO --peers IVV,SPY,CSPX.L
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import data_guard  # noqa: E402

TAX_RULES_PATH = SCRIPT_DIR / "tax_rules.yaml"
CALENDARS_DIR = SCRIPT_DIR / "calendars"
FX_HKD_FALLBACK = 7.80

VENUE_CALENDAR_FILES: Dict[str, str] = {
    "NYSE": "nyse.csv",
    "HKEX": "hkex.csv",
    "LSE": "lse.csv",
}

DEFAULT_BENCHMARK_MAP: Dict[str, str] = {
    "VOO": "^SP500TR",
    "SPY": "^SP500TR",
    "IVV": "^SP500TR",
    "CSPX.L": "^SP500TR",
    "QQQ": "^NDX",
    "QQQM": "^NDX",
    "2800.HK": "^HSI",
    "2828.HK": "^HSCE",
}


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def normalize_ticker(raw_ticker: str) -> str:
    t = raw_ticker.upper().strip()
    if re.fullmatch(r"\d{4,5}", t):
        return f"{t.zfill(4)}.HK"
    return t


def resolve_venue(ticker: str) -> str:
    t = ticker.upper().strip()
    if t.endswith(".HK"):
        return "HKEX"
    if t.endswith(".L"):
        return "LSE"
    return "NYSE"


def resolve_calendar_path(venue: str) -> Optional[Path]:
    fname = VENUE_CALENDAR_FILES.get(venue.upper().strip())
    if not fname:
        return None
    p = CALENDARS_DIR / fname
    return p if p.exists() else None


def _parse_now_utc(raw: Optional[str]) -> dt.datetime:
    if not raw:
        return dt.datetime.now(dt.timezone.utc)
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _to_jsonable(val: Any) -> Any:
    if val is None:
        return None
    try:
        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
            return None
        if hasattr(val, "item"):
            val = val.item()
            if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                return None
    except Exception:
        pass
    if isinstance(val, (str, int, float, bool)):
        return val
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _serialize_history_snapshot(ticker: str, hist: Any) -> Tuple[bytes, str, int]:
    """Convert raw yfinance history return value into bytes + content_type + row_count."""
    if hist is None:
        return b"", "application/json", 0
    if isinstance(hist, (bytes, bytearray)):
        raw_b = bytes(hist)
        ct = "text/html" if b"<html" in raw_b[:512].lower() or b"<!doctype html" in raw_b[:512].lower() else "application/json"
        return raw_b, ct, 0
    if isinstance(hist, str):
        raw_b = hist.encode("utf-8")
        ct = "text/html" if "<html" in hist[:512].lower() or "<!doctype html" in hist[:512].lower() else "application/json"
        return raw_b, ct, 0

    if not hasattr(hist, "empty") or not hasattr(hist, "columns"):
        return json.dumps({"ticker": ticker, "raw": str(hist)}).encode("utf-8"), "application/json", 0

    if hist.empty:
        return b"[]", "application/json", 0

    row_count = int(len(hist))
    cols = [str(c) for c in hist.columns]
    last_idx = hist.index[-1]
    as_of_str = last_idx.strftime("%Y-%m-%d") if hasattr(last_idx, "strftime") else str(last_idx)[:10]

    latest_record: Dict[str, Any] = {
        "ticker": ticker,
        "as_of": as_of_str,
        "row_count": row_count,
    }
    for col in cols:
        val = hist[col].iloc[-1]
        latest_record[col] = _to_jsonable(val)

    return json.dumps(latest_record, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", row_count


def _fetch_fx_hkd_per_usd() -> Tuple[float, bool, Optional[str]]:
    """Fetch live HKD=X FX rate via yfinance; fall back to 7.80 with fx_is_fallback=True on error."""
    try:
        import yfinance as yf  # type: ignore

        fx_hist = yf.Ticker("HKD=X").history(period="5d", auto_adjust=False)
        if fx_hist is None or not hasattr(fx_hist, "empty") or fx_hist.empty or "Close" not in fx_hist.columns:
            return FX_HKD_FALLBACK, True, "empty_or_missing_close_fx_history"
        close_s = fx_hist["Close"].dropna()
        if close_s.empty:
            return FX_HKD_FALLBACK, True, "no_valid_fx_close"
        val = float(close_s.iloc[-1])
        if math.isnan(val) or math.isinf(val) or val <= 0:
            return FX_HKD_FALLBACK, True, f"invalid_fx_value:{val}"
        return round(val, 4), False, None
    except Exception as exc:
        return FX_HKD_FALLBACK, True, f"{type(exc).__name__}:{exc}"


def load_default_peers(ticker: str) -> List[str]:
    if not TAX_RULES_PATH.exists():
        return []
    rules = json.loads(TAX_RULES_PATH.read_text(encoding="utf-8"))
    return rules.get("us_to_ucits_peers", {}).get(ticker) or rules.get("hk_default_peers", {}).get(ticker) or []


def _window_drawdown(close_series: Any, start: str, end: str) -> Optional[float]:
    try:
        sub = close_series.loc[start:end].dropna()
        if len(sub) < 5:
            return None
        roll_max = sub.cummax()
        dd = (sub / roll_max - 1.0).min()
        return round(float(dd) * 100.0, 2)
    except Exception:
        return None


def _calc_metrics_for_ticker(ticker: str) -> Dict[str, Any]:
    import yfinance as yf  # type: ignore

    t = yf.Ticker(ticker)
    try:
        info = t.info or {}
    except Exception:
        info = {}
    if not isinstance(info, dict):
        info = {}

    hist = t.history(period="max", auto_adjust=True)
    raw_bytes, content_type, row_count = _serialize_history_snapshot(ticker, hist)
    validation = data_guard.validate_payload_and_schema(
        raw_bytes=raw_bytes,
        content_type=content_type,
        required_fields=("Close",),
    )

    if not validation["is_valid"] or hist is None or not hasattr(hist, "empty") or hist.empty or "Close" not in hist.columns:
        err_msg = "; ".join(validation["errors"]) if validation["errors"] else "No price history returned"
        return {
            "ticker": ticker,
            "error": err_msg,
            "_raw_bytes": raw_bytes,
            "_content_type": content_type,
            "_row_count": row_count,
            "_validation": validation,
        }

    close = hist["Close"].dropna()
    if close.empty:
        validation = {
            "is_valid": False,
            "errors": ["empty_close_series"],
            "error_sample": data_guard.redact_secrets(raw_bytes[:240].decode("utf-8", errors="replace")),
            "parsed": validation.get("parsed"),
        }
        return {
            "ticker": ticker,
            "error": "empty_close_series",
            "_raw_bytes": raw_bytes,
            "_content_type": content_type,
            "_row_count": row_count,
            "_validation": validation,
        }

    if getattr(close.index, "tz", None) is not None:
        close.index = close.index.tz_localize(None)
    latest_price = round(float(close.iloc[-1]), 4)
    as_of = close.index[-1].strftime("%Y-%m-%d")

    # 1Y and 3Y total return (adjusted close includes reinvested dividends)
    ret_1y = None
    if len(close) >= 252:
        ret_1y = round((float(close.iloc[-1]) / float(close.iloc[-252]) - 1.0) * 100.0, 2)
    ret_3y_ann = None
    if len(close) >= 756:
        ret_3y_ann = round(((float(close.iloc[-1]) / float(close.iloc[-756])) ** (1.0 / 3.0) - 1.0) * 100.0, 2)

    daily_rets = close.pct_change().dropna()
    ann_vol = round(float(daily_rets.tail(252).std() * math.sqrt(252)) * 100.0, 2) if len(daily_rets) >= 30 else None
    max_dd = round(float((close / close.cummax() - 1.0).min()) * 100.0, 2)

    # 30-day average daily dollar volume (in local currency millions)
    addv_local_m = None
    if "Volume" in hist.columns and len(hist) >= 10:
        tail = hist.tail(30)
        addv_local_m = round(float((tail["Close"] * tail["Volume"]).mean()) / 1e6, 2)

    er_raw = info.get("netExpenseRatio") if info.get("netExpenseRatio") is not None else info.get("annualReportExpenseRatio")
    er_pct = None
    if er_raw is not None:
        ef = float(er_raw)
        er_pct = round(ef * 100.0, 4) if ef < 0.25 else round(ef, 4)

    ty = info.get("yield")
    trailing_yield_pct = round(float(ty) * 100.0, 2) if ty is not None else None

    return {
        "ticker": ticker,
        "name": info.get("longName") or info.get("shortName") or ticker,
        "currency": info.get("currency") or ("HKD" if ticker.endswith(".HK") else "USD"),
        "as_of": as_of,
        "latest_price": latest_price,
        "aum_local_m": round(float(info["totalAssets"]) / 1e6, 2) if info.get("totalAssets") else None,
        "expense_ratio_pct": er_pct,
        "trailing_yield_pct": trailing_yield_pct,
        "avg_daily_dollar_volume_local_m": addv_local_m,
        "total_return_1y_pct": ret_1y,
        "total_return_3y_ann_pct": ret_3y_ann,
        "annualized_volatility_pct": ann_vol,
        "max_drawdown_pct": max_dd,
        "drawdown_2020_covid_pct": _window_drawdown(close, "2020-02-01", "2020-04-30"),
        "drawdown_2022_rate_shock_pct": _window_drawdown(close, "2022-01-01", "2022-12-31"),
        "_daily_rets": daily_rets.tail(252),
        "_raw_bytes": raw_bytes,
        "_content_type": content_type,
        "_row_count": row_count,
        "_validation": validation,
    }


def _compute_tracking(etf_rets: Any, benchmark_ticker: str) -> Tuple[Optional[float], Optional[float]]:
    import yfinance as yf  # type: ignore

    try:
        b_hist = yf.Ticker(benchmark_ticker).history(period="2y", auto_adjust=True)
        if b_hist is None or not hasattr(b_hist, "empty") or b_hist.empty or "Close" not in b_hist.columns:
            return None, None
        b_close = b_hist["Close"].dropna()
        if getattr(b_close.index, "tz", None) is not None:
            b_close.index = b_close.index.tz_localize(None)
        b_rets = b_close.pct_change().dropna()
        joined = etf_rets.rename("etf").to_frame().join(b_rets.rename("bench"), how="inner").tail(252)
        if len(joined) < 60:
            return None, None
        etf_cum = float((1.0 + joined["etf"]).prod() - 1.0) * 100.0
        bench_cum = float((1.0 + joined["bench"]).prod() - 1.0) * 100.0
        td_1y = round(etf_cum - bench_cum, 3)
        te_1y = round(float((joined["etf"] - joined["bench"]).std() * math.sqrt(252)) * 100.0, 3)
        return td_1y, te_1y
    except Exception:
        return None, None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch US & HK ETF market context, tracking & peers")
    parser.add_argument("--ticker", required=True, help="ETF ticker (e.g., VOO, 2800.HK, CSPX.L)")
    parser.add_argument("--peers", default=None, help="Comma-separated peer tickers (auto-defaults if omitted)")
    parser.add_argument("--benchmark", default=None, help="Optional benchmark proxy ticker (e.g., ^SP500TR, ^HSI)")
    parser.add_argument("--out", default=None, help="Output path (default: workspace/<SLUG>/market_context.json)")
    parser.add_argument("--raw-dir", default="data/raw", help="Immutable raw snapshot directory (default: data/raw)")
    parser.add_argument("--now-utc", default=None, help="Optional ISO-8601 UTC timestamp for deterministic freshness checks")
    parser.add_argument("--allow-degraded", action="store_true", help="Exit 0 even if freshness or schema gate fails")
    args = parser.parse_args(argv)

    ticker = normalize_ticker(args.ticker)
    slug = normalize_slug(ticker)
    venue = resolve_venue(ticker)
    cal_path = resolve_calendar_path(venue)
    now_utc = _parse_now_utc(args.now_utc)
    expected_as_of, cal_quality = data_guard.compute_expected_as_of(
        now_utc=now_utc,
        venue=venue,
        calendar_path=cal_path,
    )

    main_data = _calc_metrics_for_ticker(ticker)
    daily_rets = main_data.pop("_daily_rets", None)
    raw_bytes = main_data.pop("_raw_bytes", b"")
    content_type = main_data.pop("_content_type", "application/json")
    row_count = int(main_data.pop("_row_count", 0))
    validation = main_data.pop("_validation", {"is_valid": False, "errors": ["missing_validation"]})

    actual_as_of = main_data.get("as_of")
    primary_ok = bool(validation.get("is_valid")) and (actual_as_of is not None) and ("error" not in main_data)

    # Save immutable raw snapshot under POSIX flock (Drill D)
    raw_dir = Path(args.raw_dir)
    snap_as_of = actual_as_of or expected_as_of or "unknown"
    lock_path = raw_dir / snap_as_of / f"{slug}.lock"
    with data_guard.acquire_snapshot_lock(lock_path):
        snap_meta = data_guard.save_immutable_snapshot(
            raw_dir=raw_dir,
            as_of=snap_as_of,
            source_name=f"yfinance_{slug}",
            raw_bytes=raw_bytes,
            http_status=200 if primary_ok else 502,
            url=f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
            headers={"Accept": content_type, "User-Agent": "agy-etf/phase1"},
            fetched_utc=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    # Live HKD=X FX fetch with explicit fallback flag
    fx_rate, fx_is_fallback, fx_err = _fetch_fx_hkd_per_usd()

    # Build quality checks
    quality_checks: List[Dict[str, Any]] = [
        {
            "name": "primary_payload_and_schema",
            "passed": bool(validation.get("is_valid")),
            "errors": validation.get("errors", []),
            "error_sample": validation.get("error_sample"),
        },
        {
            "name": "primary_non_empty_history",
            "passed": row_count > 0 and actual_as_of is not None,
            "row_count": row_count,
            "actual_as_of": actual_as_of,
        },
        {
            "name": "fx_hkd_per_usd",
            "passed": True,
            "fx_hkd_per_usd": fx_rate,
            "fx_is_fallback": fx_is_fallback,
            "fallback_reason": fx_err,
        },
    ]
    quality_errors = sum(1 for c in quality_checks if not c.get("passed", False))

    freshness = data_guard.evaluate_freshness(
        actual_as_of=actual_as_of,
        expected_as_of=expected_as_of,
        core_refresh_ok=primary_ok,
        required_field_coverage=1.0 if primary_ok else 0.0,
        min_coverage=0.95,
        quality_errors=quality_errors,
    )

    bench = args.benchmark or DEFAULT_BENCHMARK_MAP.get(ticker)
    td_1y, te_1y = (None, None)
    if primary_ok and bench and daily_rets is not None:
        td_1y, te_1y = _compute_tracking(daily_rets, bench)

    peer_list = [normalize_ticker(p) for p in args.peers.split(",") if p.strip()] if args.peers else load_default_peers(ticker)
    peers_out = []
    if primary_ok:
        for p in peer_list[:5]:
            try:
                pd_item = _calc_metrics_for_ticker(p)
                for priv in ("_daily_rets", "_raw_bytes", "_content_type", "_row_count", "_validation"):
                    pd_item.pop(priv, None)
                peers_out.append(pd_item)
            except Exception as exc:
                peers_out.append({"ticker": p, "error": str(exc)})

    payload = {
        **main_data,
        "slug": slug,
        "venue": venue,
        "expected_as_of": expected_as_of,
        "freshness_status": freshness["status"],
        "benchmark_ticker": bench,
        "tracking_diff_1y_pct": td_1y,
        "tracking_error_1y_pct": te_1y,
        "tracking_basis_note": "Market-price total return vs. benchmark proxy (verify against official issuer NAV performance table)",
        "fx_hkd_per_usd": fx_rate,
        "fx_is_fallback": fx_is_fallback,
        "peers": peers_out,
    }

    out_path = Path(args.out) if args.out else Path("workspace") / slug / "market_context.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data_guard._atomic_write_json(out_path, payload)

    manifest_path, quality_path = data_guard.write_manifest_and_quality(
        out_dir=out_path.parent,
        as_of=snap_as_of,
        input_artifacts=[snap_meta],
        row_count=row_count,
        symbol_count=1 + len(peers_out),
        freshness=freshness,
        quality_checks=quality_checks,
        calendar_quality=cal_quality,
        extra={
            "ticker": ticker,
            "slug": slug,
            "venue": venue,
            "fx_hkd_per_usd": fx_rate,
            "fx_is_fallback": fx_is_fallback,
            "allow_degraded": bool(args.allow_degraded),
        },
    )

    if not freshness["passed"] and not args.allow_degraded:
        print(
            f"[BLOCKED] Data gate blocked for {ticker} ({venue}): "
            f"status={freshness['status']}, reasons={freshness['reasons']} "
            f"(manifest={manifest_path}, quality={quality_path})",
            file=sys.stderr,
        )
        return data_guard.EXIT_DATA_GATE_BLOCKED

    tag = "[WARN/DEGRADED]" if not freshness["passed"] else "[OK]"
    print(
        f"{tag} Market context saved -> {out_path} "
        f"(venue={venue}, as_of={actual_as_of}, expected={expected_as_of}, "
        f"fx={fx_rate}, fx_fallback={fx_is_fallback}, peers={len(peers_out)}, td_1y={td_1y}%)"
    )
    return data_guard.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
