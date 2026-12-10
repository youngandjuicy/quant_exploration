"""Tests for causal market-state hysteresis on monthly observations."""

import unittest

import numpy as np
import pandas as pd

from scripts.holding_ret_hysteresis import compute_hysteresis_states


class TestHoldingRetHysteresis(unittest.TestCase):
    @staticmethod
    def market(values):
        dates = pd.date_range("2022-01-01", periods=len(values), freq="MS") + pd.offsets.MonthEnd(0)
        return pd.Series(values, index=dates)

    def test_positive_breakout_switches_to_momentum(self):
        result = compute_hysteresis_states(self.market([-0.02, 0.0101, 0.02]), 0.01)
        self.assertEqual(result["state"].tolist(), [-1, 1, 1])
        self.assertEqual(result["is_switch"].tolist(), [False, True, False])
        self.assertEqual(result["status"].tolist(), ["initialized", "switched", "confirmed"])

    def test_negative_breakout_switches_to_reversal(self):
        result = compute_hysteresis_states(self.market([0.02, -0.0101]), 0.01)
        self.assertEqual(result["state"].tolist(), [1, -1])
        self.assertEqual(result["is_switch"].tolist(), [False, True])

    def test_inside_band_keeps_prior_direction(self):
        market = self.market([-0.02, -0.003, 0.002, -0.004, 0.015])
        result = compute_hysteresis_states(market, 0.01)
        self.assertEqual(result["state"].tolist(), [-1, -1, -1, -1, 1])
        self.assertEqual(result["held_in_band"].tolist(), [False, True, True, True, False])

    def test_both_exact_boundaries_keep_prior_direction(self):
        threshold = 0.01
        market = self.market([
            0.03, -threshold, np.nextafter(-threshold, -np.inf),
            threshold, np.nextafter(threshold, np.inf),
        ])
        result = compute_hysteresis_states(market, threshold)
        self.assertEqual(result["state"].tolist(), [1, 1, -1, -1, 1])
        self.assertEqual(result["held_in_band"].tolist(), [False, True, False, True, False])

    def test_first_finite_observation_initializes_with_sign_inside_band(self):
        for value, expected in [(0.002, 1), (-0.002, -1), (0.0, 0)]:
            with self.subTest(value=value):
                market = self.market([None, value, -0.001, 0.02])
                result = compute_hysteresis_states(market, 0.01)
                self.assertTrue(pd.isna(result["state"].iloc[0]))
                self.assertEqual(result["state"].iloc[1:].tolist(), [expected, expected, 1])
                self.assertEqual(result["status"].iloc[1], "initialized")
                self.assertFalse(result["is_switch"].iloc[1])

    def test_missing_values_carry_previous_state_only_after_initialization(self):
        market = self.market([np.nan, -0.02, pd.NA, np.inf, 0.001, 0.02])
        result = compute_hysteresis_states(market, 0.01)
        self.assertTrue(pd.isna(result["state"].iloc[0]))
        self.assertEqual(result["state"].iloc[1:].tolist(), [-1, -1, -1, -1, 1])
        self.assertEqual(
            result["status"].tolist(),
            ["uninitialized_missing", "initialized", "held_missing", "held_missing", "held_in_band", "switched"],
        )
        self.assertEqual(result["is_missing"].tolist(), [True, False, True, True, False, False])
        self.assertEqual(result["is_switch"].tolist(), [False, False, False, False, False, True])

    def test_state_carries_through_year_boundaries_between_research_splits(self):
        dates = pd.date_range("2022-12-01", "2025-01-01", freq="MS") + pd.offsets.MonthEnd(0)
        market = pd.Series(0.001, index=dates)
        market.loc["2022-12-31"] = -0.02
        result = compute_hysteresis_states(market, 0.01)
        self.assertEqual(result.loc["2023-01-31", "state"], -1)
        self.assertEqual(result.loc["2025-01-31", "state"], -1)
        self.assertEqual(result["status"].eq("initialized").sum(), 1)

    def test_appended_observations_do_not_change_prior_states(self):
        market = self.market([np.nan, 0.002, -0.003, np.nan, 0.02, -0.02, 0.004])
        for threshold in (0.005, 0.01, 0.02):
            result = compute_hysteresis_states(market, threshold)
            for length in range(1, len(market)):
                with self.subTest(threshold=threshold, length=length):
                    pd.testing.assert_frame_equal(
                        compute_hysteresis_states(market.iloc[:length], threshold),
                        result.iloc[:length],
                    )

    def test_rejects_invalid_thresholds_and_unsorted_dates(self):
        market = self.market([0.01, -0.02])
        for threshold in (True, 0, -0.01, np.nan, np.inf):
            with self.subTest(threshold=threshold):
                with self.assertRaises(ValueError):
                    compute_hysteresis_states(market, threshold)
        with self.assertRaises(ValueError):
            compute_hysteresis_states(market.iloc[::-1], 0.01)
        with self.assertRaises(ValueError):
            compute_hysteresis_states(pd.concat([market.iloc[:1], market]), 0.01)


if __name__ == "__main__":
    unittest.main()
