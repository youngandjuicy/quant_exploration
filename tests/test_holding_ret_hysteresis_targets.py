"""Check E010 target reuse and E009 leg aggregation on synthetic inputs."""

import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from scripts import run_holding_ret_hysteresis_e010 as study


class TestHysteresisFrozenTargets(unittest.TestCase):
    def test_available_orientation_uses_its_published_baskets(self):
        dates = pd.to_datetime(["2019-04-30", "2019-05-31", "2019-06-30"])
        raw = pd.DataFrame({
            "signal_date": dates.repeat(11),
            "group": [1, 1, *range(2, 11)] * 3,
            "code": [f"stock{i}" for i in range(11)] * 3,
            "weight": [0.5, 0.5, *[1.0] * 9] * 3,
        }).assign(split="Discovery", factor=study.RAW)
        raw["execution_date"] = raw["signal_date"] + pd.Timedelta(days=1)
        raw["next_execution_date"] = raw["execution_date"] + pd.offsets.MonthEnd()
        observed_reverse = raw.assign(factor=study.ZERO)
        # A published reversed portfolio can differ from a frozen label reversal on the boundary.
        observed_reverse["code"] = observed_reverse["code"].replace({"stock0": "stock1", "stock1": "stock0"})
        frozen = pd.concat([raw, observed_reverse], ignore_index=True)
        name = next(iter(study.FACTORS))
        states = pd.DataFrame({
            "date": dates, "factor": name, "split": "Discovery", "state": [1, -1, -1],
            "zero_state": [-1, -1, 1], "eligible": True,
        })
        targets, source_log = study._new_targets(frozen, states)
        cols = ["code", "group", "weight"]
        candidates = [raw, observed_reverse, raw.assign(group=11 - raw["group"])]
        for day, reference in zip(dates, candidates):
            assert_frame_equal(
                targets.loc[targets.signal_date.eq(day), cols].reset_index(drop=True),
                reference.loc[reference.signal_date.eq(day), cols].reset_index(drop=True),
            )
        self.assertEqual(source_log.source_factor.tolist(), [study.RAW, study.ZERO, study.RAW])
        self.assertEqual(source_log.reverse_frozen_groups.tolist(), [False, False, True])
        self.assertEqual(source_log.target_g1_count.tolist(), [2, 2, 1])
        self.assertEqual(source_log.strict_g1_count.tolist(), [2, 2, 2])

    def test_new_factor_reuses_e009_two_leg_convention(self):
        name = next(iter(study.FACTORS))
        rows = pd.DataFrame({
            "signal_date": pd.Timestamp("2019-04-30"),
            "execution_date": pd.Timestamp("2019-05-06"),
            "next_execution_date": pd.Timestamp("2019-06-03"),
            "factor": name, "split": "Discovery", "cost_bps": 10,
            "group": list(range(1, 11)),
            "gross_return": [0.01, *[0.0] * 8, 0.04],
            "cost_return": [0.001, *[0.0] * 8, 0.002],
            "stock_exposure": 1.0, "turnover": [1.0, *[0.0] * 8, 2.0],
        })
        result = study._combine_new_legs(rows).iloc[0]
        self.assertEqual(result.factor, name)
        self.assertEqual((result.long_group, result.short_group), (10, 1))
        self.assertAlmostEqual(result.net_return, 0.027)
        self.assertNotIn(name, study.e009.DIRECTIONS)
