#!/usr/bin/env python3
"""
Deterministic 100-Point US & HK ETF Fitness Engine (Zero Mental Math)

Computes all ETF due-diligence metrics deterministically from raw_etf.json and
market_context.json (and optional user portfolio JSON):
- 6-archetype automatic routing
- Expense ratio tiering & Tracking Difference vs. Tracking Error gap detection
- Hong Kong investor after-tax TCO (US 30% withholding & estate tax vs. IE UCITS vs. HK 0%)
- Concentration metrics: Top-5, Top-10, Max Single Holding, HHI, Effective Holdings (1/HHI)
- Portfolio overlap arithmetic (Σ min(w_etf, w_port)) & post-purchase combined exposure
- Leveraged daily-reset annualized volatility decay estimate
- 6-pillar weighted 0–100 Fitness Score with automatic weight renormalization & hard caps

Stdlib-only Python 3.12+. Zero external dependencies.
"""

from __future__ import annotations

import argparse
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

# Expense ratio category bands (% per year): (cheap_max, expensive_min, needs_reason_min)
ER_BANDS: Dict[str, Tuple[float, float, float]] = {
    "broad_equity_us": (0.05, 0.20, 0.75),
    "broad_equity_intl_hk": (0.10, 0.35, 0.75),
    "sector_thematic_factor": (0.15, 0.50, 0.95),
    "fixed_income": (0.10, 0.35, 0.65),
    "dividend_option_income": (0.15, 0.50, 0.90),
    "commodity": (0.20, 0.45, 0.95),
    "leveraged_inverse": (0.50, 1.00, 1.50),
}

BASE_WEIGHTS: Dict[str, float] = {
    "cost_and_tracking": 25.0,
    "liquidity_and_viability": 15.0,
    "what_you_own": 20.0,
    "portfolio_overlap": 15.0,
    "distribution_and_tax": 10.0,
    "structure_safety": 15.0,
}

HKD_PER_USD_DEFAULT = 7.80


def load_tax_rules() -> Dict[str, Any]:
    if TAX_RULES_PATH.exists():
        return json.loads(TAX_RULES_PATH.read_text(encoding="utf-8"))
    return {"domicile_tax_rules": {}, "us_to_ucits_peers": {}, "hk_default_peers": {}}


def normalize_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.upper().strip()).strip("_")


def safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def detect_market(raw: Dict[str, Any]) -> str:
    m = str(raw.get("market") or "").upper().strip()
    if m in ("US", "HK", "UCITS", "UK"):
        return m
    ticker = str(raw.get("ticker") or "").upper().strip()
    if ticker.endswith(".HK") or re.fullmatch(r"\d{4,5}", ticker):
        return "HK"
    if ticker.endswith(".L") or ticker.endswith(".DE") or ticker.endswith(".AS"):
        return "UCITS"
    return "US"


def detect_domicile(raw: Dict[str, Any], market: str) -> str:
    dom = str(raw.get("domicile") or "").upper().strip()
    structure = str(raw.get("structure") or "physical").lower()
    if dom in ("US", "USA", "UNITED STATES"):
        return "US"
    if dom in ("HK", "HONG KONG"):
        return "HK"
    if dom in ("IE", "IRELAND", "IE_UCITS", "IE_UCITS_PHYSICAL", "IE_UCITS_SYNTHETIC"):
        if "synthetic" in structure or "swap" in structure or dom == "IE_UCITS_SYNTHETIC":
            return "IE_UCITS_SYNTHETIC"
        return "IE_UCITS_PHYSICAL"
    if market == "HK":
        return "HK"
    if market == "UCITS":
        return "IE_UCITS_SYNTHETIC" if ("swap" in structure or "synthetic" in structure) else "IE_UCITS_PHYSICAL"
    return "US"


def detect_archetype(raw: Dict[str, Any]) -> str:
    explicit = str(raw.get("archetype") or "").strip().lower()
    valid = {
        "broad_equity",
        "sector_thematic_factor",
        "fixed_income",
        "dividend_option_income",
        "commodity",
        "leveraged_inverse",
    }
    if explicit in valid:
        return explicit

    structure = str(raw.get("structure") or "").lower()
    lev = safe_float(raw.get("leverage_factor"))
    name_cat = f"{raw.get('name', '')} {raw.get('category', '')} {raw.get('benchmark_index', '')}".lower()

    if (
        (lev is not None and (lev != 1.0))
        or any(k in structure for k in ("leveraged", "inverse", "single-stock", "single_stock"))
        or any(k in name_cat for k in ("2x", "3x", "-1x", "-2x", "ultra", "inverse", "leveraged", "槓桿", "反向"))
    ):
        return "leveraged_inverse"

    if any(k in name_cat for k in ("gold", "silver", "commodity", "crude oil", "precious metal", "黃金", "白銀", "商品")) or "grantor" in structure or "commodity_pool" in structure:
        return "commodity"

    if any(k in name_cat for k in ("covered call", "buy-write", "option income", "equity premium", "dividend", "high yield equity", "高股息", "高息", "備兌")):
        return "dividend_option_income"

    if any(k in name_cat for k in ("bond", "treasury", "fixed income", "credit", "money market", "aggregate", "bill", "債券", "國債", "貨幣市場")):
        return "fixed_income"

    if any(k in name_cat for k in ("sector", "semiconductor", "technology", "nasdaq-100", "nasdaq 100", "hang seng tech", "恒生科技", "biotech", "clean energy", "value", "momentum", "small-cap value", "thematic")):
        return "sector_thematic_factor"

    return "broad_equity"


