import unittest
from unittest.mock import Mock

import numpy as np
import pandas as pd

from quant.config import load_experiment_config
from quant.research.labels import TARGET_SPECS
from quant.research.pipeline import build_factor_data, run_factor_evaluation
from quant.research.sampling import SAMPLING_SPECS


class TestMonthlyFactorEvaluation(unittest.TestCase):
    def setUp(self):
        # A weekday calendar with two explicit market holidays.
        self.dates = pd.bdate_range("2020-12-29", "2022-03-02").difference(
            pd.DatetimeIndex(["2021-02-01", "2021-07-01"])
        )
        self.splits = [
            ("Discovery", "2021-01-01", "2021-04-30", False),
            ("Validation", "2021-05-01", "2021-08-31", False),
            ("Final_Test", "2021-09-01", "2021-12-31", True),
        ]
        self.panel = pd.DataFrame([
            (date, f"sh.{600000 + stock}", stock)
            for date in self.dates
            for stock in range(20)
        ], columns=["date", "code", "stock"])
        days = (self.panel["date"] - self.dates[0]).dt.days
        self.panel["open"] = 100 + self.panel["stock"] * days / 100
        self.panel["tradestatus"] = 1
        # The January signal reverses the ranks seen on other days.
        self.panel["signal"] = -self.panel["stock"]
        january_signal = self.panel["date"].eq("2021-01-29")
        self.panel.loc[january_signal, "signal"] = self.panel.loc[january_signal, "stock"]
        self.panel.loc[january_signal, "open"] = 200.0
        self.panel.loc[self.panel["date"].eq("2021-02-26"), "open"] = 500.0
        entry = 100 + 2 * self.panel["stock"]
        self.panel.loc[self.panel["date"].eq("2021-02-02"), "open"] = entry
        self.panel.loc[self.panel["date"].eq("2021-03-01"), "open"] = (
            entry * (1 + (self.panel["stock"] + 1) / 100)
        )
        self.panel["close"] = 100.0
        self.panel.loc[self.panel["date"].eq("2021-02-08"), "close"] = (
            entry * (1 + (20 - self.panel["stock"]) / 100)
        )
        self.factor = Mock(side_effect=self.factor_values)
        self.factor_specs = {
            "holding_ret": {
                "function": self.factor, "params": {}, "lookback": 1,
                "required_columns": ["signal"],
            },
        }

    @staticmethod
    def factor_values(panel, dates):
        return panel[["date", "code"]].assign(factor=panel["signal"])

    def evaluate(
        self, *, stage="screen", panel=None, calendar=None, splits=None,
        target="monthly_open_to_open_return", sampling="monthly",
    ):
        return run_factor_evaluation(
            self.panel if panel is None else panel,
            self.dates if calendar is None else calendar,
            stage=stage,
            factor_specs=self.factor_specs,
            target_spec=TARGET_SPECS[target],
            sampling_spec=SAMPLING_SPECS[sampling],
            splits=self.splits if splits is None else splits,
            n_groups=10,
            min_stocks=10,
            selected_factors=["holding_ret"] if stage == "finalize" else None,
        )

    def test_month_end_execution_and_open_to_open_ic_and_deciles(self):
        result = self.evaluate()
        first = result["monthly_schedule"].iloc[0]
        self.assertEqual(first["split"], "Discovery")
        self.assertEqual(first["signal_date"], pd.Timestamp("2021-01-29"))
        self.assertEqual(first["execution_date"], pd.Timestamp("2021-02-02"))
        self.assertEqual(first["next_signal_date"], pd.Timestamp("2021-02-26"))
        self.assertEqual(first["next_execution_date"], pd.Timestamp("2021-03-01"))

        ic = result["monthly_rank_ic"].set_index("date").loc[first["signal_date"]]
        self.assertEqual(ic["n_stocks"], 20)
        self.assertAlmostEqual(ic["rank_ic"], 1.0)

        groups = result["monthly_group_returns"].set_index("date").loc[first["signal_date"]]
        self.assertEqual(groups["group"].tolist(), list(range(1, 11)))
        self.assertEqual(groups["n_assigned"].tolist(), [2] * 10)
        np.testing.assert_allclose(groups["mean_target"], np.arange(1.5, 20, 2) / 100)
        legs = result["monthly_long_short_returns"].set_index("date").loc[first["signal_date"]]
        self.assertAlmostEqual(legs["high_target"], 0.195)
        self.assertAlmostEqual(legs["low_target"], 0.015)
        self.assertAlmostEqual(legs["long_short_return"], 0.180)

    def test_screen_removes_cross_split_periods_and_ignores_final_test_prices(self):
        result = self.evaluate()
        self.factor.assert_called_once()
        prices, calendar = self.factor.call_args.args[:2]
        last_validation_day = pd.Timestamp("2021-08-31")
        self.assertEqual(prices["date"].max(), last_validation_day)
        self.assertEqual(calendar.max(), last_validation_day)

        schedule = result["monthly_schedule"]
        signals_by_split = schedule.assign(
            signal_date=schedule["signal_date"].dt.strftime("%Y-%m-%d")
        ).groupby("split")["signal_date"].agg(list)
        self.assertEqual(
            signals_by_split.to_dict(),
            {"Discovery": ["2021-01-29", "2021-02-26"], "Validation": ["2021-05-31", "2021-06-30"]},
        )
        discovery_exits = schedule.loc[schedule["split"].eq("Discovery"), "next_execution_date"]
        self.assertLessEqual(discovery_exits.max(), pd.Timestamp("2021-04-30"))
        self.assertLessEqual(schedule["next_execution_date"].max(), last_validation_day)

        changed = self.panel.copy()
        changed.loc[changed["date"].gt(last_validation_day), ["open", "signal"]] = [-1, 1_000]
        changed_result = self.evaluate(panel=changed)
        pd.testing.assert_frame_equal(result["monthly_rank_ic"], changed_result["monthly_rank_ic"])
        pd.testing.assert_frame_equal(result["monthly_group_returns"], changed_result["monthly_group_returns"])

    def test_month_end_sampling_can_use_the_five_session_target(self):
        result = self.evaluate(target="forward_5d")
        signal = pd.Timestamp("2021-01-29")
        plan = result["signals"].set_index("signal_date").loc[signal]
        self.assertEqual(plan["status"], "eligible")
        self.assertEqual(plan["execution_date"], pd.Timestamp("2021-02-02"))
        self.assertEqual(plan["next_execution_date"], pd.Timestamp("2021-02-08"))
        self.assertAlmostEqual(result["monthly_rank_ic"].set_index("date").at[signal, "rank_ic"], -1.0)
        self.assertAlmostEqual(
            result["monthly_long_short_returns"].set_index("date").at[signal, "long_short_return"], -0.18,
        )
        self.assertIn("ic_t_stat", result["rank_ic_summary"].columns)
        self.assertNotIn("daily_rank_ic", result)

    def test_unavailable_entries_and_exits_do_not_change_group_assignment(self):
        panel = self.panel.copy()
        panel.loc[panel["date"].eq("2021-02-02") & panel["stock"].eq(0), "tradestatus"] = 0
        panel.loc[panel["date"].eq("2021-03-01") & panel["stock"].eq(1), "open"] = 0
        panel = panel.loc[~(panel["date"].eq("2021-02-02") & panel["stock"].eq(19))]
        result = self.evaluate(panel=panel)

        signal = pd.Timestamp("2021-01-29")
        ic = result["monthly_rank_ic"].set_index("date").loc[signal]
        self.assertEqual(ic["n_stocks"], 17)
        self.assertAlmostEqual(ic["rank_ic"], 1.0)
        groups = result["monthly_group_returns"].set_index("date").loc[signal].set_index("group")
        self.assertEqual(groups.loc[1, ["n_assigned", "n_valid"]].tolist(), [2, 0])
        self.assertTrue(np.isnan(groups.at[1, "mean_target"]))
        self.assertEqual(groups.loc[10, ["n_assigned", "n_valid"]].tolist(), [2, 1])
        self.assertAlmostEqual(groups.at[10, "mean_target"], 0.19)
        coverage = result["target_coverage"].loc[lambda table: table["split"].eq("Discovery")]
        reasons = coverage.set_index("target_status")["n_rows"]
        for reason in ("entry_not_trading", "invalid_exit_price", "missing_entry_record"):
            self.assertEqual(reasons.at[reason], 1)

    def test_finalize_honors_buffer_but_excludes_incomplete_periods(self):
        def final_schedule(**kwargs):
            schedule = self.evaluate(stage="finalize", **kwargs)["monthly_schedule"]
            return schedule[schedule["split"].eq("Final_Test")].reset_index(drop=True)

        full = final_schedule()
        self.assertEqual(
            full["signal_date"].dt.strftime("%Y-%m-%d").tolist(),
            ["2021-09-30", "2021-10-29", "2021-11-30", "2021-12-31"],
        )
        self.assertEqual(full.iloc[-1]["execution_date"], pd.Timestamp("2022-01-03"))
        self.assertEqual(full.iloc[-1]["next_execution_date"], pd.Timestamp("2022-02-01"))

        no_buffer = [*self.splits[:2], ("Final_Test", "2021-09-01", "2021-12-31", False)]
        self.assertEqual(
            final_schedule(splits=no_buffer)["signal_date"].tolist(),
            full["signal_date"].iloc[:2].tolist(),
        )

        # The snapshot can have a complete January calendar but only partial January quotes.
        short_panel = self.panel.loc[self.panel["date"].le("2022-01-20")]
        for calendar, reason in (
            (self.dates, "panel_tail"),
            (self.dates[self.dates <= "2022-01-20"], "calendar_tail"),
        ):
            with self.subTest(calendar_end=calendar.max()):
                short = final_schedule(panel=short_panel, calendar=calendar)
                self.assertEqual(short["signal_date"].tolist(), full["signal_date"].iloc[:3].tolist())
                self.assertEqual(short.iloc[-1]["next_execution_date"], pd.Timestamp("2022-01-03"))
                check = self.evaluate(stage="finalize", panel=short_panel, calendar=calendar)["signals"]
                self.assertEqual(check.set_index("signal_date").at[pd.Timestamp("2021-12-31"), "status"], reason)

    def test_market_endpoint_gap_reported_separately_from_an_incomplete_tail(self):
        panel = self.panel.loc[~self.panel["date"].eq("2021-02-02")]
        signals = self.evaluate(panel=panel)["signals"].set_index("signal_date")
        self.assertEqual(signals.at[pd.Timestamp("2021-01-29"), "status"], "missing_market_entry")
        self.assertEqual(signals.at[pd.Timestamp("2021-03-31"), "status"], "split_exit")

    def test_monthly_target_rejects_daily_sampling(self):
        with self.assertRaisesRegex(ValueError, "monthly_open_to_open_return.*monthly|monthly.*daily"):
            self.evaluate(sampling="daily")

    def test_builtin_factors_support_all_registered_compatible_combinations(self):
        dates = pd.bdate_range("2019-10-01", self.dates[0], inclusive="left").union(self.dates)
        panel = pd.DataFrame([
            (date, f"sh.{600000 + stock}", day, stock + 1)
            for day, date in enumerate(dates)
            for stock in range(10)
        ], columns=["date", "code", "day", "stock"])
        panel["open"] = 10 * (1 + panel["day"] * panel["stock"] / 10_000)
        panel["close"] = panel["open"] * (1 + panel["stock"] / 1_000)
        panel["volume"] = 100
        panel["amount"] = panel["open"] * panel["volume"]
        panel["turn"] = 5.0
        panel["isST"] = 0
        panel["tradestatus"] = 1

        for factor in ("momentum", "holding_ret"):
            signal = pd.Timestamp("2021-01-29")
            spec = load_experiment_config(factors=[factor])["factor_specs"][factor]
            through_signal = panel["date"].le(signal)
            full = build_factor_data(panel, dates, spec)
            prefix = build_factor_data(panel.loc[through_signal], dates[dates <= signal], spec)
            pd.testing.assert_frame_equal(
                full.loc[full["date"].eq(signal)].reset_index(drop=True),
                prefix.loc[prefix["date"].eq(signal)].reset_index(drop=True),
            )
            for target, sampling in (
                ("forward_5d", "daily"),
                ("forward_5d", "monthly"),
                ("monthly_open_to_open_return", "monthly"),
            ):
                with self.subTest(factor=factor, target=target, sampling=sampling):
                    settings = load_experiment_config(factors=[factor], target=target, sampling=sampling)
                    result = run_factor_evaluation(
                        panel, dates, stage="screen", splits=self.splits, n_groups=5, min_stocks=10,
                        factor_specs=settings["factor_specs"], target_spec=settings["target_spec"],
                        sampling_spec=settings["sampling_spec"],
                    )
                    summary = result["rank_ic_summary"]
                    self.assertEqual(set(summary["factor"]), {factor})
                    self.assertEqual(set(summary["split"]), {"Discovery", "Validation"})
                    self.assertTrue(summary["n_valid_days"].gt(0).all())
                    self.assertEqual("ic_t_stat" in summary.columns, sampling == "monthly")


if __name__ == "__main__":
    unittest.main()
