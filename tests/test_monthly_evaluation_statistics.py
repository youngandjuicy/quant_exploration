import unittest

import numpy as np
import pandas as pd

from quant.research.evaluation import summarize_monthly_rank_ic, summarize_rank_ic


class TestMonthlyEvaluationStatistics(unittest.TestCase):
    def test_monthly_summary_annualizes_icir_and_keeps_gaps_in_autocorrelation(self):
        ic = pd.DataFrame({
            "date": pd.to_datetime([
                "2024-05-31", "2024-01-31", "2024-06-28", "2024-04-30", "2024-02-29",
            ]),
            "rank_ic": [0.3, 0.1, np.nan, 0.2, -0.2],
            "n_stocks": [20] * 5,
        })

        summary = summarize_monthly_rank_ic(ic)
        std = np.sqrt(0.14 / 3)
        self.assertEqual(summary["n_valid_days"], 4)
        self.assertAlmostEqual(summary["mean_ic"], 0.1)
        self.assertAlmostEqual(summary["ic_std"], std)
        self.assertAlmostEqual(summary["icir"], np.sqrt(12) * 0.1 / std)
        self.assertAlmostEqual(summary["ic_t_stat"], np.sqrt(4) * 0.1 / std)
        self.assertAlmostEqual(summary["positive_ratio"], 0.75)
        # Only Feb–Jan and May–Apr form valid adjacent pairs.
        self.assertAlmostEqual(summary["ic_autocorr"], 1.0)
        self.assertAlmostEqual(summarize_rank_ic(ic)["icir"], 0.1 / std)

    def test_missing_or_constant_ic_keeps_undefined_metrics_nan(self):
        ic = pd.DataFrame({
            "date": pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-29"]),
            "rank_ic": [0.5, 0.5, 0.5],
            "n_stocks": [20] * 3,
        })
        for frame in (ic, ic.assign(rank_ic=np.nan), ic.iloc[:1], ic.iloc[:0]):
            with self.subTest(valid=frame["rank_ic"].count()):
                summary = summarize_monthly_rank_ic(frame)
                for metric in ("icir", "ic_t_stat", "ic_autocorr"):
                    self.assertTrue(np.isnan(summary[metric]))


if __name__ == "__main__":
    unittest.main()