def compute_concentration(holdings: List[Dict[str, Any]], total_holdings_reported: Optional[int]) -> Dict[str, Any]:
    cleaned: List[Tuple[str, str, float]] = []
    for h in holdings:
        sym = str(h.get("symbol") or h.get("ticker") or h.get("cusip") or h.get("name") or "").upper().strip()
        name = str(h.get("name") or sym).strip()
        w = safe_float(h.get("weight_pct"))
        if w is None:
            w_dec = safe_float(h.get("weight"))
            if w_dec is not None:
                w = w_dec * 100.0 if w_dec <= 1.05 else w_dec
        if sym and w is not None and w > 0:
            cleaned.append((sym, name, w))

    cleaned.sort(key=lambda x: x[2], reverse=True)
    coverage_pct = round(sum(x[2] for x in cleaned), 2)
    top5_pct = round(sum(x[2] for x in cleaned[:5]), 2) if cleaned else None
    top10_pct = round(sum(x[2] for x in cleaned[:10]), 2) if cleaned else None
    max_single_pct = round(cleaned[0][2], 2) if cleaned else None
    max_single_name = f"{cleaned[0][0]} ({cleaned[0][1]})" if cleaned else None

    # HHI computed on weights expressed as decimals (0..1)
    hhi = round(sum((x[2] / 100.0) ** 2 for x in cleaned), 5) if cleaned else None
    effective_holdings = round(1.0 / hhi, 1) if (hhi and hhi > 0) else None
    holdings_count = total_holdings_reported if (total_holdings_reported and total_holdings_reported > 0) else (len(cleaned) if cleaned else None)
    is_lower_bound = coverage_pct < 80.0 if cleaned else True

    return {
        "holdings_count": holdings_count,
        "parsed_holdings_rows": len(cleaned),
        "holdings_coverage_pct": coverage_pct if cleaned else None,
        "is_lower_bound": is_lower_bound,
        "top5_weight_pct": top5_pct,
        "top10_weight_pct": top10_pct,
        "max_single_weight_pct": max_single_pct,
        "max_single_holding": max_single_name,
        "hhi": hhi,
        "effective_holdings": effective_holdings,
        "top10_list": [{"symbol": s, "name": n, "weight_pct": round(w, 2)} for s, n, w in cleaned[:10]],
        "_all_weights_map": {s: w for s, _, w in cleaned},
    }


def compute_overlap(
    etf_weights: Dict[str, float],
    etf_coverage_pct: Optional[float],
    portfolio: Optional[Dict[str, Any]],
    intended_purchase_pct: float = 10.0,
) -> Dict[str, Any]:
    if not portfolio or not portfolio.get("holdings"):
        return {
            "assessed": False,
            "overlap_pct": None,
            "verdict": "not_assessed",
            "verdict_zh": "未評估（未提供個人現有持股）",
            "duplicated_holdings": [],
            "note": "Overlap: not assessed — supply holdings for the full score",
        }

    port_map: Dict[str, float] = {}
    for item in portfolio["holdings"]:
        sym = str(item.get("symbol") or item.get("ticker") or "").upper().strip()
        w = safe_float(item.get("weight_pct"))
        if sym and w is not None and w > 0:
            port_map[sym] = port_map.get(sym, 0.0) + w

    shared = set(etf_weights.keys()) & set(port_map.keys())
    p = max(0.0, min(1.0, intended_purchase_pct / 100.0))
    dup_rows = []
    overlap_sum = 0.0
    for sym in shared:
        w_e = etf_weights[sym]
        w_p = port_map[sym]
        ov = min(w_e, w_p)
        overlap_sum += ov
        post_exp = (1.0 - p) * w_p + p * w_e
        dup_rows.append(
            {
                "symbol": sym,
                "etf_weight_pct": round(w_e, 2),
                "portfolio_weight_pct": round(w_p, 2),
                "overlap_contribution_pct": round(ov, 2),
                "post_purchase_exposure_pct": round(post_exp, 2),
            }
        )
    dup_rows.sort(key=lambda r: r["overlap_contribution_pct"], reverse=True)
    overlap_pct = round(overlap_sum, 2)

    if overlap_pct > 60.0:
        verdict, verdict_zh = "redundant", "冗餘重複（>60%，屬換殼重複押注）"
    elif overlap_pct >= 25.0:
        verdict, verdict_zh = "partial", "部分重疊（25%–60%，須確認是否刻意加碼）"
    else:
        verdict, verdict_zh = "complementary", "互補低重疊（<25%）"

    is_lb = (etf_coverage_pct or 0.0) < 80.0
    return {
        "assessed": True,
        "overlap_pct": overlap_pct,
        "is_lower_bound": is_lb,
        "intended_purchase_pct": intended_purchase_pct,
        "verdict": verdict,
        "verdict_zh": verdict_zh,
        "duplicated_holdings": dup_rows[:15],
        "note": "僅按 Top 持倉計算，屬重疊度下界估計（Lower Bound）" if is_lb else "按完整穿透持倉計算",
    }


