import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from scripts.holding_ret_monthly_account import build_quote_snapshots, simulate_account
from scripts.run_holding_ret_monthly_e009 import _combine_legs


class TestHoldingRetMonthlyAccount(unittest.TestCase):
    def run_case(self, selections, prices, bps=0):
        opens = pd.date_range("2024-02-01", periods=len(selections) + 1, freq="MS")
        schedule = pd.DataFrame({
            "signal_date": opens[:-1] - pd.Timedelta(days=1),
            "execution_date": opens[:-1],
            "next_execution_date": opens[1:],
        })
        targets = pd.DataFrame(
            [(signal, code, 1 / len(codes))
             for signal, codes in zip(schedule.signal_date, selections) for code in codes],
            columns=["signal_date", "code", "weight"],
        )
        panel = pd.DataFrame(prices, columns=["date", "code", "open", "close", "tradestatus"])
        panel["date"] = pd.to_datetime(panel["date"])
        panel["code"] = panel["code"].astype("string")
        panel["tradestatus"] = panel["tradestatus"].astype("Int64")
        quotes = build_quote_snapshots(panel, opens, codes=targets.code)
        result = simulate_account(schedule, targets, quotes, bps)
        for month in result["monthly"].itertuples():
            self.assertAlmostEqual(month.equity, month.cash + month.market_value)
            self.assertAlmostEqual(month.transaction_cost, (month.buy_amount + month.sell_amount) * bps / 10000)
            self.assertGreaterEqual(month.cash, 0)
            self.assertGreaterEqual(month.buy_amount, 0)
            self.assertGreaterEqual(month.sell_amount, 0)
        return result

    def test_suspended_entry_reserves_budget(self):
        result = self.run_case([["A", "B"]], [
            ("2024-02-01", "A", 10.0, 10.0, 0),
            ("2024-02-01", "B", 10.0, 10.0, 1),
            ("2024-03-01", "B", 20.0, 20.0, 1),
        ], bps=10)
        row = result["monthly"].iloc[0]
        self.assertAlmostEqual(row.buy_amount, 0.5 / 1.001)
        self.assertAlmostEqual(row.terminal_sell_amount, 1.0 / 1.001)
        self.assertEqual(result["unfilled"].query("code == 'A'").reason.tolist(), ["suspended"])
        self.assertAlmostEqual(result["unfilled"].query("code == 'A'").planned_amount.item(), 0.5)

    def test_sell_retries_across_suspension_and_missing_quote(self):
        prices = [
            ("2024-02-01", "A", 10.0, 12.0, 1),
            ("2024-03-01", "A", 99.0, 100.0, 0),
            ("2024-03-01", "B", 10.0, 10.0, 1),
            ("2024-04-01", "B", 10.0, 10.0, 1),
            ("2024-05-01", "A", 15.0, 15.0, 1),
            ("2024-05-01", "B", 10.0, 10.0, 1),
            ("2024-06-01", "B", 10.0, 10.0, 1),
        ]
        selections = [["A"], ["B"], ["B"], ["B"]]
        result = self.run_case(selections, prices)
        monthly = result["monthly"]
        self.assertEqual(monthly.buy_amount.iloc[1:3].tolist(), [0, 0])
        self.assertAlmostEqual(monthly.opening_sell_amount.iloc[3], 1.5)
        self.assertAlmostEqual(monthly.buy_amount.iloc[3], 1.5)
        marks = result["stale"].query("code == 'A'")
        self.assertEqual(marks.quote_reason.tolist(), ["suspended", "missing_quote"])
        self.assertEqual(marks.valuation_date.tolist(), [pd.Timestamp("2024-02-01")] * 2)
        self.assertEqual(marks.stale_days.tolist(), [29, 60])
        self.assertAlmostEqual(marks.market_value.iloc[0], 1.2)
        self.assertEqual(marks.market_value.iloc[0], marks.market_value.iloc[1])
        blocked_sales = result["unfilled"].query("code == 'A' and side == 'sell'")
        self.assertEqual(blocked_sales.reason.tolist(), ["suspended", "missing_quote"])
        self.assertTrue(result["residual"].empty)

        revised_future = [item if item[0] != "2024-05-01" or item[1] != "A"
                          else ("2024-05-01", "A", 150.0, 150.0, 1) for item in prices]
        changed = self.run_case(selections, revised_future)
        assert_frame_equal(monthly.iloc[:2], changed["monthly"].iloc[:2])
        assert_frame_equal(result["stale"], changed["stale"])

    def test_positive_costs_use_funded_amounts_and_invalid_open_keeps_residual(self):
        result = self.run_case([["A", "B"]], [
            ("2024-02-01", "A", 10.0, 12.0, 1),
            ("2024-02-01", "B", 20.0, 20.0, 1),
            ("2024-03-01", "A", None, 50.0, 1),
            ("2024-03-01", "B", 20.0, 20.0, 1),
        ], bps=20)
        row = result["monthly"].iloc[0]
        self.assertAlmostEqual(row.buy_amount, 1.0 / 1.002)
        self.assertAlmostEqual(row.terminal_sell_amount, 0.5 / 1.002)
        self.assertAlmostEqual(row.terminal_cost, row.terminal_sell_amount * 0.002)
        remaining = result["residual"].iloc[0]
        self.assertEqual(remaining.quote_reason, "invalid_open")
        self.assertEqual(remaining.valuation_price, 12.0)
        self.assertEqual(remaining.valuation_date, pd.Timestamp("2024-02-01"))
        self.assertEqual(row.n_unvalued, 0)
        fills = result["unfilled"].query("side == 'buy' and reason == 'insufficient_cash'")
        self.assertEqual(len(fills), 2)
        fractions = fills.filled_quantity / fills.planned_quantity
        self.assertAlmostEqual(fractions.iloc[0], fractions.iloc[1])

    def test_fully_tradable_zero_cost_matches_weighted_returns_and_drift(self):
        result = self.run_case([["A", "B"], ["A", "C"]], [
            ("2024-02-01", "A", 10.0, 10.0, 1),
            ("2024-02-01", "B", 20.0, 20.0, 1),
            ("2024-03-01", "A", 20.0, 20.0, 1),
            ("2024-03-01", "B", 10.0, 10.0, 1),
            ("2024-03-01", "C", 40.0, 40.0, 1),
            ("2024-04-01", "A", 16.0, 16.0, 1),
            ("2024-04-01", "C", 60.0, 60.0, 1),
        ])
        monthly = result["monthly"]
        first_return = 0.5 * (20 / 10 - 1) + 0.5 * (10 / 20 - 1)
        second_return = 0.5 * (16 / 20 - 1) + 0.5 * (60 / 40 - 1)
        self.assertAlmostEqual(monthly.net_return.iloc[0], first_return)
        self.assertAlmostEqual(monthly.net_return.iloc[1], second_return)
        self.assertAlmostEqual(monthly.net_nav.iloc[-1], (1 + first_return) * (1 + second_return))
        second = monthly.iloc[1]
        self.assertAlmostEqual(second.opening_sell_amount, 0.25 + (1.0 - 0.625))
        self.assertAlmostEqual(second.buy_amount, 0.625)
        self.assertAlmostEqual(second.terminal_sell_amount, second.equity)

    def test_synthetic_direction_and_double_leg_fees(self):
        dates = ("2024-01-31", "2024-02-01", "2024-03-01")
        rows = [{
            "signal_date": dates[0], "execution_date": dates[1], "next_execution_date": dates[2],
            "factor": factor, "split": "Discovery", "cost_bps": 10, "group": group,
            "gross_return": group * 0.01, "cost_return": group * 0.001,
            "stock_exposure": 1.0, "turnover": 1.0,
        } for factor in ("holding_ret", "holding_ret_adj") for group in range(1, 11)]
        spread = _combine_legs(pd.DataFrame(rows)).set_index("factor")
        self.assertAlmostEqual(spread.loc["holding_ret", "gross_return"], -0.09)
        self.assertAlmostEqual(spread.loc["holding_ret_adj", "gross_return"], 0.09)
        for factor, gross in [("holding_ret", -0.09), ("holding_ret_adj", 0.09)]:
            self.assertAlmostEqual(spread.loc[factor, "net_return"], gross - 0.011)


if __name__ == "__main__":
    unittest.main()
