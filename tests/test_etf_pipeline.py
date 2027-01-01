import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import blind_etf_metrics  # noqa: E402
import check_etf_numbers  # noqa: E402
import verify_etf_metrics  # noqa: E402


class TestETFPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.voo_raw = json.loads((REPO_ROOT / "tests/sample_us_voo.json").read_text(encoding="utf-8"))
        self.voo_mkt = json.loads((REPO_ROOT / "tests/sample_us_voo_market.json").read_text(encoding="utf-8"))
        self.hk_raw = json.loads((REPO_ROOT / "tests/sample_hk_2800.json").read_text(encoding="utf-8"))
        self.hk_mkt = json.loads((REPO_ROOT / "tests/sample_hk_2800_market.json").read_text(encoding="utf-8"))

    def test_us_voo_scoring_and_hk_tax_tco(self) -> None:
        res = verify_etf_metrics.verify_etf(self.voo_raw, self.voo_mkt)
        self.assertEqual(res["market"], "US")
        self.assertEqual(res["domicile"], "US")
        self.assertEqual(res["archetype"], "broad_equity")
        # 30% US dividend withholding drag = 1.25% * 0.30 = 0.375%
        self.assertAlmostEqual(res["hk_after_tax_tco"]["annual_tax_drag_pct"], 0.375, places=3)
        # HK After-Tax TCO = 0.03% TER + 0.375% tax drag = 0.405%
        self.assertAlmostEqual(res["hk_after_tax_tco"]["hk_after_tax_tco_pct"], 0.405, places=3)
        self.assertTrue(res["hk_after_tax_tco"]["us_estate_tax_exposed"])
        self.assertIn("CSPX.L", res["hk_after_tax_tco"]["suggested_peers"])
        # Overlap not assessed -> remaining 5 weights must sum to ~100%
        self.assertAlmostEqual(sum(res["scorecard"]["effective_weights_pct"].values()), 100.0, delta=0.1)
        self.assertGreaterEqual(res["scorecard"]["fitness_score_100"], 80.0)
        self.assertEqual(res["scorecard"]["hard_caps_triggered"], [])

    def test_hk_2800_scoring_zero_hk_tax_and_lower_bound_flag(self) -> None:
        res = verify_etf_metrics.verify_etf(self.hk_raw, self.hk_mkt)
        self.assertEqual(res["market"], "HK")
        self.assertEqual(res["domicile"], "HK")
        self.assertEqual(res["hk_after_tax_tco"]["effective_withholding_rate_pct"], 0.0)
        self.assertEqual(res["hk_after_tax_tco"]["stamp_duty_pct"], 0.0)
        self.assertFalse(res["hk_after_tax_tco"]["us_estate_tax_exposed"])
        # Top-10 sums to 56.1% (<80%) -> must flag is_lower_bound = True
        self.assertTrue(res["concentration"]["is_lower_bound"])
        self.assertAlmostEqual(res["concentration"]["top10_weight_pct"], 56.1, places=1)
        # HKD 156,000M / 7.80 = USD 20,000M
        self.assertAlmostEqual(res["liquidity"]["aum_usd_m"], 20000.0, places=1)

    def test_leveraged_etf_hard_cap_and_vol_decay(self) -> None:
        tqqq_raw = {
            "ticker": "TQQQ",
            "market": "US",
            "domicile": "US",
            "name": "ProShares UltraPro QQQ 3x",
            "structure": "leveraged_swap",
            "leverage_factor": 3.0,
            "expense_ratio_pct": 0.84,
            "aum_usd_m": 24000.0,
            "holdings": [{"symbol": "AAPL", "name": "Apple", "weight_pct": 9.0}],
        }
        tqqq_mkt = {"annualized_volatility_pct": 60.0, "avg_daily_dollar_volume_usd_m": 3000.0}
        res_long = verify_etf_metrics.verify_etf(tqqq_raw, tqqq_mkt, horizon="long")
        self.assertEqual(res_long["archetype"], "leveraged_inverse")
        self.assertLessEqual(res_long["scorecard"]["fitness_score_100"], 30.0)
        self.assertEqual(res_long["scorecard"]["rating_zh"], "結構不適配")
        self.assertGreater(res_long["performance_and_risk"]["leveraged_est_annual_vol_decay_pct"], 0.0)

    def test_redundant_portfolio_overlap_triggers_50_cap(self) -> None:
        # Build a synthetic portfolio that duplicates all holdings in VOO + extra shared weights (>60% overlap)
        big_voo = dict(self.voo_raw)
        extra = [{"symbol": f"SP{i:03d}", "name": f"SP500 Co {i}", "weight_pct": 1.0} for i in range(40)]
        big_voo["holdings"] = list(self.voo_raw["holdings"]) + extra
        portfolio = {"holdings": [{"symbol": h["symbol"], "weight_pct": h["weight_pct"]} for h in big_voo["holdings"]]}
        res = verify_etf_metrics.verify_etf(big_voo, self.voo_mkt, portfolio=portfolio)
        self.assertTrue(res["overlap"]["assessed"])
        self.assertGreater(res["overlap"]["overlap_pct"], 60.0)
        self.assertEqual(res["overlap"]["verdict"], "redundant")
        self.assertLessEqual(res["scorecard"]["fitness_score_100"], 50.0)

    def test_blinded_pass_number_gate_and_4format_html_notebooklm_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ws = tmp / "workspace" / "VOO"
            out_dir = tmp / "output"
            ws.mkdir(parents=True)

            verified = verify_etf_metrics.verify_etf(self.voo_raw, self.voo_mkt)
            (ws / "verified_metrics.json").write_text(json.dumps(verified, ensure_ascii=False, indent=2), encoding="utf-8")
            (ws / "market_context.json").write_text(json.dumps(self.voo_mkt, ensure_ascii=False, indent=2), encoding="utf-8")

            # 1. Blinded pass strips ticker & issuer
            blinded = blind_etf_metrics.build_blinded(verified)
            self.assertNotIn("ticker", blinded)
            self.assertNotIn("issuer", blinded)
            self.assertEqual(blinded["anonymized_id"], "ETF_CANDIDATE_X")

            # 2. Sample Markdown + charts contract (native agy-zhangstock / agy-usstock dict-keyed schema)
            score = verified["scorecard"]["fitness_score_100"]
            report_md = f"""---
title: VOO（Vanguard S&P 500 ETF）ETF 穿透與適配度報告
subtitle: 寬基股票指數｜美國註冊實物複製｜數據截至 2026-12-28
rating: 核心優選
rating_level: pos
score: {score} / 100
score_note: 無觸發硬上限，極低顯性費用但須留意香港 30% 股息預扣稅
valuation: 香港稅後 TCO 0.405%｜TER 0.03%
chips: US｜寬基股票｜AUM US$620B｜覆蓋率 59.3%
---

> [!VERDICT] 載體評級：核心優選（{score} 分）。費用率僅 0.03%，但香港投資人實質稅後 TCO 為 0.405%，建議並排對照愛爾蘭 UCITS（CSPX.L）。

## 第 1 章｜成本與香港稅後 TCO

> [!TLDR] 顯性內扣僅 0.03%，但 1.25% 股息面臨 30% 預扣稅（年損耗 0.375%）。

[[fig:fig1]]

---

### 審計與免責附錄
本審計採用確定性腳本數值閘門與同廠異變體唯讀審計，非跨廠家交叉審計。教育研究用途，非投資建議。
"""
            charts_json = {
                "fig1": {
                    "title": "顯性費用 vs 香港稅後 TCO 拆解 (%)",
                    "height": 240,
                    "note": "美股註冊 ETF 的 30% 預扣稅遠高於 0.03% 內扣費用。",
                    "source": "verified_metrics.json",
                    "option": {
                        "xAxis": {"type": "category", "data": ["內扣 TER", "股息稅損", "香港稅後 TCO"]},
                        "yAxis": {"type": "value"},
                        "series": [{"name": "VOO (%)", "type": "bar", "data": [0.03, 0.375, 0.405]}],
                    },
                }
            }
            (ws / "report_zh_v1.md").write_text(report_md, encoding="utf-8")
            (ws / "charts_zh_v1.json").write_text(json.dumps(charts_json, ensure_ascii=False, indent=2), encoding="utf-8")

            # 3. Deterministic number gate MUST PASS
            rc, gate_md = check_etf_numbers.check_report(ws, ws / "report_zh_v1.md")
            self.assertEqual(rc, 0, msg=f"Number gate failed:\n{gate_md}")

            # 4. Build HTML + NotebookLM Markdown (--no-pdf for headless/CI reliability)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "build_etf_report.py"),
                    "--ticker",
                    "VOO",
                    "--workspace",
                    str(ws),
                    "--out-dir",
                    str(out_dir),
                    "--no-pdf",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            html_files = list(out_dir.glob("*.html"))
            nb_files = list(out_dir.glob("*.md"))
            self.assertEqual(len(html_files), 1)
            self.assertEqual(len(nb_files), 1)
            nb_text = nb_files[0].read_text(encoding="utf-8")
            self.assertIn("結構化索引卡", nb_text)
            self.assertIn("圖表數據摘要：顯性費用 vs 香港稅後 TCO 拆解", nb_text)
            self.assertNotIn("[[fig:fig1]]", nb_text)


