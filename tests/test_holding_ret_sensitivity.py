import unittest

import numpy as np
import pandas as pd

from quant.config import load_experiment_config
from quant.research.evaluation import compute_daily_rank_ic
from quant.research.market_state import build_float_market_weights, compute_mkt_holding_ret
from quant.research.pipeline import build_factor_data
from scripts.run_holding_ret_sensitivity import WINDOWS, _track_factors, load_sensitivity_settings


def _pair(window):
    suffix = "" if window == 250 else f"_{window}"
    return f"holding_ret{suffix}", f"holding_ret_adj{suffix}"


class TestHoldingRetSensitivity(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range(end="2024-01-31", periods=520)
        self.signal = self.dates[-1]
        day = np.arange(len(self.dates))
        left_price = np.where(day < 500, 50.0, np.where(day < 519, 8.0, 10.0))
        right_price = np.where(day < 500, 6.5, np.where(day < 519, 12.0, 10.0))
        price = np.column_stack((left_price, right_price)).reshape(-1)
        volume = np.tile([400.0, 100.0], len(self.dates))
        self.panel = pd.DataFrame({
            "date": self.dates.repeat(2),
            "code": np.tile(["sh.600000", "sz.000001"], len(self.dates)),
            "volume": volume,
            "amount": price * volume,
            "turn": 0.1,
            "tradestatus": 1,
            "isST": 0,
            "close": price,
            "adjustflag": 1,
        })
        self.settings = load_sensitivity_settings()
        self.specs = self.settings["factor_specs"]

    def test_all_registered_windows_and_exact_canonical_250(self):
        expected = (20, 40, 60, 120, 250, 500)
        self.assertEqual(tuple(WINDOWS), expected)
        self.assertEqual(set(self.specs), {name for window in expected for name in _pair(window)})
        self.assertEqual(self.settings["target_spec"]["name"], "monthly_open_to_open_return")
        self.assertEqual(self.settings["sampling_spec"]["name"], "monthly")
        self.assertEqual(self.settings["n_groups"], 10)
        self.assertEqual(self.settings["min_stocks"], 30)
        canonical = load_experiment_config(factors=list(_pair(250)))["factor_specs"]
        for window in expected:
            for name, base in zip(_pair(window), _pair(250)):
                with self.subTest(window=window, factor=name):
                    spec = self.specs[name]
                    self.assertIs(spec["function"], canonical[base]["function"])
                    self.assertEqual(spec["params"], {"window": window})
                    self.assertEqual(spec["lookback"], window)
                    actual = build_factor_data(self.panel, self.dates, spec)
                    self.assertTrue(actual.loc[actual["date"] < self.dates[window - 1], "factor"].isna().all())
                    self.assertTrue(actual.loc[actual["date"] == self.dates[window - 1], "factor"].notna().all())
                    if window == 250:
                        historical = build_factor_data(self.panel, self.dates, canonical[base])
                        pd.testing.assert_frame_equal(actual, historical, check_exact=True)

        self.specs["holding_ret_20"]["params"]["window"] = 99
        self.assertEqual(self.specs["holding_ret_adj_20"]["params"]["window"], 20)
        self.assertEqual(self.specs["holding_ret"]["params"]["window"], 250)
        self.assertEqual(load_sensitivity_settings()["factor_specs"]["holding_ret_20"]["params"]["window"], 20)
        original = load_experiment_config(factors=["holding_ret"])["factor_specs"]["holding_ret"]
        self.assertEqual(original["params"]["window"], 250)

    def test_windows_use_their_own_market_and_ic_preserves_or_reverses(self):
        panel_signal = self.panel.loc[self.panel["date"] == self.signal]
        weights, _ = build_float_market_weights(panel_signal)
        signals = pd.DataFrame({"split": ["Discovery"], "signal_date": [self.signal]})
        markets = {}
        tracked = _track_factors(self.specs, signals, weights, markets)
        signs = {}
        for window in WINDOWS:
            with self.subTest(window=window):
                raw_name, adj_name = _pair(window)
                a = build_factor_data(self.panel, self.dates, tracked[raw_name])
                b = build_factor_data(self.panel, self.dates, tracked[adj_name])
                raw = a.loc[a["date"] == self.signal]
                adjusted = b.loc[b["date"] == self.signal]
                expected_market = compute_mkt_holding_ret(raw, weights).iloc[0]["mkt_holding_ret"]
                market_rows = markets[window]
                self.assertEqual(len(market_rows), 1)
                self.assertEqual(market_rows.iloc[0]["split"], "Discovery")
                self.assertEqual(market_rows.iloc[0]["date"], self.signal)
                self.assertAlmostEqual(market_rows.iloc[0]["mkt_holding_ret"], expected_market)
                sign = np.sign(expected_market)
                signs[window] = sign
                self.assertIn(sign, (-1, 1))
                np.testing.assert_allclose(adjusted["factor"], sign * raw["factor"])
                labels = raw[["date", "code"]].assign(target=[0.1, 0.4])
                raw_ic = compute_daily_rank_ic(raw, labels, min_stocks=2)
                adj_ic = compute_daily_rank_ic(adjusted, labels, min_stocks=2)
                self.assertEqual(raw_ic["n_stocks"].tolist(), [2])
                self.assertEqual(adj_ic["n_stocks"].tolist(), [2])
                np.testing.assert_allclose(adj_ic["rank_ic"], sign * raw_ic["rank_ic"])
                self.assertTrue(np.isfinite(adj_ic["rank_ic"]).all())

        self.assertEqual(set(markets), set(WINDOWS))
        self.assertEqual(signs[20], 1)
        self.assertEqual(signs[500], -1)

    def test_appending_future_prices_never_changes_past_factor_values(self):
        future = pd.bdate_range(start="2024-02-01", periods=4)
        dates = self.dates.append(future)
        extra = self.panel.tail(8).reset_index(drop=True).assign(
            date=future.repeat(2), close=10_000.0, amount=10_000_000.0,
        )
        panel = pd.concat([self.panel, extra], ignore_index=True)
        for name, spec in self.specs.items():
            with self.subTest(factor=name):
                baseline = build_factor_data(self.panel, self.dates, spec)
                extended = build_factor_data(panel, dates, spec)
                pd.testing.assert_frame_equal(baseline, extended.iloc[:len(baseline)], check_exact=True)


if __name__ == "__main__":
    unittest.main()
