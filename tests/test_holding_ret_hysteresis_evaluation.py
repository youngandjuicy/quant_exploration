"""Checks archived direction-specific grouping for the E010 research tables."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd

from scripts.holding_ret_hysteresis_evaluation import RAW, ZERO, _summarize, evaluate_hysteresis


class TestHoldingRetHysteresisEvaluation(unittest.TestCase):
    def test_uses_archived_negative_deciles_when_zero_threshold_stays_positive(self):
        dates = pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31"])
        markets = [-0.03, 0.01, 0.03]
        factor = "holding_ret_hysteresis_200bps"
        ic = pd.DataFrame([
            (name, "Discovery", date, score * direction, 100)
            for name in (RAW, ZERO)
            for date, market, score in zip(dates, markets, [0.1, 0.2, 0.3])
            for direction in [1 if name == RAW else np.sign(market)]
        ], columns=["factor", "split", "date", "rank_ic", "n_stocks"])
        raw_groups = pd.DataFrame([
            (RAW, "Discovery", date, group, group / 1_000, 10, 10)
            for date in dates
            for group in range(1, 11)
        ], columns=["factor", "split", "date", "group", "mean_target", "n_assigned", "n_valid"])
        zero_groups = raw_groups.assign(factor=ZERO)
        zero_groups.loc[zero_groups.date.eq(dates[0]), "mean_target"] = 0.05
        groups = pd.concat([raw_groups, zero_groups], ignore_index=True)
        baseline, _ = _summarize(ic, groups)

        exact_groups = raw_groups.assign(threshold_bps=200)
        exact_groups.loc[exact_groups.date.eq(dates[0]), "mean_target"] = 0.05
        gap = exact_groups.date.eq(dates[1])
        exact_groups.loc[gap, "mean_target"] = exact_groups.loc[gap, "group"] / 100 + 0.05
        observations = pd.DataFrame({
            "date": dates, "split": "Discovery", "mkt_holding_ret": markets,
            "direction": [-1, -1, 1], "threshold_bps": 200,
        })
        states = pd.DataFrame({
            "date": [*dates, pd.Timestamp("2020-04-30")],
            "factor": factor, "state": [-1, -1, 1, 1], "mkt_holding_ret": [*markets, 0.04],
        })

        with TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            ic.to_csv(folder / "monthly_rank_ic.csv", index=False)
            groups.to_csv(folder / "monthly_group_returns.csv", index=False)
            baseline.to_csv(folder / "factor_evaluation.csv", index=False)
            exact_groups.to_csv(folder / "threshold_group_returns.csv", index=False)
            observations.to_csv(folder / "threshold_market_state.csv", index=False)
            result = evaluate_hysteresis(folder, folder, states)

        coefficients = result["monthly_rank_ic"].query("factor == @factor")
        np.testing.assert_allclose(coefficients.rank_ic, [-0.1, -0.2, 0.3])
        self.assertEqual(coefficients.date.tolist(), dates.tolist())
        date = dates[1]
        groups = result["monthly_group_returns"].query("factor == @factor and date == @date")
        self.assertTrue(groups.group_source.eq("e006_static_200bps").all())
        self.assertAlmostEqual(groups.loc[groups.group.eq(1), "mean_target"].item(), 0.06)
        spreads = result["monthly_long_short_returns"].query("factor == @factor and date == @date")
        self.assertAlmostEqual(spreads.long_short_return.item(), 0.09)


if __name__ == "__main__":
    unittest.main()
