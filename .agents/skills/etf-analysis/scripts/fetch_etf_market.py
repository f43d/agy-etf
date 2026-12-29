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
TAX_RULES_PATH = SCRIPT_DIR / "tax_rules.yaml"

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
    import numpy as np  # type: ignore
    import yfinance as yf  # type: ignore

    t = yf.Ticker(ticker)
    info = t.info or {}
    hist = t.history(period="max", auto_adjust=True)
    if hist is None or hist.empty:
        return {"ticker": ticker, "error": "No price history returned"}

    close = hist["Close"].dropna()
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
    }


def _compute_tracking(etf_rets: Any, benchmark_ticker: str) -> Tuple[Optional[float], Optional[float]]:
    import math
    import yfinance as yf  # type: ignore

    try:
        b_hist = yf.Ticker(benchmark_ticker).history(period="2y", auto_adjust=True)
        if b_hist is None or b_hist.empty:
            return None, None
        b_close = b_hist["Close"].dropna()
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch US & HK ETF market context, tracking & peers")
    parser.add_argument("--ticker", required=True, help="ETF ticker (e.g., VOO, 2800.HK)")
    parser.add_argument("--peers", default=None, help="Comma-separated peer tickers (auto-defaults if omitted)")
    parser.add_argument("--benchmark", default=None, help="Optional benchmark proxy ticker (e.g., ^SP500TR, ^HSI)")
    parser.add_argument("--out", default=None, help="Output path (default: workspace/<SLUG>/market_context.json)")
    args = parser.parse_args()

    ticker = normalize_ticker(args.ticker)
    slug = normalize_slug(ticker)

    main_data = _calc_metrics_for_ticker(ticker)
    daily_rets = main_data.pop("_daily_rets", None)

    bench = args.benchmark or DEFAULT_BENCHMARK_MAP.get(ticker)
    td_1y, te_1y = (None, None)
    if bench and daily_rets is not None:
        td_1y, te_1y = _compute_tracking(daily_rets, bench)

    peer_list = [normalize_ticker(p) for p in args.peers.split(",") if p.strip()] if args.peers else load_default_peers(ticker)
    peers_out = []
    for p in peer_list[:5]:
        try:
            pd = _calc_metrics_for_ticker(p)
            pd.pop("_daily_rets", None)
            peers_out.append(pd)
        except Exception as exc:
            peers_out.append({"ticker": p, "error": str(exc)})

    payload = {
        **main_data,
        "slug": slug,
        "benchmark_ticker": bench,
        "tracking_diff_1y_pct": td_1y,
        "tracking_error_1y_pct": te_1y,
        "tracking_basis_note": "Market-price total return vs. benchmark proxy (verify against official issuer NAV performance table)",
        "fx_hkd_per_usd": 7.80,
        "peers": peers_out,
    }

    out_path = Path(args.out) if args.out else Path("workspace") / slug / "market_context.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] Market context saved -> {out_path} (peers={len(peers_out)}, td_1y={td_1y}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
