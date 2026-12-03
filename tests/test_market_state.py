import unittest

import numpy as np
import pandas as pd

from quant.research.market_state import build_float_market_weights, compute_mkt_holding_ret


def rows(data, value_column):
    return pd.DataFrame(data, columns=["date", "code", value_column])


class TestMarketState(unittest.TestCase):
    def test_value_weighting_and_weight_changes(self):
        factor = rows([
            ("2024-01-02", "sh.600000", 0.10), ("2024-01-02", "sz.000001", -0.20),
            ("2024-01-03", "sh.600000", 0.10), ("2024-01-03", "sz.000001", -0.20),
        ], "factor")
        weights = rows([
            ("2024-01-02", "sh.600000", 300), ("2024-01-02", "sz.000001", 100),
            ("2024-01-03", "sh.600000", 100), ("2024-01-03", "sz.000001", 300),
        ], "float_market_value").iloc[::-1]
        result = compute_mkt_holding_ret(factor, weights)
        np.testing.assert_allclose(result["mkt_holding_ret"], [0.025, -0.125])
        self.assertEqual(result["total_valid_weight"].tolist(), [400, 400])
        self.assertEqual(result["max_weight_code"].tolist(), ["sh.600000", "sz.000001"])
        np.testing.assert_allclose(result["max_weight_share"], [0.75, 0.75])

    def test_invalid_factors_and_weights_do_not_enter_either_side_of_average(self):
        date = "2024-01-02"
        factor = rows([
            (date, "a", 0.2), (date, "b", np.nan), (date, "c", 2.0),
            (date, "d", -2.0), (date, "e", 0.1), (date, "f", 5.0),
        ], "factor")
        weights = rows([
            (date, "a", 100), (date, "b", 300), (date, "c", 0),
            (date, "d", -10), (date, "f", np.inf), (date, "outside", 900),
        ], "float_market_value")
        result = compute_mkt_holding_ret(factor, weights).iloc[0]
        self.assertAlmostEqual(result["mkt_holding_ret"], 0.2)
        self.assertEqual(result["n_eligible"], 6)
        self.assertEqual(result["n_valid"], 1)
        self.assertEqual(result["n_weight_missing"], 1)
        self.assertEqual(result["n_weight_nonpositive"], 2)
        self.assertEqual(result["n_weight_nonfinite"], 1)
        self.assertEqual(result["total_valid_weight"], 100)
        self.assertEqual(result["total_available_weight"], 400)
        self.assertAlmostEqual(result["market_weight_coverage"], 0.25)
        self.assertAlmostEqual(result["factor_sample_coverage"], 0.2)

    def test_unavailable_weights_stay_missing_and_future_rows_do_not_change_past_days(self):
        factor = rows([("2024-01-02", "a", 0.1), ("2024-01-03", "a", -0.7)], "factor")
        weights = rows([("2024-01-03", "a", 200)], "float_market_value")
        result = compute_mkt_holding_ret(factor, weights)
        self.assertTrue(np.isnan(result.at[0, "mkt_holding_ret"]))
        self.assertEqual(result.at[0, "total_valid_weight"], 0)
        self.assertAlmostEqual(result.at[1, "mkt_holding_ret"], -0.7)
        pd.testing.assert_frame_equal(
            compute_mkt_holding_ret(factor.iloc[:1], weights.iloc[:0]), result.iloc[:1],
        )

    def test_duplicate_stock_date_keys_are_rejected(self):
        factor = rows([("2024-01-02", "a", 0.1)], "factor")
        weights = rows([("2024-01-02", "a", 100)], "float_market_value")
        for factors, weights_for_test in (
            (pd.concat([factor, factor]), weights),
            (factor, pd.concat([weights, weights])),
        ):
            with self.subTest(), self.assertRaisesRegex(ValueError, "Duplicate"):
                compute_mkt_holding_ret(factors, weights_for_test)

    def test_weight_sources_follow_priority_and_only_use_verified_raw_close(self):
        panel = pd.DataFrame({
            "date": pd.Timestamp("2024-01-02"),
            "code": list("abcdefg"),
            "float_market_value": [123, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan],
            "float_shares": [77, 50, np.nan, np.nan, 99, np.nan, np.nan],
            "unadjusted_close": [9, 5, np.nan, np.nan, np.nan, np.nan, np.nan],
            "close": [99, 99, 3, 99, 99, 99, 99],
            "adjustflag": [1, 1, 3, 1, 1, 1, 1],
            "volume": 100,
            "amount": 200,
            "turn": [2, 2, 2, 4, 2, 0, 101],
        })
        weights, method = build_float_market_weights(panel)
        self.assertEqual(method, "mixed_float_market_value_weights")
        np.testing.assert_allclose(weights["float_market_value"], [123, 250, 15000, 5000, 10000, np.nan, np.nan])
        self.assertEqual(weights["weight_source"].iloc[:5].tolist(), [
            "reported_float_market_value", "float_shares_raw_close", "implied_float_shares_raw_close",
            "turnover_amount_proxy", "turnover_amount_proxy",
        ])
        result = compute_mkt_holding_ret(panel.assign(factor=0.1), weights).iloc[0]
        self.assertEqual(result["n_used_turnover_amount_proxy"], 2)
        self.assertEqual(result["used_weight_implied_float_shares_raw_close"], 15000)


if __name__ == "__main__":
    unittest.main()