class _FakeIndex(list):
    tz = None

    def tz_localize(self, _tz):
        return self


class _FakeLoc:
    def __init__(self, series: "_FakeSeries") -> None:
        self._series = series

    def __getitem__(self, item):
        if isinstance(item, slice):
            start = str(item.start or "")
            stop = str(item.stop or "9999-12-31")
            vals, idx = [], []
            for d, v in zip(self._series.index, self._series._values):
                ds = d.strftime("%Y-%m-%d")
                if start <= ds <= stop:
                    idx.append(d)
                    vals.append(v)
            return _FakeSeries(vals, idx)
        raise KeyError(item)


class _FakeILoc:
    def __init__(self, values) -> None:
        self._values = values

    def __getitem__(self, idx):
        return self._values[idx]


class _FakeSeries:
    def __init__(self, values, index) -> None:
        self._values = list(values)
        self.index = _FakeIndex(index)
        self.iloc = _FakeILoc(self._values)
        self.loc = _FakeLoc(self)

    @property
    def empty(self) -> bool:
        return len(self._values) == 0

    def __len__(self) -> int:
        return len(self._values)

    def dropna(self) -> "_FakeSeries":
        vals, idx = [], []
        for d, v in zip(self.index, self._values):
            if v is not None and not (isinstance(v, float) and v != v):
                idx.append(d)
                vals.append(v)
        return _FakeSeries(vals, idx)

    def tail(self, n: int) -> "_FakeSeries":
        return _FakeSeries(self._values[-n:], self.index[-n:])

    def pct_change(self) -> "_FakeSeries":
        out = [None]
        for i in range(1, len(self._values)):
            prev, cur = self._values[i - 1], self._values[i]
            out.append(None if (prev is None or cur is None or prev == 0) else (cur / prev - 1.0))
        return _FakeSeries(out, self.index)

    def std(self) -> float:
        vals = [float(v) for v in self._values if v is not None]
        if len(vals) < 2:
            return 0.0
        mean = sum(vals) / len(vals)
        return (sum((x - mean) ** 2 for x in vals) / (len(vals) - 1)) ** 0.5

    def mean(self) -> float:
        vals = [float(v) for v in self._values if v is not None]
        return sum(vals) / len(vals) if vals else 0.0

    def min(self) -> float:
        return min(float(v) for v in self._values if v is not None)

    def cummax(self) -> "_FakeSeries":
        out, m = [], None
        for v in self._values:
            m = v if m is None else max(m, v)
            out.append(m)
        return _FakeSeries(out, self.index)

    def __truediv__(self, other):
        if isinstance(other, _FakeSeries):
            return _FakeSeries([a / b for a, b in zip(self._values, other._values)], self.index)
        return _FakeSeries([a / other for a in self._values], self.index)

    def __sub__(self, other):
        return _FakeSeries([a - other for a in self._values], self.index)

    def __mul__(self, other):
        if isinstance(other, _FakeSeries):
            return _FakeSeries([a * b for a, b in zip(self._values, other._values)], self.index)
        return _FakeSeries([a * other for a in self._values], self.index)


