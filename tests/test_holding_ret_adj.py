import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from quant.research.chip_distribution import compute_holding_ret_adj
from quant.research.evaluation import compute_daily_rank_ic


class TestHoldingRetAdj(unittest.TestCase):
    def setUp(self):
        self.dates = pd.DatetimeIndex(["2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10"])
        self.codes = ["sh.600000", "sh.600001", "sz.000001"]
        self.panel = pd.DataFrame({
            "date": self.dates.repeat(3),
            "code": self.codes * 4,
            "volume": 100,
            "amount": [10.0, 10.0, 40.0] * 4,
            "turn": [10.0] * 9 + [0.0] * 3,
            "tradestatus": 1,
            "isST": 0,
            "close": 1.0,
            "adjustflag": 1,
        })
        self.raw_values = np.array([
            -0.50, -0.25, 0.25,
            0.50, 0.25, -0.25,
            -0.25, 0.25, 0.00,
            -0.25, 0.25, 0.50,
        ])

    def test_daily_weighted_sign_and_output_preserve_every_stock_key(self):
        order = [5, 0, 9, 7, 2, 4, 11, 1, 6, 3, 8, 10]
        panel = self.panel.iloc[order].copy()
        panel.index = [9, 2, 9, 2, 7, 1, 7, 1, 4, 5, 4, 5]
        raw = panel[["date", "code"]].assign(factor=self.raw_values[order])

        # The first two markets have a weight ratio of 1:1:4, making their
        # signs the opposite of those obtained by taking an equal-weight mean.
        signs = np.repeat([1.0, -1.0, 0.0, np.nan], 3)[order]
        with patch("quant.research.chip_distribution.compute_holding_ret", return_value=raw):
            result = compute_holding_ret_adj(panel, self.dates, window=2)

        self.assertEqual(result.columns.tolist(), ["date", "code", "factor"])
        pd.testing.assert_frame_equal(result[["date", "code"]], panel[["date", "code"]])
        np.testing.assert_allclose(result["factor"], self.raw_values[order] * signs)

    def test_rank_ic_is_preserved_or_reversed_on_identical_stock_samples(self):
        panel = self.panel.iloc[:6]
        raw = panel[["date", "code"]].assign(factor=self.raw_values[:6])
        labels = panel[["date", "code"]].assign(target=[0.2, 0.5, 0.1] * 2)
        with patch("quant.research.chip_distribution.compute_holding_ret", return_value=raw):
            adjusted = compute_holding_ret_adj(panel, self.dates[:2], window=2)

        raw_ic = compute_daily_rank_ic(raw, labels, min_stocks=3)
        adjusted_ic = compute_daily_rank_ic(adjusted, labels, min_stocks=3)
        self.assertEqual(adjusted_ic["n_stocks"].tolist(), [3, 3])
        np.testing.assert_allclose(raw_ic["rank_ic"], [-0.5, 0.5])
        np.testing.assert_allclose(adjusted_ic["rank_ic"], raw_ic["rank_ic"] * [1, -1])

    def test_adjusted_factor_is_invariant_to_adding_future_market_and_stock_data(self):
        prices = np.array([10, 20, 30, 12, 24, 26, 10, 16, 25, 100, 200, 300], dtype=float)
        panel = self.panel.assign(close=prices, amount=prices * 100, turn=10.0)
        earlier = compute_holding_ret_adj(panel.iloc[:9], self.dates[:3], window=2)
        full = compute_holding_ret_adj(panel, self.dates, window=2)

        self.assertTrue(earlier["factor"].iloc[:3].isna().all())
        self.assertTrue(earlier["factor"].iloc[3:].notna().all())
        pd.testing.assert_frame_equal(earlier, full.iloc[:9])


if __name__ == "__main__":
    unittest.main()
