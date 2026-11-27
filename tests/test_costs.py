
import unittest

import numpy as np
import pandas as pd

from quant.portfolio.costs import (
    compute_group_net_returns,
    compute_long_short_net_returns,
)


class TestPortfolioCosts(unittest.TestCase):

    def test_initial_construction_cost(self):

        stock_returns = pd.DataFrame({
            "signal_date": pd.to_datetime([
                "2024-01-05",
                "2024-01-05",
            ]),
            "execution_date": pd.to_datetime([
                "2024-01-08",
                "2024-01-08",
            ]),
            "next_execution_date": pd.to_datetime([
                "2024-01-15",
                "2024-01-15",
            ]),
            "code": ["A", "B"],
            "group": [1, 1],
            "weight": [0.5, 0.5],
            "stock_return": [0.1, 0.0],
            "entry_tradestatus": [1, 1],
            "entry_open": [10.0, 20.0],
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
        )

        row = result.iloc[0]

        self.assertAlmostEqual(
            row["buy_turnover"],
            1.0,
        )

        self.assertAlmostEqual(
            row["sell_turnover"],
            0.0,
        )

        self.assertAlmostEqual(
            row["transaction_cost"],
            0.001,
        )

        self.assertAlmostEqual(
            row["gross_return"],
            0.05,
        )

        self.assertAlmostEqual(
            row["net_return"],
            (1.05 * 0.999) - 1,
        )

    def test_weight_drift_and_rebalance_cost(self):

        stock_returns = pd.DataFrame({

            "signal_date": pd.to_datetime([
                "2024-01-05",
                "2024-01-05",
                "2024-01-12",
                "2024-01-12",
            ]),

            "execution_date": pd.to_datetime([
                "2024-01-08",
                "2024-01-08",
                "2024-01-15",
                "2024-01-15",
            ]),

            "next_execution_date": pd.to_datetime([
                "2024-01-15",
                "2024-01-15",
                "2024-01-22",
                "2024-01-22",
            ]),

            "code": ["A", "B", "A", "C"],
            "group": [1, 1, 1, 1],

            "weight": [
                0.5, 0.5,
                0.5, 0.5,
            ],

            "stock_return": [
                1.0, 0.0,
                0.0, 0.0,
            ],

            "entry_tradestatus": [1] * 4,
            "entry_open": [10.0] * 4,
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
        )

        self.assertEqual(len(result), 2)

        second = result.iloc[1]

        # A、B、C 调整后的实际交易
        self.assertAlmostEqual(
            second["buy_turnover"],
            0.5,
        )

        self.assertAlmostEqual(
            second["sell_turnover"],
            0.5,
        )

        self.assertAlmostEqual(
            second["one_way_turnover"],
            0.5,
        )

        self.assertAlmostEqual(
            second["total_turnover"],
            1.0,
        )

        self.assertAlmostEqual(
            second["transaction_cost"],
            0.0015,
        )

    def test_long_short_cost_direction(self):

        stock_returns = pd.DataFrame({

            "signal_date": pd.to_datetime([
                "2024-01-05",
            ] * 4),

            "execution_date": pd.to_datetime([
                "2024-01-08",
            ] * 4),

            "next_execution_date": pd.to_datetime([
                "2024-01-15",
            ] * 4),

            "code": ["A", "B", "C", "D"],

            "group": [1, 1, 2, 2],

            "weight": [0.5] * 4,

            "stock_return": [
                0.02, 0.02,
                0.10, 0.10,
            ],

            "entry_tradestatus": [1] * 4,
            "entry_open": [10.0] * 4,
        })

        result = compute_long_short_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
        )

        row = result.iloc[0]

        # 做多第二组：买入100%
        self.assertAlmostEqual(
            row["long_buy_turnover"],
            1.0,
        )

        # 做空第一组：卖出100%
        self.assertAlmostEqual(
            row["short_sell_turnover"],
            1.0,
        )

        # 多空毛收益
        self.assertAlmostEqual(
            row["long_short_gross_return"],
            0.08,
        )

        # 多头买入成本0.1%
        # 空头卖出成本0.2%
        self.assertAlmostEqual(
            row["transaction_cost"],
            0.003,
        )

        self.assertAlmostEqual(
            row["net_long_short_return"],
            0.077,
        )


if __name__ == "__main__":
    unittest.main()
