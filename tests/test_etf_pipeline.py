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


if __name__ == "__main__":
    unittest.main()
