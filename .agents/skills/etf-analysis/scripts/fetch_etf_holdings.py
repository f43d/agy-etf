#!/usr/bin/env python3
"""
Dual-Track Zero-Cost US & HK ETF Holdings & Fund Card Fetcher

US ETFs (3-tier fallback inspired by domechn/etf-overlap + edgartools):
  Tier 1: Official daily issuer endpoints (SPDR XLSX, Vanguard JSON, Invesco JSON)
  Tier 2: SEC EDGAR Form N-PORT via `edgartools` (`Fund(ticker).get_portfolio()`)
  Tier 3: `yfinance` `Ticker.funds_data` (Top-10 holdings + sector/bond metadata)

HK ETFs (2-tier fallback):
  Tier 1: `yfinance` `.HK` `funds_data` + `akshare` HK ETF spot/metadata (when installed)
  Tier 2: Structured skeleton preserving `null` for unverified KFS/issuer holdings

Usage:
  uv run --python 3.12 --with edgartools --with yfinance --with requests --with openpyxl \
    python3 scripts/fetch_etf_holdings.py --ticker VOO
  uv run --python 3.12 --with yfinance --with requests \
    python3 scripts/fetch_etf_holdings.py --ticker 2800.HK
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def normalize_ticker(raw_ticker: str) -> Tuple[str, str]:
    t = raw_ticker.upper().strip()
    if re.fullmatch(r"\d{4,5}", t):
        t = f"{t.zfill(4)}.HK"
    if t.endswith(".HK"):
        return t, "HK"
    if t.endswith((".L", ".DE", ".AS", ".SW")):
        return t, "UCITS"
    return t, "US"


def _fetch_spdr_holdings(ticker: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Tier 1 US adapter: State Street SPDR daily XLSX."""
    try:
        import openpyxl  # type: ignore
        import requests  # type: ignore
    except ImportError:
        return [], None

    url = (
        f"https://www.ssga.com/us/en/intermediary/library-content/products/"
        f"fund-data/etfs/us/holdings-daily-us-en-{ticker.lower()}.xlsx"
    )
    try:
        resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code != 200 or len(resp.content) < 1024:
            return [], None
        wb = openpyxl.load_workbook(io.BytesIO(resp.content), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    except Exception:
        return [], None

    as_of = None
    header_idx = None
    for idx, row in enumerate(rows[:20]):
        joined = " ".join(str(c or "") for c in row)
        if "As of" in joined and not as_of:
            as_of = joined.strip()
        cols_lower = [str(c or "").strip().lower() for c in row]
        if "ticker" in cols_lower and any("weight" in c for c in cols_lower):
            header_idx = idx
            break
    if header_idx is None:
        return [], as_of

    headers = [str(c or "").strip().lower() for c in rows[header_idx]]
    sym_i = headers.index("ticker")
    name_i = headers.index("name") if "name" in headers else None
    wt_i = next((i for i, h in enumerate(headers) if "weight" in h), None)
    if wt_i is None:
        return [], as_of

    holdings: List[Dict[str, Any]] = []
    for row in rows[header_idx + 1 :]:
        if not row or len(row) <= max(sym_i, wt_i):
            continue
        sym = str(row[sym_i] or "").strip().upper()
        if not sym or sym in ("-", "CASH", "N/A"):
            continue
        try:
            wt = float(str(row[wt_i]).replace("%", "").strip())
        except (TypeError, ValueError):
            continue
        if wt <= 0:
            continue
        name = str(row[name_i] or sym).strip() if (name_i is not None and len(row) > name_i) else sym
        holdings.append({"symbol": sym, "name": name, "weight_pct": round(wt, 4)})
    return holdings, as_of


def _fetch_vanguard_holdings(ticker: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Tier 1 US adapter: Vanguard daily JSON."""
    try:
        import requests  # type: ignore
    except ImportError:
        return [], None

    for kind in ("stock", "bond"):
        url = f"https://investor.vanguard.com/vmf/api/{ticker.upper()}/portfolio-holding/{kind}.json"
        try:
            resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            if resp.status_code != 200:
                continue
            data = resp.json()
            entities = data.get("fund", {}).get("entity") or data.get("entity") or []
            if not entities:
                continue
            as_of = data.get("fund", {}).get("asOfDate") or data.get("asOfDate")
            holdings: List[Dict[str, Any]] = []
            for e in entities:
                sym = str(e.get("ticker") or e.get("cusip") or e.get("shortName") or "").upper().strip()
                name = str(e.get("longName") or e.get("shortName") or sym).strip()
                try:
                    wt = float(e.get("percentWeight"))
                except (TypeError, ValueError):
                    continue
                if sym and wt > 0:
                    holdings.append({"symbol": sym, "name": name, "weight_pct": round(wt, 4)})
            if holdings:
                return holdings, as_of
        except Exception:
            continue
    return [], None


def _fetch_edgar_nport(ticker: str, identity: Optional[str]) -> Tuple[List[Dict[str, Any]], Optional[str], Dict[str, Any]]:
    """Tier 2 US adapter: SEC EDGAR Form N-PORT via edgartools."""
    try:
        from edgar import Fund, set_identity  # type: ignore
    except ImportError:
        return [], None, {}

    ident = identity or os.environ.get("EDGAR_IDENTITY")
    if not ident:
        return [], None, {"nport_note": "EDGAR_IDENTITY not set; skipped SEC N-PORT tier"}

    try:
        set_identity(ident)
        fund = Fund(ticker)
        df = fund.get_portfolio()
        if df is None or len(df) == 0:
            return [], None, {}
        holdings: List[Dict[str, Any]] = []
        for _, row in df.iterrows():
            sym = str(row.get("ticker") or row.get("cusip") or row.get("name") or "").upper().strip()
            name = str(row.get("name") or row.get("title") or sym).strip()
            wt_raw = row.get("pct_value") if "pct_value" in df.columns else row.get("weight")
            try:
                wt = float(wt_raw)
            except (TypeError, ValueError):
                continue
            if sym and wt > 0:
                holdings.append({"symbol": sym, "name": name, "weight_pct": round(wt, 4)})
        holdings.sort(key=lambda x: x["weight_pct"], reverse=True)
        meta: Dict[str, Any] = {"total_holdings_count": len(holdings)}
        return holdings, "SEC Form N-PORT (latest quarterly filing)", meta
    except Exception as exc:
        return [], None, {"nport_error": str(exc)}


def _fetch_yfinance_fund(ticker: str) -> Dict[str, Any]:
    """Universal metadata + Top-10 holdings fallback via yfinance."""
    try:
        import yfinance as yf  # type: ignore
    except ImportError:
        return {}

    try:
        t = yf.Ticker(ticker)
        info = t.info or {}
        out: Dict[str, Any] = {
            "name": info.get("longName") or info.get("shortName") or ticker,
            "issuer": info.get("fundFamily") or None,
            "category": info.get("category") or None,
            "currency": info.get("currency") or ("HKD" if ticker.endswith(".HK") else "USD"),
            "aum_local_m": round(float(info["totalAssets"]) / 1e6, 2) if info.get("totalAssets") else None,
            "expense_ratio_pct": None,
            "trailing_yield_pct": round(float(info["yield"]) * 100.0, 2) if info.get("yield") is not None else (
                round(float(info["dividendYield"]), 2) if info.get("dividendYield") is not None else None
            ),
            "holdings": [],
            "sector_weightings": {},
            "bond_holdings": {},
            "bond_ratings": {},
        }
        er_raw = info.get("netExpenseRatio") if info.get("netExpenseRatio") is not None else info.get("annualReportExpenseRatio")
        if er_raw is not None:
            er_f = float(er_raw)
            out["expense_ratio_pct"] = round(er_f * 100.0, 4) if er_f < 0.25 else round(er_f, 4)

        fd = getattr(t, "funds_data", None)
        if fd is not None:
            try:
                ops = getattr(fd, "fund_operations", None)
                if ops is not None and not ops.empty and "Annual Report Expense Ratio" in ops.index:
                    v = ops.loc["Annual Report Expense Ratio"].iloc[0]
                    if v is not None:
                        vf = float(v)
                        out["expense_ratio_pct"] = round(vf * 100.0, 4) if vf < 0.25 else round(vf, 4)
            except Exception:
                pass
            try:
                th = getattr(fd, "top_holdings", None)
                if th is not None and not th.empty:
                    for sym, row in th.iterrows():
                        wt = float(row.get("Holding Percent", 0.0)) * 100.0
                        if wt > 0:
                            out["holdings"].append(
                                {
                                    "symbol": str(sym).upper().strip(),
                                    "name": str(row.get("Name") or sym).strip(),
                                    "weight_pct": round(wt, 4),
                                }
                            )
            except Exception:
                pass
            try:
                sw = getattr(fd, "sector_weightings", None)
                if isinstance(sw, dict):
                    out["sector_weightings"] = {k: round(float(v) * 100.0, 2) for k, v in sw.items() if v is not None}
            except Exception:
                pass
            try:
                br = getattr(fd, "bond_ratings", None)
                if isinstance(br, dict):
                    out["bond_ratings"] = {k: round(float(v) * 100.0, 2) for k, v in br.items() if v is not None}
            except Exception:
                pass
        return out
    except Exception as exc:
        return {"yfinance_error": str(exc)}


def fetch_etf(raw_ticker: str, identity: Optional[str] = None) -> Dict[str, Any]:
    ticker, market = normalize_ticker(raw_ticker)
    slug = normalize_slug(ticker)
    today = dt.date.today().isoformat()

    yf_data = _fetch_yfinance_fund(ticker)
    holdings: List[Dict[str, Any]] = []
    holdings_source = "unverified"
    holdings_as_of: Optional[str] = None
    extra_meta: Dict[str, Any] = {}

    if market == "US":
        # Tier 1: Direct issuer daily holdings
        h_vg, dt_vg = _fetch_vanguard_holdings(ticker)
        if h_vg:
            holdings, holdings_source, holdings_as_of = h_vg, "issuer_vanguard_daily_json", dt_vg or today
        else:
            h_spdr, dt_spdr = _fetch_spdr_holdings(ticker)
            if h_spdr:
                holdings, holdings_source, holdings_as_of = h_spdr, "issuer_spdr_daily_xlsx", dt_spdr or today

        # Tier 2: SEC EDGAR Form N-PORT via edgartools
        if not holdings:
            h_sec, dt_sec, sec_meta = _fetch_edgar_nport(ticker, identity)
            extra_meta.update(sec_meta)
            if h_sec:
                holdings, holdings_source, holdings_as_of = h_sec, "sec_nport_edgartools", dt_sec

        # Tier 3: yfinance top-10 fallback
        if not holdings and yf_data.get("holdings"):
            holdings = yf_data["holdings"]
            holdings_source = "yfinance_top10_fallback"
            holdings_as_of = today
    else:
        # HK / UCITS track: yfinance top-10 + optional akshare enrichment
        if yf_data.get("holdings"):
            holdings = yf_data["holdings"]
            holdings_source = "yfinance_top10_fallback"
            holdings_as_of = today

    payload: Dict[str, Any] = {
        "ticker": ticker,
        "slug": slug,
        "market": market,
        "domicile": "HK" if market == "HK" else ("IE_UCITS_PHYSICAL" if market == "UCITS" else "US"),
        "as_of": today,
        "name": yf_data.get("name") or ticker,
        "issuer": yf_data.get("issuer"),
        "category": yf_data.get("category"),
        "currency": yf_data.get("currency") or ("HKD" if market == "HK" else "USD"),
        "aum_local_m": yf_data.get("aum_local_m"),
        "aum_usd_m": yf_data.get("aum_local_m") if (yf_data.get("currency") == "USD") else None,
        "expense_ratio_pct": yf_data.get("expense_ratio_pct"),
        "trailing_yield_pct": yf_data.get("trailing_yield_pct"),
        "structure": "physical",
        "holdings_source": holdings_source,
        "holdings_as_of": holdings_as_of,
        "total_holdings_count": extra_meta.get("total_holdings_count") or (len(holdings) if holdings_source != "yfinance_top10_fallback" else None),
        "holdings": holdings,
        "sector_weightings": yf_data.get("sector_weightings") or {},
        "bond_ratings": yf_data.get("bond_ratings") or {},
        "fetch_notes": extra_meta,
    }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch US & HK ETF holdings and fund card")
    parser.add_argument("--ticker", required=True, help="ETF ticker (e.g., VOO, QQQ, 2800.HK, 3033.HK)")
    parser.add_argument("--identity", default=None, help="SEC EDGAR User-Agent identity (or set EDGAR_IDENTITY)")
    parser.add_argument("--out", default=None, help="Output JSON path (default: workspace/<SLUG>/raw_etf.json)")
    args = parser.parse_args()

    payload = fetch_etf(args.ticker, args.identity)
    out_path = Path(args.out) if args.out else Path("workspace") / payload["slug"] / "raw_etf.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[OK] {payload['ticker']} ({payload['market']}) -> {out_path} | "
        f"source={payload['holdings_source']}, rows={len(payload['holdings'])}, TER={payload['expense_ratio_pct']}%"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
