
import unittest

import numpy as np
import pandas as pd

from quant.portfolio.costs import (
    compute_group_net_returns,
    compute_long_short_net_returns,
)


class TestPortfolioCosts(unittest.TestCase):

    # ==============================================
    # 1. 首次建仓成本 + 最终清仓成本
    # ==============================================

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

            "exit_tradestatus": [1, 1],
            "exit_open": [11.0, 20.0],
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
            liquidate_at_end=True,
        )

        row = result.iloc[0]

        # 首次建仓：买入100%
        self.assertAlmostEqual(
            row["buy_turnover"],
            1.0,
        )

        self.assertAlmostEqual(
            row["sell_turnover"],
            0.0,
        )

        # 首次建仓成本：10bp
        self.assertAlmostEqual(
            row["transaction_cost"],
            0.001,
        )

        self.assertAlmostEqual(
            row["entry_transaction_cost"],
            0.001,
        )

        # 组合毛收益：5%
        self.assertAlmostEqual(
            row["gross_return"],
            0.05,
        )

        # 最终清仓：卖出100%
        self.assertAlmostEqual(
            row["liquidation_sell_turnover"],
            1.0,
        )

        self.assertAlmostEqual(
            row["liquidation_buy_turnover"],
            0.0,
        )

        # 最终清仓成本：20bp
        self.assertAlmostEqual(
            row["liquidation_cost"],
            0.002,
        )

        self.assertEqual(
            row["liquidation_status"],
            "liquidated",
        )

        # 净收益 = (1 + 毛收益)
        #          * (1 - 建仓成本)
        #          * (1 - 清仓成本) - 1
        expected = (
            1.05
            * 0.999
            * 0.998
            - 1
        )

        self.assertAlmostEqual(
            row["net_return"],
            expected,
        )

    # ==============================================
    # 2. 权重漂移与中间调仓成本
    # ==============================================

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

            "exit_tradestatus": [1] * 4,
            "exit_open": [20.0, 10.0, 10.0, 10.0],
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
            liquidate_at_end=True,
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

        # 买入成本 0.5 * 0.001
        # 卖出成本 0.5 * 0.002
        self.assertAlmostEqual(
            second["transaction_cost"],
            0.0015,
        )

        # 最后一期还应计算清仓成本
        self.assertAlmostEqual(
            second["liquidation_cost"],
            0.002,
        )

        self.assertEqual(
            second["liquidation_status"],
            "liquidated",
        )

    # ==============================================
    # 3. 多空组合交易方向
    # ==============================================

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

    # ==============================================
    # 4. 正常计算最终清仓成本
    # ==============================================

    def test_final_liquidation_cost(self):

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

            "exit_tradestatus": [1, 1],
            "exit_open": [11.0, 20.0],
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
            liquidate_at_end=True,
        )

        row = result.iloc[0]

        self.assertAlmostEqual(
            row["entry_transaction_cost"],
            0.001,
        )

        self.assertAlmostEqual(
            row["liquidation_sell_turnover"],
            1.0,
        )

        self.assertAlmostEqual(
            row["liquidation_cost"],
            0.002,
        )

        self.assertEqual(
            row["liquidation_status"],
            "liquidated",
        )

        expected = (
            1.05
            * 0.999
            * 0.998
            - 1
        )

        self.assertAlmostEqual(
            row["net_return"],
            expected,
        )

    # ==============================================
    # 5. 退出端无法交易
    # ==============================================

    def test_unavailable_final_liquidation(self):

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
            "stock_return": [0.1, np.nan],

            "entry_tradestatus": [1, 1],
            "entry_open": [10.0, 20.0],

            "exit_tradestatus": [1, 0],
            "exit_open": [11.0, np.nan],
        })

        result = compute_group_net_returns(
            stock_returns,
            buy_cost_bps=10,
            sell_cost_bps=20,
            liquidate_at_end=True,
        )

        row = result.iloc[0]

        self.assertEqual(
            row["liquidation_status"],
            "exit_unavailable",
        )

        self.assertTrue(
            np.isnan(row["liquidation_cost"])
        )

        self.assertTrue(
            np.isnan(row["net_return"])
        )


if __name__ == "__main__":
    unittest.main()