def score_cost_and_tracking(
    er_pct: Optional[float],
    archetype: str,
    market: str,
    td_1y: Optional[float],
    td_3y: Optional[float],
    hk_tco_pct: Optional[float],
) -> Tuple[float, Dict[str, Any]]:
    band_key = "broad_equity_us" if (archetype == "broad_equity" and market == "US") else (
        "broad_equity_intl_hk" if archetype == "broad_equity" else archetype
    )
    cheap, expensive, needs_reason = ER_BANDS.get(band_key, (0.15, 0.50, 0.95))

    if er_pct is None:
        er_score = 50.0
        er_tier = "未核實"
    elif er_pct <= cheap:
        er_score = 95.0
        er_tier = "便宜（極具競爭力）"
    elif er_pct <= expensive:
        frac = (er_pct - cheap) / max(0.01, (expensive - cheap))
        er_score = round(92.0 - frac * 27.0, 1)  # 92 -> 65
        er_tier = "合理"
    elif er_pct <= needs_reason:
        frac = (er_pct - expensive) / max(0.01, (needs_reason - expensive))
        er_score = round(60.0 - frac * 30.0, 1)  # 60 -> 30
        er_tier = "偏貴"
    else:
        er_score = 15.0
        er_tier = "極貴（須具備極強不可替代性）"

    # Tracking difference penalty: TD = Fund Total Return - Index Total Return (negative = lag)
    td_ref = td_3y if td_3y is not None else td_1y
    tracking_gap_flag = False
    tracking_gap_pct = None
    td_penalty = 0.0
    if td_ref is not None and er_pct is not None:
        # Expected TD is roughly -ER. Excess lag beyond -(ER + 0.10%) is leakage.
        gap = td_ref + er_pct  # >0 means outperformed -ER (e.g. securities lending); <-0.10 means leakage
        tracking_gap_pct = round(gap, 3)
        if abs(gap) > 0.10:
            tracking_gap_flag = True
        if gap < -0.10:
            td_penalty = min(35.0, abs(gap + 0.10) * 80.0)
        elif gap > 0.05:
            td_penalty = -min(5.0, gap * 10.0)  # slight bonus for tight/positive securities lending offset

    # Mild HK after-tax drag reflection inside cost pillar if tax drag is heavy (>0.50%/yr)
    tax_tco_penalty = 0.0
    if hk_tco_pct is not None and er_pct is not None:
        tax_extra = max(0.0, hk_tco_pct - er_pct)
        if tax_extra > 0.40:
            tax_tco_penalty = min(15.0, (tax_extra - 0.40) * 15.0)

    final_score = round(max(0.0, min(100.0, er_score - td_penalty - tax_tco_penalty)), 1)
    return final_score, {
        "expense_ratio_pct": er_pct,
        "er_tier": er_tier,
        "er_band_cheap_max": cheap,
        "er_band_expensive_min": expensive,
        "tracking_diff_ref_pct": td_ref,
        "tracking_gap_vs_er_pct": tracking_gap_pct,
        "tracking_gap_flag": tracking_gap_flag,
    }


