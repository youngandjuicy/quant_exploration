import unittest

import numpy as np
import pandas as pd

from quant.research.chip_distribution import compute_holding_ret


class TestHoldingRet(unittest.TestCase):
    def setUp(self):
        self.trading_dates = pd.DatetimeIndex(["2024-01-05", "2024-01-08", "2024-01-09"])
        self.daily_panel = pd.DataFrame({
            "date": self.trading_dates,
            "code": "sh.600000",
            "volume": [100, 200, 300],
            "amount": [1000, 4000, 9000],
            "turn": [10, 20, 50],
            "tradestatus": 1,
            "isST": 0,
        })

    def test_weighted_cost_uses_market_sessions_and_percentage_turnover(self):
        panel = self.daily_panel.assign(turn=["10", "20", "50"])
        result = compute_holding_ret(panel, self.trading_dates, window=3)

        # Jan 5 and Jan 8 are consecutive market sessions despite the weekend.
        # Their surviving lots are 100 * 0.8 * 0.5 = 40 and 200 * 0.5 = 100.
        cost = (40 * 10 + 100 * 20 + 300 * 30) / (40 + 100 + 300)
        np.testing.assert_allclose(result["factor"], [np.nan, np.nan, 30 / cost - 1])

    def test_suspension_preserves_historical_chips_and_ignores_carried_prices(self):
        panel = self.daily_panel.assign(close=[10, 999, 30])
        panel.loc[1, ["tradestatus", "volume", "amount", "turn"]] = [0, 999, 999_000, 99]
        result = compute_holding_ret(panel, self.trading_dates, window=3)

        cost = (50 * 10 + 300 * 30) / (50 + 300)
        self.assertAlmostEqual(result["factor"].iloc[-1], 30 / cost - 1)

    def test_missing_market_session_invalidates_window_without_filling(self):
        previous_date = pd.Timestamp("2024-01-04")
        trading_dates = self.trading_dates.insert(0, previous_date)
        previous = self.daily_panel.iloc[[0]].assign(date=previous_date)
        panel = pd.concat([previous, self.daily_panel.drop(index=1)], ignore_index=True)
        result = compute_holding_ret(panel, trading_dates, window=3)

        self.assertTrue(result["factor"].isna().all())

    def test_current_row_requires_normal_trading_and_known_non_st_status(self):
        for field, value in (("tradestatus", 0), ("isST", 1), ("isST", None)):
            with self.subTest(field=field, value=value):
                panel = self.daily_panel.copy()
                panel.loc[2, field] = value
                result = compute_holding_ret(panel, self.trading_dates, window=3)
                self.assertTrue(np.isnan(result["factor"].iloc[-1]))

    def test_default_window_requires_250_market_sessions(self):
        trading_dates = pd.bdate_range("2023-01-02", periods=250)
        panel = self.daily_panel.iloc[np.zeros(250, dtype=int)].reset_index(drop=True)
        panel["date"] = trading_dates
        result = compute_holding_ret(panel, trading_dates)

        self.assertTrue(result["factor"].iloc[:249].isna().all())
        self.assertAlmostEqual(result["factor"].iloc[249], 0.0)

    def test_preserves_row_keys_order_and_stock_isolation(self):
        other = self.daily_panel.assign(code="sz.000001", amount=lambda frame: frame["volume"] * 15)
        panel = pd.concat([self.daily_panel, other], ignore_index=True).iloc[[5, 1, 4, 2, 0, 3]].copy()
        panel.index = [7, 9, 7, 3, 100, 8]
        result = compute_holding_ret(panel, self.trading_dates, window=3)

        self.assertEqual(result.columns.tolist(), ["date", "code", "factor"])
        pd.testing.assert_frame_equal(result[["date", "code"]], panel[["date", "code"]])
        np.testing.assert_allclose(result["factor"], [0, np.nan, np.nan, 30 / (11400 / 440) - 1, np.nan, np.nan])

    def test_invalid_trading_data_invalidates_window(self):
        cases = (
            ("volume", 0), ("volume", np.inf),
            ("amount", 0), ("amount", np.inf), ("amount", None),
            ("turn", -1), ("turn", 101), ("turn", None), ("tradestatus", 2),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                panel = self.daily_panel.astype({field: "float64"})
                panel.loc[1, field] = value
                result = compute_holding_ret(panel, self.trading_dates, window=3)
                self.assertTrue(np.isnan(result["factor"].iloc[-1]))

    def test_full_turnover_removes_earlier_chips(self):
        panel = self.daily_panel.assign(turn=[10, 20, 100])
        result = compute_holding_ret(panel, self.trading_dates, window=3)

        self.assertAlmostEqual(result["factor"].iloc[-1], 0.0)

    def test_invalid_window_and_duplicate_stock_session_are_rejected(self):
        for window in (0, -1, True, 1.5):
            with self.subTest(window=window), self.assertRaises(ValueError):
                compute_holding_ret(self.daily_panel, self.trading_dates, window=window)

        duplicated = pd.concat([self.daily_panel, self.daily_panel.iloc[[0]]], ignore_index=True)
        with self.assertRaises(ValueError):
            compute_holding_ret(duplicated, self.trading_dates, window=3)


if __name__ == "__main__":
    unittest.main()
