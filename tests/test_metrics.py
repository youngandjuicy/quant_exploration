
import unittest

import numpy as np
import pandas as pd

from quant.portfolio.metrics import (
    compute_performance_metrics,
    compute_group_performance,
    compute_long_short_performance,
)


class TestPortfolioMetrics(unittest.TestCase):

    def test_performance_metrics(self):

        returns = pd.Series([
            0.10,
            -0.05,
            0.02,
        ])

        result = compute_performance_metrics(
            returns,
            periods_per_year=12,
        )

        expected_nav = np.prod([
            1.10,
            0.95,
            1.02,
        ])

        self.assertEqual(
            result["n_periods"],
            3,
        )

        self.assertAlmostEqual(
            result["total_return"],
            expected_nav - 1,
        )

        self.assertAlmostEqual(
            result["annualized_return"],
            expected_nav ** 4 - 1,
        )

        self.assertAlmostEqual(
            result["annualized_volatility"],
            returns.std(ddof=1) * np.sqrt(12),
        )

        self.assertAlmostEqual(
            result["max_drawdown"],
            -0.05,
        )

        self.assertAlmostEqual(
            result["win_rate"],
            2 / 3,
        )

    def test_trailing_missing_return(self):

        returns = pd.Series([
            0.01,
            0.02,
            np.nan,
        ])

        result = compute_performance_metrics(
            returns,
            periods_per_year=12,
        )

        self.assertEqual(
            result["n_periods"],
            2,
        )

        with self.assertRaises(ValueError):

            compute_performance_metrics(
                pd.Series([0.01, np.nan, 0.02]),
                periods_per_year=12,
            )

    def test_group_and_long_short_performance(self):

        dates = pd.date_range(
            "2024-01-01",
            periods=3,
            freq="MS",
        )

        group_returns = pd.DataFrame({

            "execution_date": list(dates) * 2,

            "group": [1] * 3 + [10] * 3,

            "net_return": [
                0.01, -0.02, 0.03,
                0.02, 0.01, -0.01,
            ],
        })

        group_result = compute_group_performance(
            group_returns,
            periods_per_year=12,
        )

        self.assertEqual(
            len(group_result),
            2,
        )

        self.assertEqual(
            group_result["group"].tolist(),
            [1, 10],
        )

        long_short_returns = pd.DataFrame({

            "execution_date": dates,

            "net_long_short_return": [
                0.01,
                0.03,
                -0.04,
            ],
        })

        long_short_result = compute_long_short_performance(
            long_short_returns,
            periods_per_year=12,
        )

        self.assertEqual(
            long_short_result["n_periods"],
            3,
        )

        self.assertAlmostEqual(
            long_short_result["win_rate"],
            2 / 3,
        )


if __name__ == "__main__":
    unittest.main()