def score_liquidity(
    aum_usd_m: Optional[float],
    addv_usd_m: Optional[float],
    spread_pct: Optional[float],
    prem_disc_abs_pct: Optional[float],
) -> Tuple[float, List[str]]:
    flags: List[str] = []
    # AUM sub-score (0..100)
    if aum_usd_m is None:
        aum_s = 55.0
    elif aum_usd_m >= 1000.0:
        aum_s = 96.0
    elif aum_usd_m >= 250.0:
        aum_s = 80.0
    elif aum_usd_m >= 100.0:
        aum_s = 65.0
        flags.append("AUM 介於 US$100M–250M，留意長期規模成長")
    elif aum_usd_m >= 50.0:
        aum_s = 40.0
        flags.append("AUM < US$100M（清盤警戒區）")
    else:
        aum_s = 15.0
        flags.append("AUM < US$50M（清盤／下市高風險紅燈）")

    # ADDV sub-score (0..100)
    if addv_usd_m is None:
        vol_s = 60.0
    elif addv_usd_m >= 10.0:
        vol_s = 95.0
    elif addv_usd_m >= 1.0:
        vol_s = 72.0
    else:
        vol_s = 35.0
        flags.append("日均成交額 < US$1M（建議限價單交易，避開開收盤 15 分鐘）")

    # Spread sub-score
    if spread_pct is None:
        sp_s = 70.0
    elif spread_pct <= 0.05:
        sp_s = 95.0
    elif spread_pct <= 0.25:
        sp_s = 70.0
    else:
        sp_s = 30.0
        flags.append(f"買賣價差偏寬（{spread_pct:.2f}% > 0.25%）")

    prem_penalty = 0.0
    if prem_disc_abs_pct is not None and prem_disc_abs_pct > 0.50:
        prem_penalty = min(25.0, (prem_disc_abs_pct - 0.50) * 20.0)
        flags.append(f"折溢價偏離顯著（±{prem_disc_abs_pct:.2f}% > 0.50%）")

    score = round(max(0.0, min(100.0, 0.45 * aum_s + 0.35 * vol_s + 0.20 * sp_s - prem_penalty)), 1)
    return score, flags


def score_what_you_own(archetype: str, conc: Dict[str, Any], raw: Dict[str, Any]) -> Tuple[float, List[str]]:
    flags: List[str] = []
    if archetype == "commodity":
        # Physical commodity ETFs hold bullion bars, not diversified equity baskets
        return 80.0, ["商品載體聚焦單一實物／期貨敞口，集中度不套用股票分散標準"]
    if archetype == "fixed_income":
        base = 82.0
        eff_dur = safe_float(raw.get("effective_duration"))
        if eff_dur is not None and eff_dur > 12.0:
            flags.append(f"有效久期偏長（{eff_dur:.1f} 年），對利率變動高度敏感")
            base -= 8.0
        return round(base, 1), flags

    top10 = conc.get("top10_weight_pct")
    max_single = conc.get("max_single_weight_pct")
    eff_n = conc.get("effective_holdings")

    score = 88.0
    if archetype == "broad_equity":
        if top10 is not None and top10 > 40.0:
            score -= min(28.0, (top10 - 40.0) * 1.1)
            flags.append(f"寬基 ETF 但前十大持股高達 {top10:.1f}%（>40% 集中度警示）")
        if max_single is not None and max_single > 10.0:
            score -= min(18.0, (max_single - 10.0) * 2.0)
            flags.append(f"單一持股權重達 {max_single:.1f}%（>10% 集中風險）")
        if eff_n is not None and eff_n < 25.0:
            score -= 10.0
            flags.append(f"有效持股數（1/HHI）僅 {eff_n:.1f} 檔，實質分散度有限")
    else:
        # Sector / Thematic / Dividend / Leveraged naturally have higher concentration
        if top10 is not None and top10 > 65.0:
            score -= min(25.0, (top10 - 65.0) * 1.0)
            flags.append(f"前十大權重達 {top10:.1f}%，強烈建議檢視『直接買前 5 大持股』替代性")
        if max_single is not None and max_single > 15.0:
            score -= min(18.0, (max_single - 15.0) * 1.5)
            flags.append(f"單一持股佔比高達 {max_single:.1f}%")

    if conc.get("top5_weight_pct") and conc["top5_weight_pct"] >= 60.0:
        flags.append(f"前 5 大持股已佔 {conc['top5_weight_pct']:.1f}%（≥60%），高費率下須評估直接持股")

    return round(max(15.0, min(95.0, score)), 1), flags


