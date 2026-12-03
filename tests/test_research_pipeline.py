import unittest
from unittest.mock import Mock, patch

import pandas as pd

from quant.research import pipeline
from quant.research.factors import compute_momentum
from quant.research.labels import TARGET_SPECS
from quant.research.sampling import SAMPLING_SPECS


class TestResearchPipeline(unittest.TestCase):
    def setUp(self):
        dates = self.dates = pd.bdate_range("2024-01-02", periods=15)
        self.splits = [
            ("Discovery", dates[1], dates[4], False),
            ("Validation", dates[5], dates[9], False),
            ("Final_Test", dates[10], dates[13], True),
        ]
        self.panel = pd.DataFrame([
            {
                "date": date,
                "code": f"sh.{600000 + stock}",
                "open": 100.0,
                "close": 100.0 + day + stock * 2,
                "signal": float(stock),
            }
            for day, date in enumerate(dates)
            for stock in range(4)
        ])

        self.ascending = Mock(side_effect=self.make_factor)
        self.descending = Mock(side_effect=self.make_factor)
        fixed_target = TARGET_SPECS["forward_5d"]
        self.target = Mock(wraps=fixed_target["function"])
        self.factors = {
            name: {
                "function": producer,
                "params": {"sign": sign},
                "lookback": 1,
                "required_columns": ["signal"],
            }
            for name, producer, sign in (
                ("ascending", self.ascending, 1),
                ("descending", self.descending, -1),
            )
        }
        self.target_spec = {
            **fixed_target,
            "function": self.target,
            "params": {"horizon": 1},
        }
        self.panel["tradestatus"] = 1

    @staticmethod
    def make_factor(panel, trading_dates, sign):
        return panel[["date", "code"]].assign(factor=panel["signal"] * sign)

    def evaluate(self, stage, **kwargs):
        return pipeline.run_factor_evaluation(
            self.panel,
            self.dates,
            stage=stage,
            factor_specs=self.factors,
            target_spec=self.target_spec,
            sampling_spec=SAMPLING_SPECS["daily"],
            splits=self.splits,
            n_groups=2,
            min_stocks=4,
            **kwargs,
        )

    def test_screen_scopes_producers_and_statistical_input(self):
        with patch.object(
            pipeline, "compute_daily_rank_ic", wraps=pipeline.compute_daily_rank_ic,
        ) as rank_ic:
            result = self.evaluate("screen")

        for producer in (self.ascending, self.descending):
            producer.assert_called_once()
            prices, calendar = producer.call_args.args[:2]
            self.assertEqual(prices["date"].min(), self.dates[0])
            self.assertEqual(prices["date"].max(), self.dates[9])
            self.assertTrue(calendar.equals(self.dates[:10]))
        self.target.assert_called_once()
        target_prices, target_signals = self.target.call_args.args[:2]
        self.assertLessEqual(target_prices["date"].max(), self.dates[9])
        self.assertLessEqual(target_signals["next_execution_date"].max(), self.dates[9])

        expected_dates = [self.dates[1:4], self.dates[5:9]] * 2
        self.assertEqual(rank_ic.call_count, len(expected_dates))
        for call, dates in zip(rank_ic.call_args_list, expected_dates):
            for panel in call.args[:2]:
                self.assertEqual(panel["date"].unique().tolist(), dates.tolist())

        for out in result.values():
            if "split" in out:
                self.assertEqual(set(out["split"]), {"Discovery", "Validation"})

        evaluation = result["factor_evaluation"]
        self.assertEqual(evaluation["n_signal_days"].tolist(), [3, 4, 3, 4])
        self.assertTrue((evaluation["group_1_mean_target"] < evaluation["group_2_mean_target"]).iloc[:2].all())
        self.assertAlmostEqual(evaluation.iloc[0]["group_return_spearman"], 1.0)
        self.assertAlmostEqual(evaluation.iloc[0]["mean_long_short"], 0.04)

    def test_a_precomputed_plan_cannot_be_reused_with_changed_target_parameters(self):
        plan = pipeline.build_evaluation_plan(
            self.dates, pipeline.get_stage_splits(self.splits, "screen"),
            lookback=1, target_spec=self.target_spec, sampling_spec=SAMPLING_SPECS["daily"],
        )
        self.target_spec["params"]["horizon"] = 2
        with self.assertRaisesRegex(ValueError, "评价计划与当前阶段、因子回看、标签或采样配置不一致"):
            self.evaluate("screen", plan=plan)
        self.target.assert_not_called()

    def test_report_explains_explicit_rules_and_manual_review(self):
        manual = self.evaluate("screen")["selection_report"]
        self.assertEqual(set(manual["status"]), {"manual_review"})
        self.assertFalse(manual["proposed"].any())

        rules = [
            {"split": "Discovery", "metric": "mean_ic", "op": ">=", "threshold": 0.5},
            {"split": "Validation", "metric": "mean_long_short", "op": ">", "threshold": 0},
        ]
        report = self.evaluate("screen", selection_rules=rules)["selection_report"].set_index("factor")
        self.assertTrue(report.at["ascending", "proposed"])
        self.assertFalse(report.at["descending", "proposed"])
        self.assertAlmostEqual(report.at["descending", "Validation_mean_ic"], -1.0)
        self.assertIn("Discovery.mean_ic", report.at["ascending", "reason"])
        self.assertIn("Validation.mean_long_short", report.at["descending", "reason"])
        self.assertEqual(report.at["ascending", "reason"].count("passed"), 2)
        self.assertEqual(report.at["descending", "reason"].count("failed"), 2)

    def test_finalize_evaluates_only_locked_factors_and_reports_future_buffer(self):
        with self.assertRaisesRegex(ValueError, "已锁定"):
            self.evaluate("finalize")
        self.target.assert_not_called()

        full_panel = self.panel
        self.panel = full_panel[full_panel["date"] < self.dates[-1]]
        short = self.evaluate("finalize", selected_factors=["descending"])
        unavailable = short["signals"].set_index("signal_date").loc[self.dates[13]]
        self.assertEqual(unavailable["status"], "panel_tail")
        self.assertNotIn(self.dates[13], short["daily_rank_ic"]["date"].tolist())
        self.descending.reset_mock()
        self.target.reset_mock()

        self.panel = full_panel
        result = self.evaluate("finalize", selected_factors=["descending"])
        self.ascending.assert_not_called()
        self.descending.assert_called_once()
        self.target.assert_called_once()
        self.assertEqual(self.target.call_args.args[0]["date"].max(), self.dates[-1])
        self.assertLessEqual(self.descending.call_args.args[0]["date"].max(), self.dates[13])
        self.assertEqual(set(result["factor_evaluation"]["factor"]), {"descending"})
        final = result["daily_rank_ic"].query("split == 'Final_Test'")
        self.assertEqual(final["date"].tolist(), self.dates[10:14].tolist())
        self.assertTrue(final["rank_ic"].notna().all())
        self.assertNotIn("selection_report", result)

    def test_rejects_screen_configuration_that_would_use_final_test(self):
        with self.assertRaisesRegex(ValueError, "仅可引用"):
            self.evaluate("screen", selection_rules=[
                {"split": "Final_Test", "metric": "mean_ic", "op": ">", "threshold": 0},
            ])
        self.splits[1] = ("Validation", self.dates[5], self.dates[10], False)
        with self.assertRaisesRegex(ValueError, "互不重叠"):
            self.evaluate("screen")
        self.target.assert_not_called()
        self.ascending.assert_not_called()
        self.descending.assert_not_called()

    def test_factor_only_build_preserves_keys_and_uses_keys_for_reordered_output(self):
        panel = self.panel.assign(
            date=self.panel["date"].astype("datetime64[us]"),
            code=self.panel["code"].astype("object"),
            isST=0,
        )
        momentum = {
            "function": compute_momentum,
            "params": {"window": 1},
            "lookback": 1,
            "required_columns": ["close", "tradestatus", "isST"],
        }
        result = pipeline.build_factor_data(panel, self.dates, momentum)
        self.assertEqual(list(result.columns), ["date", "code", "factor"])
        self.assertTrue(result["date"].eq(panel["date"]).all())
        self.assertTrue(result["code"].eq(panel["code"]).all())

        self.ascending.side_effect = lambda panel, dates, sign: self.make_factor(
            panel, dates, sign,
        ).iloc[::-1]
        result = pipeline.build_factor_data(panel, self.dates, self.factors["ascending"])
        self.assertTrue(result["date"].eq(panel["date"]).all())
        self.assertTrue(result["code"].eq(panel["code"]).all())
        self.assertEqual(result["factor"].tolist(), panel["signal"].tolist())
        self.target.assert_not_called()

    def test_key_alignment_ignores_row_order_and_keeps_stocks_with_missing_labels(self):
        baseline = self.evaluate("screen")
        compute_target = TARGET_SPECS["forward_5d"]["function"]

        def shuffled_target(*args, **kwargs):
            return compute_target(*args, **kwargs).sample(frac=1, random_state=10)

        self.target.side_effect = shuffled_target
        self.panel = self.panel.sample(frac=1, random_state=2).reset_index(drop=True)
        shuffled = self.evaluate("screen")
        for table, keys in (
            ("daily_rank_ic", ["factor", "split", "date"]),
            ("daily_group_returns", ["factor", "split", "date", "group"]),
        ):
            pd.testing.assert_frame_equal(
                baseline[table].sort_values(keys).reset_index(drop=True),
                shuffled[table].sort_values(keys).reset_index(drop=True),
            )

        def sparse_target(*args, **kwargs):
            target = shuffled_target(*args, **kwargs)
            return target.loc[~(target["date"].eq(self.dates[1]) & target["code"].eq("sh.600000"))]

        self.target.side_effect = sparse_target
        sparse = self.evaluate("screen")
        first = sparse["daily_group_returns"].loc[
            lambda table: table["date"].eq(self.dates[1]) & table["factor"].eq("ascending")
        ].set_index("group")
        self.assertEqual(first["n_assigned"].tolist(), [2, 2])
        self.assertEqual(first["n_valid"].tolist(), [1, 2])
        self.assertAlmostEqual(first.at[1, "mean_target"], (100 + 2 + 2) / 100 - 1)

    def test_duplicate_callback_keys_are_rejected(self):
        def duplicated(frame):
            return pd.concat([frame, frame.iloc[[0]]], ignore_index=True)

        compute_target = TARGET_SPECS["forward_5d"]["function"]
        self.target.side_effect = lambda *args, **kwargs: duplicated(compute_target(*args, **kwargs))
        with self.assertRaisesRegex(ValueError, "重复|duplicate"):
            self.evaluate("screen")
        self.target.side_effect = None
        self.ascending.side_effect = lambda *args, **kwargs: duplicated(self.make_factor(*args, **kwargs))
        with self.assertRaisesRegex(ValueError, "重复|duplicate"):
            self.evaluate("screen")
