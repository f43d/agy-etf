#!/usr/bin/env python3
"""
Offline Unit & Parity Tests for agy-etf Apache Ossie Certified Metric Registry.
Compatible with both `python3 -m unittest` and `pytest`.
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
TESTS_DIR = REPO_ROOT / "tests"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_metrics_registry as vmr  # noqa: E402


class TestEtfMetricRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry_path = SCRIPTS_DIR / "metrics_registry.yaml"
        cls.registry = vmr.load_registry(cls.registry_path)
        cls.voo_raw = json.loads((TESTS_DIR / "sample_us_voo.json").read_text(encoding="utf-8"))
        cls.voo_mkt = json.loads((TESTS_DIR / "sample_us_voo_market.json").read_text(encoding="utf-8"))
        cls.hk_raw = json.loads((TESTS_DIR / "sample_hk_2800.json").read_text(encoding="utf-8"))
        cls.hk_mkt = json.loads((TESTS_DIR / "sample_hk_2800_market.json").read_text(encoding="utf-8"))

    def test_ossie_structure_and_10_certified_metrics(self) -> None:
        errors = vmr.validate_ossie_structure(self.registry, expected_min_metrics=10)
        self.assertEqual(errors, [], f"Registry structure errors: {errors}")
        self.assertEqual(len(self.registry["metrics"]), 10)
        self.assertTrue(str(self.registry["version"]).startswith("0.3."))

    def test_all_10_formulas_match_verify_etf_metrics(self) -> None:
        checks, failures = vmr.verify_etf_parity(
            self.registry,
            self.voo_raw,
            self.voo_mkt,
            self.hk_raw,
            self.hk_mkt,
        )
        self.assertEqual(len(checks), 10)
        self.assertEqual(failures, [], f"Formula parity failures: {failures}")

    def test_negative_wht_rate_drift_is_caught(self) -> None:
        mutated = copy.deepcopy(self.registry)
        for m in mutated["metrics"]:
            if m["name"] == "hk_dividend_withholding_rate_pct":
                vmr.get_agy_extension(m)["domicile_rates_pct"]["IE_UCITS_PHYSICAL"] = 20.0
        _, failures = vmr.verify_etf_parity(
            mutated,
            self.voo_raw,
            self.voo_mkt,
            self.hk_raw,
            self.hk_mkt,
        )
        self.assertTrue(
            any("hk_dividend_withholding_rate_pct" in f for f in failures),
            f"Expected WHT drift failure, got: {failures}",
        )

    def test_parser_rejects_duplicate_keys_and_legacy_wrapper(self) -> None:
        with self.assertRaises(ValueError):
            vmr.parse_yaml_stdlib('version: "0.3.0.dev0"\nversion: "0.3.0.dev0"\n')

        bad = copy.deepcopy(self.registry)
        bad["semantic_model"] = {"name": "legacy"}
        errors = vmr.validate_ossie_structure(bad, expected_min_metrics=10)
        self.assertTrue(any("semantic_model" in e for e in errors))

    def test_cli_check_fixtures_exits_zero(self) -> None:
        rc = vmr.main(["--registry", str(self.registry_path), "--check-fixtures"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
