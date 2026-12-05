"""Run the E006 threshold and exclusion-band Screen on the local Daily Panel."""

import argparse
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from quant import config
from quant.experiment import experiment_snapshot, save_json, save_screen_selection, stage_output, validate_name
from quant.main import load_research_data
from quant.research.evaluation import (
    compute_daily_rank_ic,
    summarize_group_returns,
    summarize_long_short_returns,
    summarize_monthly_rank_ic,
)
from quant.research.market_state import WEIGHT_SOURCES, build_float_market_weights, compute_mkt_holding_ret
from quant.research.pipeline import (
    _METRICS,
    _evaluate_split,
    _normalize_values,
    _selection_report,
    build_factor_data,
    get_stage_splits,
)
from quant.research.planning import bind_coverage


THRESHOLDS_BPS = tuple(range(-600, 201, 100))
HALF_WIDTHS_BPS = tuple(range(0, 1001, 100))
BAND_CENTER_BPS = -200
BPS_PER_UNIT = 10_000
KEYS = ["date", "code"]
OBSERVATION = ["split", "date"]
CANDIDATE_METADATA = ["factor", "threshold_bps", "half_width_bps"]
PAIR_TOLERANCE = 1e-12


def _directions(market, threshold_bps, half_width_bps=None):
    numeric = pd.to_numeric(market, errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    values = pd.Series(np.where(np.isfinite(numeric), numeric, np.nan), index=market.index)
    center = threshold_bps / BPS_PER_UNIT
    if half_width_bps is None:
        return np.sign(values - center)
    if half_width_bps < 0:
        raise ValueError("Exclusion half-width must be nonnegative.")
    lower = (threshold_bps - half_width_bps) / BPS_PER_UNIT
    upper = (threshold_bps + half_width_bps) / BPS_PER_UNIT
    # Form bounds in integer bps to keep equality exact at decimal cutoffs.
    direction = np.select([values.gt(upper), values.lt(lower)], [1.0, -1.0], default=np.nan)
    return pd.Series(direction, index=values.index)


def adjust_signal_factor(raw, market, *, threshold_bps, half_width_bps=None):
    """Apply a same-day threshold or closed exclusion band to stock factor rows."""
    dates = pd.to_datetime(raw["date"]).dt.normalize()
    direction = dates.map(_directions(market, threshold_bps, half_width_bps))
    return raw.assign(factor=raw["factor"] * direction)


def _threshold_name(threshold_bps):
    formatted = f"m{-threshold_bps}" if threshold_bps < 0 else str(threshold_bps)
    return f"threshold_{formatted}bps"


def load_threshold_settings():
    """Use the canonical raw factor and register one local spec per grid point."""
    settings = config.load_experiment_config(
        factors=["holding_ret", "holding_ret_adj"], target="monthly_open_to_open_return", sampling="monthly",
    )
    base = settings["factor_specs"]["holding_ret"]
    if base["params"]["window"] != 250 or base["lookback"] != 250:
        raise ValueError("E006 requires the canonical 250-session holding_ret.")
    settings["raw_factor_spec"] = base
    settings["market_columns"] = list(settings["factor_specs"]["holding_ret_adj"]["required_columns"])
    settings["splits"] = settings["splits"][:2]

    def spec(threshold_bps, half_width_bps):
        return {
            "function": adjust_signal_factor,
            "params": {"threshold_bps": threshold_bps, "half_width_bps": half_width_bps},
            "lookback": base["lookback"],
            "required_columns": list(settings["market_columns"]),
        }

    settings["factor_specs"] = {
        **{_threshold_name(c): spec(c, None) for c in THRESHOLDS_BPS},
        **{f"band_{width}bps": spec(BAND_CENTER_BPS, width) for width in HALF_WIDTHS_BPS},
    }
    return settings


def _candidate_states(observations, market, params):
    states = observations.assign(mkt_holding_ret=observations["date"].map(market))
    direction = _directions(states["mkt_holding_ret"], **params)
    states["direction"] = direction
    states["regime"] = np.select(
        [~np.isfinite(states["mkt_holding_ret"]), direction.isna(), direction.gt(0), direction.lt(0)],
        ["missing_market", "excluded", "momentum", "reversal"],
        default="tie",
    )
    states["retained"] = direction.notna()
    return states


def _coverage_counts(factor, targets):
    reasons = targets["target_status"].astype("string").fillna("missing_target")
    valid = np.isfinite(targets["target"])
    reasons = reasons.where(~valid, "ok").mask(~valid & reasons.eq("ok"), "invalid_target")
    return reasons.loc[np.isfinite(factor["factor"])].value_counts().sort_index()


def _check_candidate_ic(ic, states, raw_ic):
    keys = ["factor", *OBSERVATION]
    paired = ic.merge(states[[*keys, "direction"]], on=keys, validate="one_to_one")
    paired = paired.merge(
        raw_ic.rename(columns={"rank_ic": "raw_rank_ic", "n_stocks": "raw_n_stocks"}),
        on="date", validate="many_to_one",
    )
    nonzero = paired["direction"].isin([1.0, -1.0])
    expected = paired.loc[nonzero, "direction"] * paired.loc[nonzero, "raw_rank_ic"]
    if (
        len(paired) != len(ic)
        or not paired.loc[nonzero, "n_stocks"].eq(paired.loc[nonzero, "raw_n_stocks"]).all()
        or not np.allclose(paired.loc[nonzero, "rank_ic"], expected, rtol=0, atol=PAIR_TOLERANCE, equal_nan=True)
    ):
        raise ValueError("A nonzero regime failed the same-sample Rank IC identity.")
    paired["ic_sign_checked"] = nonzero & paired["raw_rank_ic"].notna()
    paired["ic_sign_error"] = (paired["rank_ic"] - paired["direction"] * paired["raw_rank_ic"]).where(
        paired["ic_sign_checked"]
    )
    return paired


def _pooled_metrics(ic, returns, spreads):
    group = summarize_group_returns(returns).set_index("group")
    spread = summarize_long_short_returns(spreads)
    return {
        **summarize_monthly_rank_ic(ic),
        "n_signal_days": len(ic),
        "n_valid_long_short_days": spread["n_valid_days"],
        "mean_long_short": spread["mean_long_short"],
        **{f"group_{g}_mean_target": value for g, value in group["mean_target"].items()},
    }


def _summarize_candidates(evaluation, details, market_states):
    records = []
    center = details["monthly_rank_ic"].loc[
        details["monthly_rank_ic"]["factor"].eq(_threshold_name(BAND_CENTER_BPS))
    ].set_index("date")["rank_ic"]
    for name, states in market_states.groupby("factor", sort=False):
        factor_details = {key: table.loc[table["factor"].eq(name)] for key, table in details.items()}
        metrics = evaluation.loc[evaluation["factor"].eq(name)].set_index("split")
        for split, dates in [*states.groupby("split", sort=False), ("Combined", states)]:
            count = dates["regime"].value_counts()
            n_months = len(dates)
            retained = int(dates["retained"].sum())
            excluded = int(count.get("excluded", 0))
            momentum = int(count.get("momentum", 0))
            reversal = int(count.get("reversal", 0))
            stats = (
                _pooled_metrics(
                    factor_details["monthly_rank_ic"],
                    factor_details["monthly_group_returns"],
                    factor_details["monthly_long_short_returns"],
                )
                if split == "Combined"
                else metrics.loc[split].drop(labels=["factor"]).to_dict()
            )
            excluded_ic = dates.loc[dates["regime"].eq("excluded"), "date"].map(center)
            records.append({
                "factor": name, "split": split,
                "threshold_bps": dates["threshold_bps"].iloc[0], "half_width_bps": dates["half_width_bps"].iloc[0],
                "n_months": n_months, "n_retained": retained, "n_excluded": excluded,
                "excluded_ratio": excluded / n_months,
                "n_missing_market": int(count.get("missing_market", 0)), "n_tie": int(count.get("tie", 0)),
                "n_momentum": momentum, "momentum_ratio": momentum / n_months,
                "momentum_ratio_retained": momentum / retained if retained else np.nan,
                "n_reversal": reversal, "reversal_ratio": reversal / n_months,
                "excluded_mean_ic_at_center": excluded_ic.mean(),
                **stats,
            })
    return pd.DataFrame(records)


def analyze_candidates(raw, targets, market, signals, settings):
    """Compare candidates on shared stock labels, dropping band months before evaluation."""
    observations = signals.rename(columns={"signal_date": "date"})[OBSERVATION]
    if observations.empty or observations["date"].duplicated().any():
        raise ValueError("Screen needs nonempty, unique eligible signal dates.")
    raw = _normalize_values(raw.loc[raw["date"].isin(observations["date"])], "factor")
    labels = _normalize_values(targets, "target")
    status = targets.get("target_status", pd.Series("missing_target", index=targets.index))
    labels["target_status"] = status.reset_index(drop=True)
    targets = raw[KEYS].merge(labels, on=KEYS, how="left", validate="one_to_one")
    targets["target"] = targets["target"].where(np.isfinite(targets["target"]))
    raw_ic = compute_daily_rank_ic(raw, targets, min_stocks=settings["min_stocks"])

    results, state_tables, coverage = {}, [], []
    for name, spec in settings["factor_specs"].items():
        params = spec["params"]
        states = _candidate_states(observations, market, params)
        state_tables.append(states.assign(factor=name, **params))
        adjusted = spec["function"](raw, market, **params)
        for split, periods in states.groupby("split", sort=False):
            dates = periods.loc[periods["retained"], "date"]
            mask = adjusted["date"].isin(dates)
            if not mask.any():
                raise ValueError(f"{name} has no evaluable signal rows in {split}.")
            factor_split, target_split = adjusted.loc[mask], targets.loc[mask]
            counts = _coverage_counts(factor_split, target_split)
            coverage.extend(
                {"factor": name, "split": split, "target_status": status, "n_rows": count}
                for status, count in counts.items()
            )
            outputs = _evaluate_split(
                factor_split, target_split, name, split, dates.min(), dates.max(),
                settings["n_groups"], settings["min_stocks"], settings["sampling_spec"],
            )
            for key in ("monthly_rank_ic", "monthly_group_returns", "monthly_long_short_returns"):
                if set(outputs[key]["date"]) != set(dates):
                    raise ValueError(f"{name} evaluation dates differ from retained dates in {split}.")
            for key, output in outputs.items():
                results.setdefault(key, []).append(output)
    tables = {key: pd.concat(values, ignore_index=True) for key, values in results.items()}
    states = pd.concat(state_tables, ignore_index=True)
    tables["target_coverage"] = pd.DataFrame(coverage, columns=["factor", "split", "target_status", "n_rows"])
    tables["monthly_rank_ic"] = _check_candidate_ic(
        tables["monthly_rank_ic"],
        states,
        raw_ic,
    )
    metrics = (
        *_METRICS,
        *(f"group_{g}_mean_target" for g in range(1, settings["n_groups"] + 1)),
        *settings["sampling_spec"]["extra_ic_metrics"],
    )
    tables["selection_report"] = _selection_report(tables["factor_evaluation"], (), metrics)
    detail_names = {
        "monthly_rank_ic": "monthly_ic",
        "monthly_group_returns": "group_returns",
        "monthly_long_short_returns": "long_short_returns",
    }
    details = {key: tables.pop(key) for key in detail_names}
    # Pooled summaries consume the same monthly outcomes as the published details.
    summary = _summarize_candidates(tables["factor_evaluation"], details, states)
    metadata = states[CANDIDATE_METADATA].drop_duplicates()
    threshold_only = metadata["half_width_bps"].isna()
    for prefix, rows in (("threshold", threshold_only), ("exclusion_band", ~threshold_only)):
        candidates = metadata.loc[rows]
        tables[f"{prefix}_summary"] = summary.loc[summary["factor"].isin(candidates["factor"])]
        tables[f"{prefix}_market_state"] = states.loc[states["factor"].isin(candidates["factor"])]
        for key, table in details.items():
            tables[f"{prefix}_{detail_names[key]}"] = table.merge(
                candidates, on="factor", how="inner", validate="many_to_one",
            )
    return tables


def _snapshot(name, settings):
    snapshot = experiment_snapshot(name, {
        **settings, "factor_specs": {"holding_ret": settings["raw_factor_spec"], **settings["factor_specs"]},
    })
    snapshot["study"] = {
        "id": "E006",
        "stage": "screen",
        "raw_factor_spec": snapshot["factor_specs"].pop("holding_ret"),
        "thresholds_bps": list(THRESHOLDS_BPS),
        "half_widths_bps": list(HALF_WIDTHS_BPS),
        "band_center_bps": BAND_CENTER_BPS,
        "market_weights": {
            "build": "quant.research.market_state.build_float_market_weights",
            "aggregate": "quant.research.market_state.compute_mkt_holding_ret",
            "source_priority": list(WEIGHT_SOURCES),
            "fallback": "amount / (turn / 100)",
            "signal_time": "same month-end market session",
        },
        "formulas": {
            "threshold": "H * sign(M - c); equality is zero, missing input stays NaN",
            "exclusion_band": "H above c + delta, -H below c - delta, exclude closed interval [c - delta, c + delta]",
        },
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    return snapshot


def run_screen(experiment_name):
    name = validate_name(experiment_name)
    directory = config.RESULTS_ROOT / name
    if directory.exists():
        raise FileExistsError(f"Experiment already exists: {directory}. Use a new experiment name.")
    settings = load_threshold_settings()
    target, sampling = settings["target_spec"], settings["sampling_spec"]
    base = settings["raw_factor_spec"]
    required = list(dict.fromkeys([
        *base["required_columns"], *settings["market_columns"], *target["required_columns"],
    ]))
    splits = get_stage_splits(settings["splits"], "screen")
    snapshot = _snapshot(name, settings)
    with stage_output(directory, "screen") as output:
        panel, _, plan = load_research_data(
            panel_path=settings["panel_path"], calendar_path=settings["calendar_path"],
            splits=splits, lookback=base["lookback"], required_columns=required,
            target_spec=target, sampling_spec=sampling,
        )
        signals = bind_coverage(plan, panel["date"].unique())
        eligible = signals.loc[signals["status"].eq("eligible")]
        if set(eligible["split"]) != {name for name, *_ in splits}:
            raise ValueError("Both Screen splits must have eligible monthly endpoints.")
        print(f"Screen read {plan.read_start.date()} to {plan.read_end.date()}, "
              f"{len(eligible)} eligible months, {len(settings['factor_specs'])} candidates.", flush=True)
        quotes = panel.loc[panel["date"].isin(eligible[["signal_date", "execution_date", "next_execution_date"]].stack())]
        targets = target["function"](quotes, eligible, **target["params"])
        signal_rows = panel["date"].isin(eligible["signal_date"])
        weights, _ = build_float_market_weights(panel.loc[signal_rows, [*KEYS, *settings["market_columns"]]])
        raw = build_factor_data(panel, plan.factor_calendar, base).loc[signal_rows].reset_index(drop=True)
        market = compute_mkt_holding_ret(raw, weights).set_index("date")["mkt_holding_ret"]
        del panel, quotes, weights
        tables = analyze_candidates(raw, targets, market, eligible, settings)
        tables["signals"] = signals
        tables["monthly_schedule"] = eligible.assign(is_complete=True)[
            ["signal_date", "execution_date", "next_signal_date", "next_execution_date", "is_complete", "split"]
        ]
        for artifact, table in tables.items():
            table.to_csv(output / f"{artifact}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        save_screen_selection(output, snapshot, tables["selection_report"])
        save_json(output / "experiment_config.json", snapshot)
        if _snapshot(name, settings) != snapshot:
            raise ValueError("Experiment inputs or definitions changed during Screen.")
    return directory / "screen"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default="holding_ret_threshold_sensitivity_v1")
    args = parser.parse_args(argv)
    try:
        print(f"Screen saved to {run_screen(args.experiment)}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
