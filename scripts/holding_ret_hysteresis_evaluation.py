"""Reconstruct E010 research diagnostics from published factor evaluations."""

import numpy as np
import pandas as pd

from quant.research.evaluation import (
    compute_group_monotonicity,
    compute_long_short_returns,
    summarize_group_returns,
    summarize_long_short_returns,
    summarize_monthly_rank_ic,
)

RAW = "holding_ret"
ZERO = "holding_ret_adj"
PERIOD = ["split", "date"]
GROUP_KEYS = [*PERIOD, "group"]
GROUP_VALUES = ["mean_target", "n_assigned", "n_valid"]
REVERSE_REFERENCE_BPS = 200


def _read_monthly(path):
    return pd.read_csv(path, parse_dates=["date"])


def _matched_rows(frame, keys):
    return frame.merge(keys, on=PERIOD, how="inner", validate="many_to_one")


def _reverse_groups(threshold_dir, raw, zero, market):
    # E006 at +2% supplies exact negative-direction groups for certain positive-M months.
    # Reversing old group labels would mishandle rounding and ties at group boundaries.
    candidate_market = _read_monthly(threshold_dir / "threshold_market_state.csv")
    candidate_market = candidate_market.loc[candidate_market.threshold_bps.eq(REVERSE_REFERENCE_BPS)]
    candidate_market = candidate_market.merge(market, on=PERIOD, suffixes=("_e006", ""), validate="one_to_one")
    np.testing.assert_allclose(candidate_market["mkt_holding_ret_e006"], candidate_market["mkt_holding_ret"])
    np.testing.assert_array_equal(
        candidate_market["direction"],
        np.sign(candidate_market["mkt_holding_ret"] - REVERSE_REFERENCE_BPS / 10_000),
    )

    candidate = _read_monthly(threshold_dir / "threshold_group_returns.csv")
    candidate = candidate.loc[candidate.threshold_bps.eq(REVERSE_REFERENCE_BPS), GROUP_KEYS + GROUP_VALUES]
    pd.testing.assert_frame_equal(
        candidate[PERIOD].drop_duplicates().sort_values(PERIOD, ignore_index=True),
        candidate_market[PERIOD].sort_values(PERIOD, ignore_index=True),
    )
    for control, condition in (
        (raw, candidate_market["direction"].eq(1)),
        (zero, candidate_market["direction"].eq(-1) & candidate_market["mkt_holding_ret"].lt(0)),
    ):
        dates = candidate_market.loc[condition, PERIOD]
        expected = _matched_rows(control, dates)[GROUP_KEYS + GROUP_VALUES]
        observed = _matched_rows(candidate, dates)
        pd.testing.assert_frame_equal(
            observed.sort_values(GROUP_KEYS, ignore_index=True),
            expected.sort_values(GROUP_KEYS, ignore_index=True),
            check_exact=True,
        )

    dates = candidate_market.loc[candidate_market["direction"].eq(-1), PERIOD]
    return _matched_rows(candidate, dates).assign(group_source="e006_static_200bps")


def _summarize(ic, groups):
    summaries, spreads = [], []
    for (factor, split), factor_ic in ic.groupby(["factor", "split"], sort=False):
        factor_groups = groups.loc[groups.factor.eq(factor) & groups.split.eq(split)]
        grouped = summarize_group_returns(factor_groups)
        spread = compute_long_short_returns(factor_groups, low_group=1, high_group=10)
        long_short = summarize_long_short_returns(spread)
        summaries.append({
            "factor": factor, "split": split,
            "signal_start": factor_ic.date.min(), "signal_end": factor_ic.date.max(),
            "n_signal_days": len(factor_ic),
            **summarize_monthly_rank_ic(factor_ic),
            **compute_group_monotonicity(grouped),
            "n_valid_long_short_days": long_short["n_valid_days"],
            "mean_long_short": long_short["mean_long_short"],
            "long_short_std": long_short["long_short_std"],
            "long_short_positive_ratio": long_short["positive_ratio"],
            **{
                f"group_{row.group}_mean_target": row.mean_target
                for row in grouped.itertuples(index=False)
            },
        })
        spreads.append(spread.assign(factor=factor, split=split))
    return pd.DataFrame(summaries), pd.concat(spreads, ignore_index=True)