class _FakeDataFrame:
    def __init__(self, columns_data, index) -> None:
        self._data = {k: list(v) for k, v in columns_data.items()}
        self.columns = list(columns_data.keys())
        self.index = _FakeIndex(index)

    @property
    def empty(self) -> bool:
        return len(self.index) == 0

    def __len__(self) -> int:
        return len(self.index)

    def __getitem__(self, col: str) -> _FakeSeries:
        return _FakeSeries(self._data[col], self.index)

    def tail(self, n: int) -> "_FakeDataFrame":
        return _FakeDataFrame({k: v[-n:] for k, v in self._data.items()}, self.index[-n:])


def _make_price_df(end_date_str: str, n_rows: int = 40, close_col: str = "Close", base_price: float = 100.0):
    import datetime as dt

    end_d = dt.date.fromisoformat(end_date_str)
    dates = [end_d - dt.timedelta(days=n_rows - 1 - i) for i in range(n_rows)]
    closes = [round(base_price + i * 0.25, 4) for i in range(n_rows)]
    vols = [1_000_000.0 for _ in range(n_rows)]
    return _FakeDataFrame({close_col: closes, "Volume": vols}, dates)


class _FakeYFinance:
    def __init__(self, history_map, info_map=None) -> None:
        self._history_map = history_map
        self._info_map = info_map or {}

    def Ticker(self, symbol: str):
        parent = self

        class _TickerObj:
            @property
            def info(self):
                return parent._info_map.get(symbol, {"longName": f"Mock {symbol}", "totalAssets": 5e9})

            def history(self, period="max", auto_adjust=True):
                val = parent._history_map.get(symbol)
                if isinstance(val, Exception):
                    raise val
                return val

        return _TickerObj()