def score_distribution_and_tax(
    domicile: str,
    archetype: str,
    trailing_yield_pct: Optional[float],
    roc_pct: Optional[float],
    tax_form: str,
    cap_gains_5y: bool,
    price_return_1y_pct: Optional[float],
) -> Tuple[float, List[str]]:
    flags: List[str] = []
    score = 88.0

    if domicile == "US":
        if (trailing_yield_pct or 0.0) >= 2.0:
            score -= 22.0
            flags.append("美股註冊且股息率 ≥2%：香港投資人面臨 30% 股息預扣稅顯著損耗")
        else:
            score -= 10.0
        flags.append("美國註冊資產超過 US$60,000 對非美居民具美國遺產稅風險")
    elif domicile in ("IE_UCITS_PHYSICAL", "IE_UCITS_SYNTHETIC"):
        score = 94.0
    elif domicile == "HK":
        score = 92.0

    if tax_form.upper() == "K-1":
        score -= 25.0
        flags.append("K-1 合夥企業稅表結構，申報與稅務摩擦成本高")
    if cap_gains_5y:
        score -= 10.0
        flags.append("近 5 年曾派發資本利得（實物申贖稅效偏弱）")
    if roc_pct is not None and roc_pct > 20.0:
        score -= 20.0
        flags.append(f"配息含高額本金返還（ROC 約 {roc_pct:.1f}%），嚴禁以帳面殖利率當作真實收益")
    if archetype == "dividend_option_income" and (trailing_yield_pct or 0.0) >= 8.0 and (price_return_1y_pct or 0.0) < 0:
        score -= 18.0
        flags.append("高息陷阱警示：帳面殖利率 ≥8% 但近一年價格下跌，須以總回報對標底層指數")

    return round(max(10.0, min(98.0, score)), 1), flags


def score_structure(structure: str, archetype: str, horizon: str) -> Tuple[float, List[str], List[Dict[str, Any]]]:
    s = structure.lower()
    flags: List[str] = []
    caps: List[Dict[str, Any]] = []

    if archetype == "leveraged_inverse" or any(k in s for k in ("leveraged", "inverse", "single-stock", "single_stock")):
        flags.append("結構警告：槓桿／反向／個股衍生 ETF 每日重置具路徑依賴（波動耗損），僅限短線交易")
        if horizon != "short":
            caps.append({"rule": "leveraged_long_horizon_cap", "cap": 30.0, "reason": "槓桿／反向／個股衍生 ETF 以中長期視角評估，總分鎖死上限 30 分"})
        return 20.0 if horizon != "short" else 55.0, flags, caps

    if "etn" in s:
        flags.append("結構警告：ETN 屬銀行無擔保債券，承擔發行商信用違約風險")
        caps.append({"rule": "etn_credit_cap", "cap": 50.0, "reason": "ETN 無擔保債券結構，總分鎖死上限 50 分"})
        return 40.0, flags, caps

    if "commodity_pool" in s or "futures" in s:
        flags.append("結構警告：期貨商品池存在正價差（Contango）展期損耗，長期走勢可能顯著偏離現貨")
        return 55.0, flags, caps

    if "covered_call" in s or "option" in s or archetype == "dividend_option_income" and "option" in s:
        flags.append("結構提醒：期權收益策略以封頂上行空間換取權利金，下跌時幾乎全額承擔")
        return 72.0, flags, caps

    if "synthetic" in s or "swap" in s:
        flags.append("結構提醒：合成掉期複製具交易對手風險，須核查抵押品覆蓋率")
        return 76.0, flags, caps

    if "grantor" in s:
        return 88.0, flags, caps

    if "sampling" in s or "optimiz" in s:
        return 90.0, flags, caps

    # Default: plain physical replication
    return 95.0, flags, caps


def map_rating(score: float) -> Tuple[str, str]:
    if score >= 80.0:
        return "核心優選", "pos"
    if score >= 68.0:
        return "適配配置", "accent"
    if score >= 55.0:
        return "觀察備選", "warn"
    if score >= 35.0:
        return "謹慎避開", "warn"
    return "結構不適配", "neg"


