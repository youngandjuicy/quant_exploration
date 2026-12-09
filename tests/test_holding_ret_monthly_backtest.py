import unittest

import numpy as np
import pandas as pd

from scripts.run_holding_ret_monthly_backtest import build_stock_returns, evaluate_periods


class TestHoldingRetMonthlyBacktest(unittest.TestCase):
    def setUp(self):
        signal, entry, exit_ = pd.to_datetime(["2024-01-31", "2024-02-01", "2024-03-01"])
        self.portfolio = pd.DataFrame({
            "signal_date": [signal, signal],
            "execution_date": [entry, entry],
            "next_execution_date": [exit_, exit_],
            "code": ["sh.600001", "sh.600002"],
            "group": [1, 10],
            "weight": [1.0, 1.0],
        })
        self.quotes = pd.DataFrame({
            "date": [entry, exit_, entry, exit_],
            "code": ["sh.600001", "sh.600001", "sh.600002", "sh.600002"],
            "open": [100.0, 110.0, 100.0, 102.0],
            "tradestatus": pd.array([1, 1, 1, 1], dtype="Int64"),
            "adjustflag": pd.array([1, 1, 1, 1], dtype="Int64"),
        })

    def test_bad_exit_prices_do_not_change_signal_membership(self):
        for outcome in ("unexpected_adjustflag", "not_trading", "missing_quote"):
            with self.subTest(outcome=outcome):
                quotes = self.quotes.copy()
                if outcome == "unexpected_adjustflag":
                    quotes.loc[3, "adjustflag"] = 3
                elif outcome == "not_trading":
                    quotes.loc[3, "tradestatus"] = 0
                else:
                    quotes = quotes.drop(index=3)
                original = quotes.copy()
                holdings = build_stock_returns(self.portfolio, quotes).set_index("group")

                pd.testing.assert_frame_equal(quotes, original)
                self.assertAlmostEqual(holdings.loc[1, "stock_return"], 0.10)
                self.assertEqual(holdings.loc[10, "weight"], 1.0)
                self.assertEqual(holdings.loc[10, "entry_quote_status"], "ok")
                self.assertEqual(holdings.loc[10, "exit_quote_status"], outcome)
                self.assertTrue(np.isnan(holdings.loc[10, "stock_return"]))

    def test_strategy_directions_and_standard_costs(self):
        holdings = build_stock_returns(self.portfolio, self.quotes)
        for factor, gross, long, short in [("holding_ret", 0.08, 1, 10), ("holding_ret_adj", -0.08, 10, 1)]:
            with self.subTest(factor=factor):
                groups, spread, _ = evaluate_periods(holdings, factor, "Discovery", 10)
                row = spread.iloc[0]
                self.assertEqual((row.long_group, row.short_group), (long, short))
                self.assertAlmostEqual(row.long_short_gross_return, gross)
                self.assertAlmostEqual(row.transaction_cost, 0.002)
                self.assertAlmostEqual(row.net_long_short_return, gross - 0.002)
                group = groups.set_index("group").loc[1]
                self.assertAlmostEqual(group.net_return, 1.10 * 0.999**2 - 1.0)
                self.assertAlmostEqual(group.buy_turnover, 1.0)
                self.assertAlmostEqual(group.liquidation_sell_turnover, 1.0)

    def test_bad_previous_exit_blocks_next_cost_even_with_finite_new_returns(self):
        self.quotes.loc[3, "adjustflag"] = 3
        signal, entry, exit_ = pd.to_datetime(["2024-02-29", "2024-03-01", "2024-04-01"])
        later = self.portfolio.assign(
            signal_date=signal, execution_date=entry, next_execution_date=exit_, code=["sh.600003", "sh.600004"],
        )
        later_quotes = self.quotes.assign(
            date=[entry, exit_, entry, exit_], adjustflag=1,
            code=["sh.600003", "sh.600003", "sh.600004", "sh.600004"],
        )
        holdings = build_stock_returns(
            pd.concat([self.portfolio, later], ignore_index=True),
            pd.concat([self.quotes, later_quotes], ignore_index=True),
        )
        groups, _, performance = evaluate_periods(holdings, "holding_ret", "Discovery", 10)
        group = groups.loc[groups["group"].eq(10)].sort_values("execution_date")
        self.assertTrue(np.isnan(group.iloc[0].gross_return))
        self.assertAlmostEqual(group.iloc[1].gross_return, 0.02)
        self.assertEqual(group.iloc[1].cost_status, "previous_period_incomplete")
        self.assertTrue(group.net_nav.isna().all())
        row = performance.loc[performance["group"].eq(10) & performance["return_type"].eq("net")].iloc[0]
        self.assertEqual(row.performance_status, "incomplete_returns")
        self.assertEqual(row.n_invalid_periods, 2)

