"""Same-day market aggregation of the stock-level chip-return factor."""

import numpy as np
import pandas as pd


_KEYS = ["date", "code"]
WEIGHT_SOURCES = (
    "reported_float_market_value",
    "float_shares_raw_close",
    "implied_float_shares_raw_close",
    "turnover_amount_proxy",
)


def _numbers(frame, column):
    return pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float, na_value=np.nan)


def _positive(values):
    return np.isfinite(values) & (values > 0)


def build_float_market_weights(panel):
    """Resolve the best available positive float-value weight for each stock-day.

    The optional `unadjusted_close` is an explicitly sourced raw close. A
    generic BaoStock `close` is only usable for this purpose with adjustflag=3.
    BaoStock turn is 100 times daily traded shares divided by float shares.
    The fallback uses VWAP, so amount divided by the turnover fraction is a
    VWAP-valued float proxy. No previous or following row is consulted.
    """
    if not set(_KEYS).issubset(panel.columns):
        raise ValueError("Weight inputs require date and code.")
    weight = np.full(len(panel), np.nan)
    sources = np.full(len(panel), -1, dtype=np.int8)

    def assign(values, source, usable):
        take = (sources < 0) & usable & _positive(values)
        weight[take] = values[take]
        sources[take] = source

    if "float_market_value" in panel:
        assign(_numbers(panel, "float_market_value"), 0, True)

    raw_close = None
    if {"close", "adjustflag"}.issubset(panel.columns):
        raw_close = np.where(_numbers(panel, "adjustflag") == 3, _numbers(panel, "close"), np.nan)
    if "unadjusted_close" in panel:
        explicit_close = _numbers(panel, "unadjusted_close")
        raw_close = np.where(_positive(explicit_close), explicit_close, np.nan if raw_close is None else raw_close)

    with np.errstate(divide="ignore", invalid="ignore", over="ignore", under="ignore"):
        if raw_close is not None and "float_shares" in panel:
            shares = _numbers(panel, "float_shares")
            assign(shares * raw_close, 1, _positive(shares) & _positive(raw_close))
        if "turn" in panel:
            turn = _numbers(panel, "turn")
            fraction = turn / 100
            valid_turn = (turn > 0) & (turn <= 100)
            if raw_close is not None and "volume" in panel:
                volume = _numbers(panel, "volume")
                assign(volume / fraction * raw_close, 2, valid_turn & _positive(volume) & _positive(raw_close))
            if "amount" in panel:
                amount = _numbers(panel, "amount")
                assign(amount / fraction, 3, valid_turn & _positive(amount))

    observed = np.unique(sources[sources >= 0])
    if observed.size == 1:
        method = WEIGHT_SOURCES[observed[0]]
    elif observed.size == 0:
        method = "unavailable"
    else:
        method = "mixed_float_market_value_weights"
    return panel[_KEYS].assign(
        float_market_value=weight,
        weight_source=pd.Categorical.from_codes(sources, categories=WEIGHT_SOURCES),
    ), method


def _market_keys(frame, value_column):
    missing = {*_KEYS, value_column}.difference(frame.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}.")
    keys = pd.DataFrame({
        "date": pd.to_datetime(frame["date"], errors="coerce").dt.normalize().to_numpy(dtype="datetime64[ns]"),
        "code": frame["code"].astype("string").str.strip().reset_index(drop=True),
    })
    if keys.isna().any().any() or keys["code"].eq("").any():
        raise ValueError("Invalid date or stock code.")
    if keys.duplicated().any():
        raise ValueError("Duplicate (date, code) keys.")
    return keys


def _ratio(numerator, denominator):
    return numerator / denominator.where(denominator > 0)


def compute_mkt_holding_ret(holding_ret, weights):
    """Aggregate finite factors using positive same-day weights in the factor universe.

    Market weight coverage is relative to all observable positive weights
    among the same day's factor input rows. Missing weights have no estimated
    mass in that denominator. An empty valid sample produces a missing metric.
    """
    stocks = _market_keys(holding_ret, "factor")
    values = _market_keys(weights, "float_market_value")
    values["weight"] = _numbers(weights, "float_market_value")
    has_sources = "weight_source" in weights
    if has_sources:
        values["weight_source"] = weights["weight_source"].reset_index(drop=True)
    if stocks.equals(values[_KEYS]):
        aligned = values
    else:
        aligned = stocks.merge(values, on=_KEYS, how="left", validate="one_to_one")

    dates = aligned["date"]
    factor = _numbers(holding_ret, "factor")
    weight = aligned["weight"].to_numpy()
    valid_weight = _positive(weight)
    valid_factor = np.isfinite(factor)
    eligible = valid_weight & valid_factor
    available_weight = aligned["weight"].where(valid_weight)
    sample_weight = available_weight.where(eligible)

    counts = pd.DataFrame({
        "n_eligible": 1,
        "n_valid_weight": valid_weight,
        "n_valid_factor": valid_factor,
        "n_valid": eligible,
        "n_weight_missing": np.isnan(weight),
        "n_weight_nonpositive": np.isfinite(weight) & (weight <= 0),
        "n_weight_nonfinite": np.isinf(weight),
    }).groupby(dates).sum()
    daily = counts.assign(
        total_available_weight=available_weight.groupby(dates).sum(),
        total_valid_weight=sample_weight.groupby(dates).sum(),
        max_valid_weight=sample_weight.groupby(dates).max(),
        median_valid_weight=sample_weight.groupby(dates).median(),
    )
    daily["market_weight_coverage"] = _ratio(daily["total_valid_weight"], daily["total_available_weight"])
    daily["factor_sample_coverage"] = _ratio(daily["n_valid"], daily["n_valid_factor"])
    daily["weight_count_coverage"] = _ratio(daily["n_valid_weight"], daily["n_eligible"])
    daily["max_weight_share"] = _ratio(daily["max_valid_weight"], daily["total_valid_weight"])
    daily["max_weight_to_median"] = _ratio(daily["max_valid_weight"], daily["median_valid_weight"])

    is_max = eligible & sample_weight.eq(dates.map(daily["max_valid_weight"]))
    daily["max_weight_code"] = aligned.loc[is_max].groupby("date")["code"].min()
    shares = _ratio(sample_weight, dates.map(daily["total_valid_weight"]))
    daily["mkt_holding_ret"] = (shares * np.where(eligible, factor, np.nan)).groupby(dates).sum(min_count=1)

    if has_sources:
        for source in WEIGHT_SOURCES:
            rows = eligible & aligned["weight_source"].eq(source).fillna(False)
            daily[f"n_used_{source}"] = rows.groupby(dates).sum()
            daily[f"used_weight_{source}"] = sample_weight.where(rows).groupby(dates).sum()
    return daily.reset_index()[["date", "mkt_holding_ret", *daily.columns.drop("mkt_holding_ret")]]