class TestPhase1ETFDrills(unittest.TestCase):
    def setUp(self) -> None:
        import data_guard
        import fetch_etf_market

        self.data_guard = data_guard
        self.fetch_etf_market = fetch_etf_market
        self.voo_raw = json.loads((REPO_ROOT / "tests/sample_us_voo.json").read_text(encoding="utf-8"))
        self.voo_mkt = json.loads((REPO_ROOT / "tests/sample_us_voo_market.json").read_text(encoding="utf-8"))

    def test_drill_a_venue_calendars_fresh_and_stale_us_hk_ucits(self) -> None:
        import datetime as dt
        from unittest.mock import patch

        # Calendar holiday / early-close checks
        nyse_cal = self.fetch_etf_market.resolve_calendar_path("NYSE")
        hkex_cal = self.fetch_etf_market.resolve_calendar_path("HKEX")
        lse_cal = self.fetch_etf_market.resolve_calendar_path("LSE")
        self.assertIsNotNone(nyse_cal)
        self.assertIsNotNone(hkex_cal)
        self.assertIsNotNone(lse_cal)

        # Christmas 2026-12-25 closed on NYSE -> expects 2026-12-24
        exp_nyse, q_nyse = self.data_guard.compute_expected_as_of(
            dt.datetime(2026, 12, 25, 22, 0, tzinfo=dt.timezone.utc), venue="NYSE", calendar_path=nyse_cal
        )
        self.assertEqual(exp_nyse, "2026-12-24")
        self.assertEqual(q_nyse, "exchange_calendar")

        # HKEX Christmas Eve 2026-12-24 half-day 12:00 HKT + 10m buffer -> 04:15 UTC (12:15 HKT) expects 2026-12-24
        exp_hkex, q_hkex = self.data_guard.compute_expected_as_of(
            dt.datetime(2026, 12, 24, 4, 15, tzinfo=dt.timezone.utc), venue="HKEX", calendar_path=hkex_cal
        )
        self.assertEqual(exp_hkex, "2026-12-24")
        self.assertEqual(q_hkex, "exchange_calendar")

        # LSE 2026-12-28 Bank Holiday closed -> expects 2026-12-24
        exp_lse, q_lse = self.data_guard.compute_expected_as_of(
            dt.datetime(2026, 12, 28, 17, 0, tzinfo=dt.timezone.utc), venue="LSE", calendar_path=lse_cal
        )
        self.assertEqual(exp_lse, "2026-12-24")
        self.assertEqual(q_lse, "exchange_calendar")

        # End-to-end Drill A for US (VOO), HK (2800.HK), UCITS (CSPX.L)
        cases = [
            ("VOO", "NYSE", "2026-12-30T22:00:00Z", "2026-12-30", "2026-12-29"),
            ("2800.HK", "HKEX", "2026-12-30T09:00:00Z", "2026-12-30", "2026-12-29"),
            ("CSPX.L", "LSE", "2026-12-30T17:00:00Z", "2026-12-30", "2026-12-29"),
        ]
        for ticker, venue, now_utc, fresh_date, stale_date in cases:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                out_path = tmp / "ws" / "market_context.json"
                raw_dir = tmp / "raw"

                # Fresh bar -> exit 0
                fake_yf_fresh = _FakeYFinance(
                    {
                        ticker: _make_price_df(fresh_date, base_price=500.0),
                        "HKD=X": _make_price_df(fresh_date, n_rows=5, base_price=7.78),
                    }
                )
                with patch.dict(sys.modules, {"yfinance": fake_yf_fresh}):
                    rc = self.fetch_etf_market.main(
                        [
                            "--ticker",
                            ticker,
                            "--peers",
                            "",
                            "--out",
                            str(out_path),
                            "--raw-dir",
                            str(raw_dir),
                            "--now-utc",
                            now_utc,
                        ]
                    )
                self.assertEqual(rc, 0, msg=f"{ticker} fresh bar should exit 0")
                manifest = json.loads((out_path.parent / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["freshness"]["status"], "fresh")
                self.assertEqual(manifest["calendar_quality"], "exchange_calendar")
                self.assertEqual(manifest["extra"]["venue"], venue)

                # Stale bar -> exit 2 (EXIT_DATA_GATE_BLOCKED)
                out_stale = tmp / "ws_stale" / "market_context.json"
                fake_yf_stale = _FakeYFinance(
                    {
                        ticker: _make_price_df(stale_date, base_price=500.0),
                        "HKD=X": _make_price_df(stale_date, n_rows=5, base_price=7.78),
                    }
                )
                with patch.dict(sys.modules, {"yfinance": fake_yf_stale}):
                    rc_stale = self.fetch_etf_market.main(
                        [
                            "--ticker",
                            ticker,
                            "--peers",
                            "",
                            "--out",
                            str(out_stale),
                            "--raw-dir",
                            str(raw_dir),
                            "--now-utc",
                            now_utc,
                        ]
                    )
                self.assertEqual(rc_stale, self.data_guard.EXIT_DATA_GATE_BLOCKED)
                stale_manifest = json.loads((out_stale.parent / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(stale_manifest["freshness"]["status"], "stale")

                # Stale bar with --allow-degraded -> exit 0
                with patch.dict(sys.modules, {"yfinance": fake_yf_stale}):
                    rc_deg = self.fetch_etf_market.main(
                        [
                            "--ticker",
                            ticker,
                            "--peers",
                            "",
                            "--out",
                            str(out_stale),
                            "--raw-dir",
                            str(raw_dir),
                            "--now-utc",
                            now_utc,
                            "--allow-degraded",
                        ]
                    )
                self.assertEqual(rc_deg, 0)

    def test_drill_b_missing_close_column_blocks(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            out_path = tmp / "ws" / "market_context.json"
            fake_yf = _FakeYFinance(
                {
                    "VOO": _make_price_df("2026-12-30", close_col="AdjClose"),
                    "HKD=X": _make_price_df("2026-12-30", n_rows=5, base_price=7.79),
                }
            )
            with patch.dict(sys.modules, {"yfinance": fake_yf}):
                rc = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "VOO",
                        "--peers",
                        "",
                        "--out",
                        str(out_path),
                        "--raw-dir",
                        str(tmp / "raw"),
                        "--now-utc",
                        "2026-12-30T22:00:00Z",
                    ]
                )
            self.assertEqual(rc, self.data_guard.EXIT_DATA_GATE_BLOCKED)
            quality = json.loads((out_path.parent / "quality.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(quality["error_count"], 1)
            schema_check = next(c for c in quality["checks"] if c["name"] == "primary_payload_and_schema")
            self.assertFalse(schema_check["passed"])
            self.assertIn("missing_required_fields:Close", schema_check["errors"])

    def test_drill_c_empty_and_html_payload_blocks(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            # 1. Empty DataFrame
            out_empty = tmp / "empty" / "market_context.json"
            fake_empty = _FakeYFinance(
                {
                    "2800.HK": _FakeDataFrame({"Close": []}, []),
                    "HKD=X": _make_price_df("2026-12-30", n_rows=5, base_price=7.79),
                }
            )
            with patch.dict(sys.modules, {"yfinance": fake_empty}):
                rc_empty = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "2800.HK",
                        "--peers",
                        "",
                        "--out",
                        str(out_empty),
                        "--raw-dir",
                        str(tmp / "raw"),
                        "--now-utc",
                        "2026-12-30T09:00:00Z",
                    ]
                )
            self.assertEqual(rc_empty, self.data_guard.EXIT_DATA_GATE_BLOCKED)

            # 2. HTML payload
            out_html = tmp / "html" / "market_context.json"
            fake_html = _FakeYFinance(
                {
                    "CSPX.L": "<!DOCTYPE html><html><body>502 Bad Gateway</body></html>",
                    "HKD=X": _make_price_df("2026-12-30", n_rows=5, base_price=7.79),
                }
            )
            with patch.dict(sys.modules, {"yfinance": fake_html}):
                rc_html = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "CSPX.L",
                        "--peers",
                        "",
                        "--out",
                        str(out_html),
                        "--raw-dir",
                        str(tmp / "raw"),
                        "--now-utc",
                        "2026-12-30T17:00:00Z",
                    ]
                )
            self.assertEqual(rc_html, self.data_guard.EXIT_DATA_GATE_BLOCKED)
            quality = json.loads((out_html.parent / "quality.json").read_text(encoding="utf-8"))
            schema_check = next(c for c in quality["checks"] if c["name"] == "primary_payload_and_schema")
            self.assertIn("html_payload_instead_of_data", schema_check["errors"])

    def test_drill_d_concurrent_snapshot_lock_and_immutable_reuse(self) -> None:
        import threading
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            raw_dir = tmp / "raw"
            fake_yf = _FakeYFinance(
                {
                    "VOO": _make_price_df("2026-12-30", base_price=550.0),
                    "HKD=X": _make_price_df("2026-12-30", n_rows=5, base_price=7.78),
                }
            )
            results = []

            def _worker(idx: int) -> None:
                out_p = tmp / f"ws_{idx}" / "market_context.json"
                rc = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "VOO",
                        "--peers",
                        "",
                        "--out",
                        str(out_p),
                        "--raw-dir",
                        str(raw_dir),
                        "--now-utc",
                        "2026-12-30T22:00:00Z",
                    ]
                )
                manifest = json.loads((out_p.parent / "manifest.json").read_text(encoding="utf-8"))
                results.append((rc, manifest["input_artifacts"][0]))

            with patch.dict(sys.modules, {"yfinance": fake_yf}):
                t1 = threading.Thread(target=_worker, args=(1,))
                t2 = threading.Thread(target=_worker, args=(2,))
                t1.start()
                t2.start()
                t1.join()
                t2.join()

            self.assertEqual(len(results), 2)
            self.assertEqual([r[0] for r in results], [0, 0])
            shas = {r[1]["sha256"] for r in results}
            self.assertEqual(len(shas), 1)
            reused_flags = sorted(bool(r[1]["reused"]) for r in results)
            self.assertEqual(reused_flags, [False, True])
            meta_file = raw_dir / "2026-12-30" / "yfinance_VOO.meta.json"
            self.assertTrue(meta_file.exists())

    def test_fx_live_and_fallback_flag(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            # 1. Live FX
            out_live = tmp / "live" / "market_context.json"
            fake_live = _FakeYFinance(
                {
                    "2800.HK": _make_price_df("2026-12-30", base_price=21.0),
                    "HKD=X": _FakeDataFrame({"Close": [7.7825]}, [__import__("datetime").date(2026, 12, 30)]),
                }
            )
            with patch.dict(sys.modules, {"yfinance": fake_live}):
                rc_live = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "2800.HK",
                        "--peers",
                        "",
                        "--out",
                        str(out_live),
                        "--raw-dir",
                        str(tmp / "raw1"),
                        "--now-utc",
                        "2026-12-30T09:00:00Z",
                    ]
                )
            self.assertEqual(rc_live, 0)
            payload_live = json.loads(out_live.read_text(encoding="utf-8"))
            self.assertAlmostEqual(payload_live["fx_hkd_per_usd"], 7.7825, places=4)
            self.assertFalse(payload_live["fx_is_fallback"])
            q_live = json.loads((out_live.parent / "quality.json").read_text(encoding="utf-8"))
            fx_check_live = next(c for c in q_live["checks"] if c["name"] == "fx_hkd_per_usd")
            self.assertFalse(fx_check_live["fx_is_fallback"])

            # 2. Fallback FX on exception
            out_fb = tmp / "fb" / "market_context.json"
            fake_fb = _FakeYFinance(
                {
                    "2800.HK": _make_price_df("2026-12-30", base_price=21.0),
                    "HKD=X": RuntimeError("FX feed unavailable"),
                }
            )
            with patch.dict(sys.modules, {"yfinance": fake_fb}):
                rc_fb = self.fetch_etf_market.main(
                    [
                        "--ticker",
                        "2800.HK",
                        "--peers",
                        "",
                        "--out",
                        str(out_fb),
                        "--raw-dir",
                        str(tmp / "raw2"),
                        "--now-utc",
                        "2026-12-30T09:00:00Z",
                    ]
                )
            self.assertEqual(rc_fb, 0)
            payload_fb = json.loads(out_fb.read_text(encoding="utf-8"))
            self.assertAlmostEqual(payload_fb["fx_hkd_per_usd"], 7.80, places=2)
            self.assertTrue(payload_fb["fx_is_fallback"])
            q_fb = json.loads((out_fb.parent / "quality.json").read_text(encoding="utf-8"))
            fx_check_fb = next(c for c in q_fb["checks"] if c["name"] == "fx_hkd_per_usd")
            self.assertTrue(fx_check_fb["fx_is_fallback"])

    def test_verify_etf_metrics_manifest_blocking_and_allow_degraded(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            raw_path = tmp / "raw_etf.json"
            mkt_path = tmp / "market_context.json"
            out_path = tmp / "verified.json"
            raw_path.write_text(json.dumps(self.voo_raw), encoding="utf-8")
            mkt_path.write_text(json.dumps(self.voo_mkt), encoding="utf-8")

            # Write stale sibling manifest.json next to market_context.json
            stale_manifest = {
                "schema_version": "1.0.0",
                "as_of": "2026-12-29",
                "freshness": {"status": "stale", "passed": False, "reasons": ["actual_as_of < expected_as_of"]},
            }
            manifest_path = tmp / "manifest.json"
            manifest_path.write_text(json.dumps(stale_manifest), encoding="utf-8")

            # Auto-detected sibling stale manifest -> exit 2
            rc_blocked = verify_etf_metrics.main(
                ["--input", str(raw_path), "--market", str(mkt_path), "--output", str(out_path)]
            )
            self.assertEqual(rc_blocked, self.data_guard.EXIT_DATA_GATE_BLOCKED)
            self.assertFalse(out_path.exists())

            # Explicit --manifest with --allow-degraded -> exit 0
            rc_deg = verify_etf_metrics.main(
                [
                    "--input",
                    str(raw_path),
                    "--market",
                    str(mkt_path),
                    "--manifest",
                    str(manifest_path),
                    "--allow-degraded",
                    "--output",
                    str(out_path),
                ]
            )
            self.assertEqual(rc_deg, 0)
            self.assertTrue(out_path.exists())

            # Fresh sibling manifest -> exit 0
            fresh_manifest = {
                "schema_version": "1.0.0",
                "as_of": "2026-12-30",
                "freshness": {"status": "fresh", "passed": True, "reasons": []},
            }
            manifest_path.write_text(json.dumps(fresh_manifest), encoding="utf-8")
            rc_fresh = verify_etf_metrics.main(
                ["--input", str(raw_path), "--market", str(mkt_path), "--output", str(out_path)]
            )
            self.assertEqual(rc_fresh, 0)


if __name__ == "__main__":
    unittest.main()