def evaluate_hysteresis(finalize_dir, threshold_dir, states):
    """Return factor/IC/decile/spread tables using E007 IC and matched published deciles.

    states has one row per date and hysteresis factor with date, factor, state and
    mkt_holding_ret. It may include extra state months outside the E007 evaluation schedule.
    """
    ic = _read_monthly(finalize_dir / "monthly_rank_ic.csv")
    groups = _read_monthly(finalize_dir / "monthly_group_returns.csv")
    raw_ic = ic.loc[ic.factor.eq(RAW), PERIOD + ["rank_ic", "n_stocks"]]
    zero_ic = ic.loc[ic.factor.eq(ZERO), PERIOD + ["rank_ic", "n_stocks"]]
    raw_groups = groups.loc[groups.factor.eq(RAW), GROUP_KEYS + GROUP_VALUES]
    zero_groups = groups.loc[groups.factor.eq(ZERO), GROUP_KEYS + GROUP_VALUES]
    market = states[["date", "mkt_holding_ret"]].drop_duplicates().merge(
        raw_ic[PERIOD], on="date", validate="one_to_one",
    )
    if len(market) != len(raw_ic) or market["mkt_holding_ret"].isna().any():
        raise ValueError("E010 needs market values for all archived E007 evaluation months.")

    checks = raw_ic.merge(zero_ic, on=PERIOD, suffixes=("_raw", "_zero"), validate="one_to_one")
    checks = checks.merge(market, on=PERIOD, validate="one_to_one")
    if len(checks) != len(raw_ic) or len(zero_ic) != len(raw_ic):
        raise ValueError("E007 raw and adjusted IC must have matching dates.")
    np.testing.assert_array_equal(checks.n_stocks_raw, checks.n_stocks_zero)
    np.testing.assert_allclose(
        checks.rank_ic_raw * np.sign(checks.mkt_holding_ret), checks.rank_ic_zero,
        rtol=0, atol=1e-12,
    )

    reverse = _reverse_groups(threshold_dir, raw_groups, zero_groups, market)
    negative_dates = market.loc[market.mkt_holding_ret.lt(0), PERIOD]
    negative = _matched_rows(zero_groups, negative_dates).assign(group_source="e007_zero_threshold")
    reverse_fallback = reverse.loc[~reverse.date.isin(negative_dates.date)]
    deciles = pd.concat([
        raw_groups.assign(state=1, group_source="e007_raw"),
        pd.concat([negative, reverse_fallback], ignore_index=True).assign(state=-1),
    ], ignore_index=True)
    if deciles.duplicated(GROUP_KEYS + ["state"]).any():
        raise ValueError("E010 direction/date/decile sources must be unique.")

    candidate = states[["date", "factor", "state"]].merge(raw_ic, on="date", validate="many_to_one")
    if (
        candidate.empty
        or candidate.duplicated(["factor", "date"]).any()
        or not candidate.groupby("factor").size().eq(len(raw_ic)).all()
        or not candidate.state.isin([-1, 1]).all()
    ):
        raise ValueError("E010 needs one finite +/-1 state per factor and E007 evaluation date.")
    candidate["rank_ic"] *= candidate["state"]
    candidate_deciles = candidate[["factor", *PERIOD, "state"]].merge(
        deciles, on=PERIOD + ["state"], how="left", validate="many_to_many",
    )
    if (
        candidate_deciles.group.isna().any()
        or not candidate_deciles.groupby(["factor", *PERIOD]).group.nunique().eq(10).all()
    ):
        raise ValueError("Exact archived factor deciles are unavailable for an E010 month/direction.")
    candidate_deciles["group"] = candidate_deciles["group"].astype(int)

    all_ic = pd.concat([ic, candidate[ic.columns]], ignore_index=True)
    all_groups = pd.concat([
        groups.assign(group_source="e007_finalize"),
        candidate_deciles[[*groups.columns, "group_source"]],
    ], ignore_index=True)
    summary, spreads = _summarize(all_ic, all_groups)
    expected = pd.read_csv(
        finalize_dir / "factor_evaluation.csv", parse_dates=["signal_start", "signal_end"],
    )
    controls = summary.loc[summary.factor.isin([RAW, ZERO]), expected.columns]
    pd.testing.assert_frame_equal(
        controls.sort_values(["factor", "split"], ignore_index=True),
        expected.sort_values(["factor", "split"], ignore_index=True),
        check_dtype=False,
        rtol=1e-10,
        atol=1e-12,
    )
    return {
        "factor_evaluation": summary,
        "monthly_rank_ic": all_ic,
        "monthly_group_returns": all_groups,
        "monthly_long_short_returns": spreads,
    }
