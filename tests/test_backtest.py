
import unittest

import pandas as pd

from quant.portfolio.backtest import build_split_schedule, run_backtests


class TestBacktestSchedule(unittest.TestCase):

    def setUp(self):

        self.trading_dates = pd.bdate_range(
            "2024-12-16",
            "2025-01-10",
        )

    def test_non_final_split_excludes_cross_boundary(self):

        schedule = build_split_schedule(
            trading_dates=self.trading_dates,
            split_name="Discovery",
            start_date="2024-12-16",
            end_date="2024-12-31",
            frequency="weekly",
            allow_future_buffer=False,
        )

        self.assertEqual(
            len(schedule),
            1,
        )

        self.assertEqual(
            schedule.iloc[0]["signal_date"],
            pd.Timestamp("2024-12-20"),
        )

        self.assertLessEqual(
            schedule.iloc[0]["next_execution_date"],
            pd.Timestamp("2024-12-31"),
        )

    def test_final_test_allows_future_buffer(self):

        schedule = build_split_schedule(
            trading_dates=self.trading_dates,
            split_name="Final_Test",
            start_date="2024-12-16",
            end_date="2024-12-31",
            frequency="weekly",
            allow_future_buffer=True,
        )

        self.assertEqual(
            len(schedule),
            2,
        )

        self.assertEqual(
            schedule.iloc[-1]["signal_date"],
            pd.Timestamp("2024-12-27"),
        )

        self.assertEqual(
            schedule.iloc[-1]["next_execution_date"],
            pd.Timestamp("2025-01-06"),
        )

    def test_final_test_requires_future_buffer(self):

        trading_dates = pd.bdate_range(
            "2024-12-16",
            "2024-12-31",
        )

        with self.assertRaisesRegex(
            ValueError,
            "未来缓冲",
        ):

            build_split_schedule(
                trading_dates=trading_dates,
                split_name="Final_Test",
                start_date="2024-12-16",
                end_date="2024-12-31",
                frequency="weekly",
                allow_future_buffer=True,
            )


class TestBacktestLifecycle(unittest.TestCase):
    def test_splits_reset_cash_and_close_last_complete_period(self):
        trading_dates = pd.bdate_range("2024-01-01", "2024-03-08")
        splits = [
            ("Discovery", "2024-01-01", "2024-01-22", False),
            ("Validation", "2024-01-23", "2024-02-12", False),
            ("Final_Test", "2024-02-13", "2024-02-23", True),
        ]
        expected_signals = {
            "Discovery": ["2024-01-05", "2024-01-12"],
            "Validation": ["2024-01-26", "2024-02-02"],
            "Final_Test": ["2024-02-16", "2024-02-23"],
        }
        expected_executions = {
            "Discovery": ["2024-01-08", "2024-01-15", "2024-01-22"],
            "Validation": ["2024-01-29", "2024-02-05", "2024-02-12"],
            "Final_Test": ["2024-02-19", "2024-02-26", "2024-03-04"],
        }
        codes = ["sh.600000", "sz.000001"]
        rows = pd.MultiIndex.from_product(
            [trading_dates, codes], names=["date", "code"]
        )
        panel = pd.DataFrame(
            {"open": 100.0, "tradestatus": pd.array([1] * len(rows), dtype="Int64")},
            index=rows,
        )
        factors = pd.DataFrame({"factor": [0, 1] * len(trading_dates)}, index=rows)

        # 每段第二次调仓时换股。第一组的两段开盘到开盘收益均为 10%。
        for name, signals in expected_signals.items():
            _, rebalance, exit_ = pd.to_datetime(expected_executions[name])
            panel.loc[(rebalance, codes), "open"] = [110, 95]
            panel.loc[(exit_, codes), "open"] = [100, 104.5]
            factors.loc[(pd.Timestamp(signals[1]), codes), "factor"] = [1, 0]

        results = run_backtests(
            factor_df=factors.reset_index(),
            daily_panel=panel.reset_index(),
            trading_dates=trading_dates,
            splits=splits,
            frequency="weekly",
            n_groups=2,
            min_stocks=2,
            buy_cost_bps=10,
            sell_cost_bps=20,
        )

        account_returns = results["group_returns"]
        spread = results["long_short_returns"]
        self.assertIn("net_value", account_returns.columns)
        self.assertNotIn("net_value", spread.columns)

        first_growth = 1.1 * (1 - 0.001)
        last_growth = 1.1 * (1 - 0.003) * (1 - 0.002)
        for name, *_ in splits:
            with self.subTest(split=name):
                schedule = results["schedule"].query("split == @name")
                dates = pd.to_datetime(expected_executions[name]).tolist()
                self.assertEqual(
                    schedule["signal_date"].tolist(),
                    pd.to_datetime(expected_signals[name]).tolist(),
                )
                self.assertEqual(schedule["execution_date"].tolist(), dates[:-1])
                self.assertEqual(schedule["next_execution_date"].tolist(), dates[1:])
                self.assertTrue(schedule["is_complete"].all())

                group = account_returns.query("split == @name and group == 1")
                first, last = group.iloc[0], group.iloc[1]
                self.assertEqual(group["cost_status"].tolist(), ["initial_cash", "ok"])
                self.assertEqual(
                    group["liquidation_status"].tolist(),
                    ["not_final_period", "liquidated"],
                )
                self.assertAlmostEqual(first["buy_turnover"], 1.0)
                self.assertAlmostEqual(first["sell_turnover"], 0.0)
                self.assertAlmostEqual(first["entry_transaction_cost"], 0.001)
                self.assertAlmostEqual(first["liquidation_cost"], 0.0)
                self.assertAlmostEqual(last["buy_turnover"], 1.0)
                self.assertAlmostEqual(last["sell_turnover"], 1.0)
                self.assertAlmostEqual(last["entry_transaction_cost"], 0.003)
                self.assertAlmostEqual(last["liquidation_sell_turnover"], 1.0)
                self.assertAlmostEqual(last["liquidation_cost"], 0.002)
                self.assertAlmostEqual(first["net_return"], first_growth - 1)
                self.assertAlmostEqual(last["net_return"], last_growth - 1)
                self.assertAlmostEqual(first["net_value"], first_growth)
                self.assertAlmostEqual(last["net_value"], first_growth * last_growth)

                performance = results["group_performance"].query(
                    "split == @name and group == 1"
                ).iloc[0]
                self.assertEqual(performance["n_periods"], 2)
                self.assertAlmostEqual(performance["total_return"], last["net_value"] - 1)
                final_spread = spread.query("split == @name").iloc[-1]
                self.assertAlmostEqual(final_spread["transaction_cost"], 0.006)


if __name__ == "__main__":
    unittest.main()
