import unittest
from unittest.mock import Mock, patch

import pandas as pd

from quant.research import pipeline
from quant.research.factors import compute_momentum
from quant.research.labels import compute_forward_return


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
        self.target = Mock(wraps=compute_forward_return)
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
            "name": "one_day",
            "function": self.target,
            "params": {"horizon": 1},
            "horizon": 1,
            "required_columns": ["open", "close", "tradestatus"],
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

        for producer in (self.ascending, self.descending, self.target):
            producer.assert_called_once()
            prices, calendar = producer.call_args.args[:2]
            self.assertEqual(prices["date"].min(), self.dates[0])
            self.assertEqual(prices["date"].max(), self.dates[9])
            self.assertTrue(calendar.equals(self.dates[:10]))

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

    def test_finalize_evaluates_only_locked_factors_and_requires_future_buffer(self):
        with self.assertRaisesRegex(ValueError, "已锁定"):
            self.evaluate("finalize")
        self.target.assert_not_called()

        full_panel = self.panel
        self.panel = full_panel[full_panel["date"] < self.dates[-1]]
        with self.assertRaisesRegex(ValueError, "日期覆盖"):
            self.evaluate("finalize", selected_factors=["descending"])
        self.target.assert_not_called()

        self.panel = full_panel
        result = self.evaluate("finalize", selected_factors=["descending"])
        self.ascending.assert_not_called()
        self.descending.assert_called_once()
        self.target.assert_called_once()
        self.assertEqual(self.target.call_args.args[0]["date"].max(), self.dates[-1])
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
        self.target_spec["params"]["horizon"] = 2
        with self.assertRaisesRegex(ValueError, "截尾 horizon"):
            self.evaluate("screen")
        self.target_spec["params"]["horizon"] = 1
        self.splits[1] = ("Validation", self.dates[5], self.dates[10], False)
        with self.assertRaisesRegex(ValueError, "互不重叠"):
            self.evaluate("screen")
        self.target.assert_not_called()
        self.ascending.assert_not_called()
        self.descending.assert_not_called()

    def test_factor_only_build_preserves_keys_and_checks_row_alignment(self):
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
        with self.assertRaisesRegex(ValueError, "逐行对齐"):
            pipeline.build_factor_data(panel, self.dates, self.factors["ascending"])
        self.target.assert_not_called()