def verify_etf(
    raw: Dict[str, Any],
    market_ctx: Dict[str, Any],
    portfolio: Optional[Dict[str, Any]] = None,
    horizon: str = "long",
    intended_purchase_pct: float = 10.0,
) -> Dict[str, Any]:
    tax_rules = load_tax_rules()
    ticker = str(raw.get("ticker") or market_ctx.get("ticker") or "UNKNOWN").upper().strip()
    slug = normalize_slug(ticker)
    market = detect_market(raw)
    domicile = detect_domicile(raw, market)
    archetype = detect_archetype(raw)
    structure = str(raw.get("structure") or "physical").strip()

    # Currency & AUM normalization to USD millions
    currency = str(raw.get("currency") or market_ctx.get("currency") or ("HKD" if market == "HK" else "USD")).upper()
    fx_hkd_per_usd = safe_float(market_ctx.get("fx_hkd_per_usd")) or HKD_PER_USD_DEFAULT

    aum_usd_m = safe_float(raw.get("aum_usd_m")) or safe_float(market_ctx.get("aum_usd_m"))
    if aum_usd_m is None:
        aum_local_m = safe_float(raw.get("aum_local_m")) or safe_float(market_ctx.get("aum_local_m"))
        if aum_local_m is not None:
            aum_usd_m = round(aum_local_m / fx_hkd_per_usd, 2) if currency == "HKD" else round(aum_local_m, 2)

    addv_usd_m = safe_float(market_ctx.get("avg_daily_dollar_volume_usd_m")) or safe_float(raw.get("avg_daily_dollar_volume_usd_m"))
    if addv_usd_m is None:
        addv_local_m = safe_float(market_ctx.get("avg_daily_dollar_volume_local_m"))
        if addv_local_m is not None:
            addv_usd_m = round(addv_local_m / fx_hkd_per_usd, 2) if currency == "HKD" else round(addv_local_m, 2)

    er_pct = safe_float(raw.get("expense_ratio_pct"))
    if er_pct is None:
        er_pct = safe_float(market_ctx.get("expense_ratio_pct"))

    trailing_yield_pct = safe_float(market_ctx.get("trailing_yield_pct"))
    if trailing_yield_pct is None:
        trailing_yield_pct = safe_float(raw.get("trailing_yield_pct"))

    td_1y = safe_float(market_ctx.get("tracking_diff_1y_pct"))
    td_3y = safe_float(market_ctx.get("tracking_diff_3y_pct"))
    td_5y = safe_float(market_ctx.get("tracking_diff_5y_pct"))
    te_1y = safe_float(market_ctx.get("tracking_error_1y_pct"))
    spread_pct = safe_float(market_ctx.get("median_spread_pct")) or safe_float(raw.get("median_spread_pct"))
    prem_disc_abs = safe_float(market_ctx.get("premium_discount_abs_pct"))
    ann_vol_pct = safe_float(market_ctx.get("annualized_volatility_pct"))
    price_ret_1y = safe_float(market_ctx.get("price_return_1y_pct"))
    total_ret_1y = safe_float(market_ctx.get("total_return_1y_pct"))
    total_ret_3y = safe_float(market_ctx.get("total_return_3y_ann_pct"))

    # Hong Kong investor after-tax TCO
    dom_rule = tax_rules.get("domicile_tax_rules", {}).get(domicile, {})
    wh_rate = safe_float(dom_rule.get("hk_dividend_withholding_rate"))
    if wh_rate is None:
        wh_rate = 0.30 if domicile == "US" else (0.15 if domicile == "IE_UCITS_PHYSICAL" else 0.0)
    annual_tax_drag_pct = round((trailing_yield_pct or 0.0) * wh_rate, 3)

    td_ref = td_3y if td_3y is not None else td_1y
    extra_tracking_leak_pct = 0.0
    if td_ref is not None and er_pct is not None:
        # Excess lag beyond TER
        leak = -(td_ref + er_pct)
        extra_tracking_leak_pct = round(max(0.0, leak), 3)

    hk_after_tax_tco_pct = (
        round(er_pct + annual_tax_drag_pct + extra_tracking_leak_pct, 3) if er_pct is not None else None
    )

    # Concentration & Overlap
    holdings = raw.get("holdings") or []
    conc = compute_concentration(holdings, raw.get("total_holdings_count"))
    etf_weights_map = conc.pop("_all_weights_map")
    overlap = compute_overlap(etf_weights_map, conc.get("holdings_coverage_pct"), portfolio, intended_purchase_pct)

    # Leveraged volatility decay estimate (annualized % drag = 0.5 * b * (b - 1) * sigma^2 * 100)
    lev_factor = safe_float(raw.get("leverage_factor"))
    vol_decay_est_pct = None
    if archetype == "leveraged_inverse" and lev_factor is not None and ann_vol_pct is not None:
        sigma = (ann_vol_pct / 100.0) / max(1.0, abs(lev_factor))  # approx underlying vol
        vol_decay_est_pct = round(0.5 * lev_factor * (lev_factor - 1.0) * (sigma ** 2) * 100.0, 2)

    # Score all 6 pillars
    cost_score, cost_detail = score_cost_and_tracking(er_pct, archetype, market, td_1y, td_3y, hk_after_tax_tco_pct)
    liq_score, liq_flags = score_liquidity(aum_usd_m, addv_usd_m, spread_pct, prem_disc_abs)
    own_score, own_flags = score_what_you_own(archetype, conc, raw)
    dist_score, dist_flags = score_distribution_and_tax(
        domicile=domicile,
        archetype=archetype,
        trailing_yield_pct=trailing_yield_pct,
        roc_pct=safe_float(raw.get("roc_pct")),
        tax_form=str(raw.get("tax_form") or ("1099" if market == "US" else "HK_EXEMPT")),
        cap_gains_5y=bool(raw.get("capital_gains_distributions_5y", False)),
        price_return_1y_pct=price_ret_1y,
    )
    struct_score, struct_flags, hard_caps = score_structure(structure, archetype, horizon)

    overlap_score: Optional[float] = None
    if overlap["assessed"]:
        ov_val = overlap["overlap_pct"]
        if ov_val > 60.0:
            overlap_score = 15.0
            hard_caps.append(
                {
                    "rule": "redundant_overlap_cap",
                    "cap": 50.0,
                    "reason": f"與現有持倉重疊度達 {ov_val:.1f}%（>60% 冗餘），總分鎖死上限 50 分",
                }
            )
        elif ov_val >= 25.0:
            overlap_score = round(80.0 - ((ov_val - 25.0) / 35.0) * 45.0, 1)
        else:
            overlap_score = round(95.0 - (ov_val / 25.0) * 10.0, 1)

    # Renormalize weights if overlap is not assessed
    active_scores: Dict[str, float] = {
        "cost_and_tracking": cost_score,
        "liquidity_and_viability": liq_score,
        "what_you_own": own_score,
        "distribution_and_tax": dist_score,
        "structure_safety": struct_score,
    }
    if overlap_score is not None:
        active_scores["portfolio_overlap"] = overlap_score

    total_w = sum(BASE_WEIGHTS[k] for k in active_scores)
    effective_weights = {k: round(BASE_WEIGHTS[k] * 100.0 / total_w, 2) for k in active_scores}

    raw_composite = round(sum(active_scores[k] * (effective_weights[k] / 100.0) for k in active_scores), 1)
    capped_score = raw_composite
    for cap_item in hard_caps:
        if capped_score > cap_item["cap"]:
            capped_score = cap_item["cap"]

    rating_zh, rating_level = map_rating(capped_score)
    confidence = "HIGH" if (overlap["assessed"] and not conc["is_lower_bound"] and er_pct is not None) else "MEDIUM"
    if er_pct is None or aum_usd_m is None:
        confidence = "LOW"

    ucits_peers = tax_rules.get("us_to_ucits_peers", {}).get(ticker, [])
    hk_peers = tax_rules.get("hk_default_peers", {}).get(ticker, [])

    data_warnings: List[str] = []
    if conc["is_lower_bound"]:
        data_warnings.append(
            f"持倉覆蓋率僅 {conc['holdings_coverage_pct'] or 0.0:.1f}%（<80%），HHI 與重疊度均屬下界估計（Lower Bound）"
        )
    if str(raw.get("holdings_source") or "").lower().startswith("sec_nport"):
        data_warnings.append("持倉來自 SEC Form N-PORT 季度申報，存在約 60 天披露滯後")
    if er_pct is None:
        data_warnings.append("費用率（TER）未核實，請從發行商最新 Factsheet / KFS 補錄")
    if td_ref is None:
        data_warnings.append("官方追蹤差距（TD）未核實，僅可參考市價總回報對比")

    return {
        "schema_version": "1.0.0",
        "ticker": ticker,
        "slug": slug,
        "name": raw.get("name") or market_ctx.get("name") or ticker,
        "issuer": raw.get("issuer") or "未核實",
        "market": market,
        "domicile": domicile,
        "domicile_label_zh": dom_rule.get("label_zh", domicile),
        "currency": currency,
        "archetype": archetype,
        "structure": structure,
        "horizon": horizon,
        "as_of": market_ctx.get("as_of") or raw.get("as_of"),
        "holdings_source": raw.get("holdings_source") or "unknown",
        "holdings_as_of": raw.get("holdings_as_of"),
        "benchmark_index": raw.get("benchmark_index") or market_ctx.get("benchmark_ticker") or "未核實",
        "scorecard": {
            "fitness_score_100": capped_score,
            "uncapped_score_100": raw_composite,
            "rating_zh": rating_zh,
            "rating_level": rating_level,
            "confidence": confidence,
            "hard_caps_triggered": hard_caps,
            "pillar_scores": active_scores,
            "effective_weights_pct": effective_weights,
        },
        "cost_and_tracking": {
            **cost_detail,
            "tracking_diff_1y_pct": td_1y,
            "tracking_diff_3y_pct": td_3y,
            "tracking_diff_5y_pct": td_5y,
            "tracking_error_1y_pct": te_1y,
            "extra_tracking_leak_pct": extra_tracking_leak_pct,
        },
        "hk_after_tax_tco": {
            "effective_withholding_rate_pct": round(wh_rate * 100.0, 1),
            "trailing_yield_pct": trailing_yield_pct,
            "annual_tax_drag_pct": annual_tax_drag_pct,
            "hk_after_tax_tco_pct": hk_after_tax_tco_pct,
            "us_estate_tax_exposed": bool(dom_rule.get("us_estate_tax_exposed", domicile == "US")),
            "us_estate_exemption_usd": dom_rule.get("us_estate_exemption_usd"),
            "stamp_duty_pct": round((safe_float(dom_rule.get("stamp_duty_rate")) or 0.0) * 100.0, 2),
            "suggested_peers": ucits_peers or hk_peers,
        },
        "liquidity": {
            "aum_usd_m": aum_usd_m,
            "avg_daily_dollar_volume_usd_m": addv_usd_m,
            "median_spread_pct": spread_pct,
            "premium_discount_abs_pct": prem_disc_abs,
            "flags": liq_flags,
        },
        "concentration": conc,
        "overlap": overlap,
        "performance_and_risk": {
            "latest_price": safe_float(market_ctx.get("latest_price")),
            "price_return_1y_pct": price_ret_1y,
            "total_return_1y_pct": total_ret_1y,
            "total_return_3y_ann_pct": total_ret_3y,
            "annualized_volatility_pct": ann_vol_pct,
            "max_drawdown_pct": safe_float(market_ctx.get("max_drawdown_pct")),
            "drawdown_2020_covid_pct": safe_float(market_ctx.get("drawdown_2020_covid_pct")),
            "drawdown_2022_rate_shock_pct": safe_float(market_ctx.get("drawdown_2022_rate_shock_pct")),
            "leveraged_est_annual_vol_decay_pct": vol_decay_est_pct,
        },
        "archetype_specific": {
            "effective_duration": safe_float(raw.get("effective_duration")),
            "ytm_or_sec_30d_yield_pct": safe_float(raw.get("ytm_or_sec_30d_yield_pct")),
            "roc_pct": safe_float(raw.get("roc_pct")),
            "leverage_factor": lev_factor,
            "fee_waiver_expiry": raw.get("fee_waiver_expiry"),
        },
        "flags": {
            "what_you_own": own_flags,
            "distribution_and_tax": dist_flags,
            "structure": struct_flags,
            "data_warnings": data_warnings,
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic 100-point US & HK ETF Fitness Engine")
    parser.add_argument("--input", required=True, help="Path to raw_etf.json")
    parser.add_argument("--market", default=None, help="Optional path to market_context.json")
    parser.add_argument("--manifest", default=None, help="Optional path to upstream manifest.json (auto-checks sibling next to --market if present)")
    parser.add_argument("--allow-degraded", action="store_true", help="Proceed even if upstream manifest is stale or failed")
    parser.add_argument("--portfolio", default=None, help="Optional path to user portfolio holdings JSON")
    parser.add_argument("--horizon", choices=["long", "short"], default="long", help="Investment horizon (default: long)")
    parser.add_argument("--purchase-pct", type=float, default=10.0, help="Intended purchase size % of portfolio")
    parser.add_argument("--output", required=True, help="Output path for verified_metrics.json")
    args = parser.parse_args(argv)

    # Phase 1 upstream manifest freshness gate
    manifest_to_check: Optional[Path] = None
    if args.manifest:
        manifest_to_check = Path(args.manifest)
    elif args.market:
        sibling_manifest = Path(args.market).parent / "manifest.json"
        if sibling_manifest.exists():
            manifest_to_check = sibling_manifest

    if manifest_to_check is not None:
        ok, manifest_info = data_guard.verify_upstream_manifest(
            manifest_to_check,
            allow_degraded=args.allow_degraded,
        )
        if not ok:
            freshness = manifest_info.get("freshness") if isinstance(manifest_info, dict) else None
            err_detail = manifest_info.get("error") if isinstance(manifest_info, dict) else None
            print(
                f"[BLOCKED] Upstream manifest gate failed ({manifest_to_check}): "
                f"error={err_detail}, freshness={freshness}",
                file=sys.stderr,
            )
            return data_guard.EXIT_DATA_GATE_BLOCKED

    raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
    market_ctx = json.loads(Path(args.market).read_text(encoding="utf-8")) if (args.market and Path(args.market).exists()) else {}
    portfolio = json.loads(Path(args.portfolio).read_text(encoding="utf-8")) if (args.portfolio and Path(args.portfolio).exists()) else None

    result = verify_etf(
        raw=raw,
        market_ctx=market_ctx,
        portfolio=portfolio,
        horizon=args.horizon,
        intended_purchase_pct=args.purchase_pct,
    )
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sc = result["scorecard"]
    print(
        f"[OK] {result['ticker']} ({result['market']} / {result['archetype']}) -> "
        f"Score: {sc['fitness_score_100']}/100 ({sc['rating_zh']}), "
        f"HK After-Tax TCO: {result['hk_after_tax_tco']['hk_after_tax_tco_pct']}%, "
        f"Caps: {len(sc['hard_caps_triggered'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
