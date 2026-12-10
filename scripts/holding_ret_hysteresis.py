"""Causal monthly market regime update for the E010 study."""

import math
from numbers import Real

import numpy as np
import pandas as pd


def compute_hysteresis_states(market_returns: pd.Series, threshold: float) -> pd.DataFrame:
    """Apply a closed hysteresis band to ordered market returns in decimal units.

    Finite observations initialize the state with their own sign, including zero.
    A missing observation carries the last state when one exists. State changes
    after initialization include a move from a neutral initial state to +/-1.
    """
    if isinstance(threshold, bool) or not isinstance(threshold, Real) or not (
        math.isfinite(threshold) and threshold > 0
    ):
        raise ValueError("The hysteresis threshold must be finite and positive.")
    if not market_returns.index.is_unique or not market_returns.index.is_monotonic_increasing:
        raise ValueError("Market observation dates must be unique and in chronological order.")

    values = pd.to_numeric(market_returns, errors="raise").to_numpy(dtype=float, na_value=np.nan)
    state = math.nan
    records = []
    for market_return in values:
        missing = not math.isfinite(market_return)
        initialized = not math.isnan(state)
        if missing:
            status = "held_missing" if initialized else "uninitialized_missing"
        elif not initialized:
            state = float(np.sign(market_return))
            status = "initialized"
        elif -threshold <= market_return <= threshold:
            status = "held_in_band"
        else:
            next_state = 1.0 if market_return > threshold else -1.0
            status = "switched" if next_state != state else "confirmed"
            state = next_state
        records.append((state, status, missing, status == "held_in_band", status == "switched"))

    result = pd.DataFrame(
        records,
        index=market_returns.index,
        columns=["state", "status", "is_missing", "held_in_band", "is_switch"],
    )
    result.insert(0, "market_return", np.where(np.isfinite(values), values, np.nan))
    return result
