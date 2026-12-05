import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant.research.chip_distribution import compute_holding_ret, compute_holding_ret_adj
from quant.research.evaluation import compute_daily_rank_ic
from quant.research.market_state import build_float_market_weights, compute_mkt_holding_ret
from scripts.run_holding_ret_threshold_sensitivity import (
    _directions,
    _snapshot,
    adjust_signal_factor,
    analyze_candidates,
    load_threshold_settings,
)


def _market_for(raw, panel):
    weights, _ = build_float_market_weights(panel)
    return compute_mkt_holding_ret(raw, weights).set_index("date")["mkt_holding_ret"]


class TestHoldingRetThresholdSensitivity(unittest.TestCase):
    def test_threshold_direction_equality_and_missing_values(self):
        dates = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-28", "2024-04-30", "2024-05-31"])
        market = pd.Series([-0.03, -0.02, -0.01, np.nan], index=dates[:4])
        raw = pd.DataFrame({
            "date": dates.repeat(2),
            "code": ["a", "b"] * 5,
            "factor": [0.25, -0.5, 0.25, np.nan, np.nan, -0.5, 0.25, -0.5, 0.25, -0.5],
        })
        adjusted = adjust_signal_factor(raw, market, threshold_bps=-200)
        pd.testing.assert_frame_equal(adjusted[["date", "code"]], raw[["date", "code"]])
        np.testing.assert_array_equal(
            adjusted["factor"], [-0.25, 0.5, 0, np.nan, np.nan, -0.5, np.nan, np.nan, np.nan, np.nan],
        )
        np.testing.assert_array_equal(_directions(market, 0), [-1, -1, -1, np.nan])

    def test_exclusion_band_closed_boundaries_and_zero_half_width(self):
        lower, upper = -0.05, 0.01
        market = pd.Series([
            np.nextafter(lower, -np.inf), lower, np.nextafter(lower, np.inf), -0.02,
            np.nextafter(upper, -np.inf), upper, np.nextafter(upper, np.inf), np.nan,
        ], dtype="Float64")
        np.testing.assert_array_equal(
            _directions(market, -200, 300),
            [-1, np.nan, np.nan, np.nan, np.nan, np.nan, 1, np.nan],
        )
        np.testing.assert_array_equal(
            _directions(pd.Series([-0.03, -0.02, -0.01]), -200, 0), [-1, np.nan, 1],
        )

    def test_rank_ic_sign_on_the_same_forward_labels(self):
        dates = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-28"])
        raw = pd.DataFrame({
            "date": dates.repeat(4),
            "code": ["a", "b", "c", "d"] * 3,
            "factor": [0.2, 0.2, -0.3, 0.8] * 3,
        })
        target = raw[["date", "code"]].assign(target=[-0.1, 0.7, 0.2, 0.5] * 3)
        market = pd.Series([-0.03, -0.02, -0.01], index=dates)
        baseline = compute_daily_rank_ic(raw, target, min_stocks=3).set_index("date")
        expected = {-200: [-1, 0, 1], 0: [-1, -1, -1], -400: [1, 1, 1]}
        for threshold, signs in expected.items():
            with self.subTest(threshold=threshold):
                adjusted = adjust_signal_factor(raw, market, threshold_bps=threshold)
                result = compute_daily_rank_ic(adjusted, target, min_stocks=3).set_index("date")
                pd.testing.assert_series_equal(result["n_stocks"], baseline["n_stocks"])
                expected_ic = baseline["rank_ic"].mul(signs).where(np.asarray(signs) != 0)
                np.testing.assert_allclose(result["rank_ic"], expected_ic, atol=1e-15)

    def test_zero_threshold_matches_e003_and_future_rows_leave_history_exact(self):
        dates = pd.bdate_range("2023-01-02", periods=262)
        day = np.arange(len(dates))
        price = np.column_stack((10 + 0.018 * day, 12 - 0.025 * day, 16 + 0.035 * day)).ravel()
        price[-12:] *= 3
        volume = np.tile([400.0, 100.0, 200.0], len(dates))
        panel = pd.DataFrame({
            "date": dates.repeat(3), "code": ["a", "b", "c"] * len(dates),
            "volume": volume, "amount": price * volume, "turn": 5.0,
            "tradestatus": 1, "isST": 0, "close": price, "adjustflag": 1,
        })
        cutoff = 3 * (len(dates) - 4)
        history = panel.iloc[:cutoff]
        raw = compute_holding_ret(history, dates[:-4], window=250)
        all_raw = compute_holding_ret(panel, dates, window=250)
        market = _market_for(raw, history)
        all_market = _market_for(all_raw, panel)
        zero = adjust_signal_factor(raw, market, threshold_bps=0)
        canonical = compute_holding_ret_adj(history, dates[:-4], window=250)
        pd.testing.assert_frame_equal(zero, canonical, check_exact=True)
        self.assertGreater(zero["factor"].notna().sum(), 0)
        for threshold, half_width in ((0, None), (-200, None), (-200, 100)):
            with self.subTest(threshold=threshold, half_width=half_width):
                actual = adjust_signal_factor(raw, market, threshold_bps=threshold, half_width_bps=half_width)
                extended = adjust_signal_factor(
                    all_raw, all_market, threshold_bps=threshold, half_width_bps=half_width,
                )
                pd.testing.assert_frame_equal(actual, extended.iloc[:cutoff], check_exact=True)

    def test_month_exclusion_changes_the_evaluation_population_only_for_the_band(self):
        dates = pd.to_datetime([
            "2018-01-31", "2018-02-28", "2018-03-30", "2023-01-31", "2023-02-28", "2023-03-31",
        ])
        codes = [f"sz.{i:06d}" for i in range(1, 41)]
        raw = pd.DataFrame({
            "date": dates.repeat(len(codes)),
            "code": codes * len(dates),
            "factor": np.tile(np.arange(len(codes)), len(dates)),
        })
        targets = raw[["date", "code"]].assign(target=np.tile(np.linspace(0, 1, len(codes)), len(dates)))
        signals = pd.DataFrame({"split": ["Discovery"] * 3 + ["Validation"] * 3, "signal_date": dates})
        market = pd.Series([-0.04, -0.02, 0, -0.03, -0.01, -0.06], index=dates)
        settings = load_threshold_settings()
        wanted = {(-200, None), (0, None), (-200, 100)}
        settings["factor_specs"] = {
            name: spec for name, spec in settings["factor_specs"].items()
            if (spec["params"]["threshold_bps"], spec["params"]["half_width_bps"]) in wanted
        }
        outputs = analyze_candidates(raw, targets, market, signals, settings)
        for table in ("threshold_monthly_ic", "threshold_group_returns", "threshold_long_short_returns"):
            for _, candidate in outputs[table].groupby("threshold_bps"):
                self.assertEqual(set(candidate["date"]), set(dates))
        retained_dates = set(dates[[0, 2, 5]])
        for table in ("exclusion_band_monthly_ic", "exclusion_band_group_returns", "exclusion_band_long_short_returns"):
            self.assertEqual(set(outputs[table]["date"]), retained_dates)
        self.assertEqual(int(outputs["exclusion_band_market_state"]["regime"].eq("excluded").sum()), 3)
        summary = outputs["exclusion_band_summary"].set_index("split")
        self.assertEqual(
            summary.loc[["Discovery", "Validation", "Combined"], ["n_months", "n_retained", "n_excluded", "n_valid_days"]]
            .to_numpy().tolist(),
            [[3, 2, 1, 2], [3, 1, 2, 1], [6, 3, 3, 3]],
        )

    def test_snapshot_stores_distinct_configuration_for_every_parameter(self):
        settings = load_threshold_settings()
        settings["panel_path"] = settings["calendar_path"] = Path(__file__)
        snapshot = _snapshot("threshold_unit_test", settings)
        study = snapshot["study"]
        self.assertEqual(study["raw_factor_spec"]["params"]["window"], 250)
        self.assertEqual(study["thresholds_bps"], list(range(-600, 201, 100)))
        self.assertEqual(study["half_widths_bps"], list(range(0, 1001, 100)))
        self.assertEqual(study["band_center_bps"], -200)
        self.assertTrue(study["market_weights"])
        self.assertTrue(study["formulas"])
        parameters = [
            (spec["params"]["threshold_bps"], spec["params"]["half_width_bps"])
            for spec in snapshot["factor_specs"].values()
        ]
        expected = {(level, None) for level in study["thresholds_bps"]}
        expected |= {(-200, band) for band in study["half_widths_bps"]}
        self.assertEqual(len(parameters), len(set(parameters)))
        self.assertEqual(set(parameters), expected)
        self.assertEqual(snapshot["target_spec"]["name"], "monthly_open_to_open_return")
        self.assertEqual(snapshot["sampling_spec"]["name"], "monthly")
        self.assertEqual([split[0] for split in snapshot["splits"]], ["Discovery", "Validation"])


if __name__ == "__main__":
    unittest.main()
