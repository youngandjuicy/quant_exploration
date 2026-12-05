"""Run the E004 chip lookback Screen on the prepared local panel."""

import argparse
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from quant import config
from quant.experiment import experiment_snapshot, save_json, save_screen_selection, stage_output, validate_name
from quant.main import load_research_data
from quant.research.evaluation import summarize_group_returns, summarize_long_short_returns, summarize_monthly_rank_ic
from quant.research.market_state import build_float_market_weights, compute_mkt_holding_ret
from quant.research.pipeline import get_stage_splits, run_factor_evaluation
from quant.research.planning import bind_coverage


WINDOWS = (20, 40, 60, 120, 250, 500)
BASE_FACTORS = ("holding_ret", "holding_ret_adj")
KEYS = ["date", "code"]
OBSERVATION = ["split", "date"]
COMPARISON_METRICS = (
    "mean_ic", "icir", "positive_ratio", "ic_t_stat", "mean_n_stocks",
    "group_1_mean_target", "group_10_mean_target", "mean_long_short",
)
PAIR_TOLERANCE = 1e-12


def _factor_names(window):
    return BASE_FACTORS if window == 250 else tuple(f"{name}_{window}" for name in BASE_FACTORS)


def load_sensitivity_settings():
    """Expand the canonical factor specs for this experiment only."""
    settings = config.load_experiment_config(
        factors=BASE_FACTORS, target="monthly_open_to_open_return", sampling="monthly",
    )
    originals = settings["factor_specs"]
    if any(spec["params"]["window"] != 250 or spec["lookback"] != 250 for spec in originals.values()):
        raise ValueError("E004 requires the canonical 250-session baseline.")
    settings["factor_specs"] = {
        name: {
            **originals[base],
            "params": {**originals[base]["params"], "window": window},
            "lookback": window,
            "required_columns": list(originals[base]["required_columns"]),
        }
        for window in WINDOWS
        for base, name in zip(BASE_FACTORS, _factor_names(window))
    }
    return settings


def _track_factors(factor_specs, signals, weights, market_tables):
    """Track signal-day market states and verify each canonical adjusted callback."""
    observations = signals.rename(columns={"signal_date": "date"})[OBSERVATION]
    signal_dates = observations["date"]
    pending = {}

    def wrap(spec, window, adjusted):
        def compute(panel, trading_dates, **params):
            result = spec["function"](panel, trading_dates, **params)
            sample = result.loc[result["date"].isin(signal_dates)].reset_index(drop=True)
            if adjusted:
                raw = pending.pop(window)
                if not raw[KEYS].equals(sample[KEYS]):
                    raise ValueError(f"{window}-session adjusted factor changed the signal sample keys.")
                market = market_tables[window].set_index("date")["mkt_holding_ret"]
                expected = raw["factor"] * np.sign(raw["date"].map(market))
                if not np.allclose(sample["factor"], expected, atol=PAIR_TOLERANCE, rtol=0, equal_nan=True):
                    raise ValueError(f"{window}-session adjusted factor disagrees with its own market state.")
            else:
                pending[window] = sample
                market_tables[window] = observations.merge(
                    compute_mkt_holding_ret(sample, weights), on="date", how="left", validate="one_to_one",
                )
            return result
        return {**spec, "function": compute}

    return {
        name: wrap(factor_specs[name], window, adjusted)
        for window in WINDOWS
        for adjusted, name in enumerate(_factor_names(window))
    }


def _verify_screen(tables, market_tables, n_groups):
    """Require the same eligible period keys and check the paired Rank IC identity."""
    eligible = tables["signals"].loc[tables["signals"]["status"].eq("eligible")]
    expected = pd.MultiIndex.from_frame(eligible.rename(columns={"signal_date": "date"})[OBSERVATION])
    monthly_ic = tables["monthly_rank_ic"]
    groups = tables["monthly_group_returns"]
    spreads = tables["monthly_long_short_returns"]
    paired = []
    for window in WINDOWS:
        names = _factor_names(window)
        ic_rows = []
        for name in names:
            ic = monthly_ic.loc[monthly_ic["factor"].eq(name)].set_index(OBSERVATION)
            legs = groups.loc[groups["factor"].eq(name)]
            spread = spreads.loc[spreads["factor"].eq(name)].set_index(OBSERVATION)
            if (
                ic.index.has_duplicates or not ic.index.sort_values().equals(expected.sort_values())
                or spread.index.has_duplicates or not spread.index.sort_values().equals(expected.sort_values())
                or legs.duplicated([*OBSERVATION, "group"]).any()
                or set(legs["group"]) != set(range(1, n_groups + 1))
                or not np.isfinite(legs["mean_target"]).all()
                or not np.isfinite(spread["long_short_return"]).all()
            ):
                raise ValueError(f"Incomplete monthly Screen artifacts for {name}.")
            for _, leg in legs.groupby("group"):
                if not pd.MultiIndex.from_frame(leg[OBSERVATION]).sort_values().equals(expected.sort_values()):
                    raise ValueError(f"Monthly group schedule differs for {name}.")
            ic_rows.append(ic.reindex(expected))
        raw, adj = ic_rows
        market = market_tables[window].set_index(OBSERVATION).reindex(expected)
        state = market["mkt_holding_ret"]
        nonzero = np.isfinite(state) & state.ne(0)
        checked = nonzero & np.isfinite(raw["rank_ic"]) & np.isfinite(adj["rank_ic"])
        sample_ok = raw["n_stocks"].eq(adj["n_stocks"])
        residual = adj["rank_ic"] - np.sign(state) * raw["rank_ic"]
        if (nonzero & (~checked | ~sample_ok | residual.abs().gt(PAIR_TOLERANCE))).any():
            raise ValueError(f"Rank IC sign check failed for {window} sessions.")
        paired.append(pd.DataFrame({
            "window": window, "mkt_holding_ret": state,
            "ic_raw": raw["rank_ic"], "ic_adj": adj["rank_ic"],
            "n_stocks_raw": raw["n_stocks"], "n_stocks_adj": adj["n_stocks"],
            "checked": checked, "ic_sign_error": residual.where(checked),
        }).reset_index())
    return pd.concat(paired, ignore_index=True)


def _combined_stats(tables):
    records = []
    for name, ic in tables["monthly_rank_ic"].groupby("factor", sort=False):
        group_rows = tables["monthly_group_returns"]
        groups = summarize_group_returns(group_rows.loc[group_rows["factor"].eq(name)])
        long_short = tables["monthly_long_short_returns"]
        spread = summarize_long_short_returns(long_short.loc[long_short["factor"].eq(name)])
        records.append({
            "factor": name, "split": "Combined", "n_signal_days": len(ic),
            **summarize_monthly_rank_ic(ic),
            **{f"group_{g}_mean_target": value for g, value in zip(groups["group"], groups["mean_target"])},
            "n_valid_long_short_days": spread["n_valid_days"], "mean_long_short": spread["mean_long_short"],
        })
    return pd.DataFrame(records)


def _paired_stats(split_stats, combined):
    keys = [*COMPARISON_METRICS, "n_signal_days", "n_valid_days"]
    stats = pd.concat([split_stats, combined], ignore_index=True).set_index(["factor", "split"])
    rows = []
    for window in WINDOWS:
        raw, adj = _factor_names(window)
        for split in ("Discovery", "Validation", "Combined"):
            a, b = stats.loc[(raw, split), keys], stats.loc[(adj, split), keys]
            row = {"window": window, "split": split, "raw_factor": raw, "adjusted_factor": adj}
            for key in keys:
                row[f"raw_{key}"], row[f"adj_{key}"] = a[key], b[key]
                if key in COMPARISON_METRICS:
                    row[f"delta_{key}"] = b[key] - a[key]
            rows.append(row)
    return pd.DataFrame(rows)


def _state_summary(monthly):
    rows = []
    for window, frame in monthly.groupby("window", sort=False):
        periods = [(split, group) for split, group in frame.groupby("split", sort=False)]
        for split, group in [*periods, ("Combined", frame)]:
            states = group["mkt_holding_ret"]
            finite = states[np.isfinite(states)]
            positive, negative = int(finite.gt(0).sum()), int(finite.lt(0).sum())
            rows.append({
                "window": window, "split": split, "n_months": len(states), "n_valid": len(finite),
                "n_positive": positive, "positive_ratio": positive / len(states),
                "n_negative": negative, "negative_ratio": negative / len(states),
                "n_zero": int(finite.eq(0).sum()), "n_missing": len(states) - len(finite),
                "mean_market": finite.mean(), "median_market": finite.median(),
            })
    return pd.DataFrame(rows)


def _snapshot(experiment_name, settings):
    snapshot = experiment_snapshot(experiment_name, settings)
    snapshot["study"] = {
        "id": "E004", "stage": "screen", "lookback_windows": list(WINDOWS),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    return snapshot


def run_screen(experiment_name):
    name = validate_name(experiment_name)
    directory = config.RESULTS_ROOT / name
    if directory.exists():
        raise FileExistsError(f"Experiment already exists: {directory}. Use a new experiment name.")
    settings = load_sensitivity_settings()
    specs = settings["factor_specs"]
    splits = get_stage_splits(settings["splits"], "screen")
    target = settings["target_spec"]
    sampling = settings["sampling_spec"]
    required = list(dict.fromkeys([
        *target["required_columns"], *(col for spec in specs.values() for col in spec["required_columns"]),
    ]))
    snapshot = _snapshot(name, settings)

    with stage_output(directory, "screen") as output:
        panel, trading, plan = load_research_data(
            panel_path=settings["panel_path"], calendar_path=settings["calendar_path"], splits=splits,
            lookback=max(WINDOWS), required_columns=required, target_spec=target, sampling_spec=sampling,
        )
        signals = bind_coverage(plan, panel["date"].unique())
        eligible = signals.loc[signals["status"].eq("eligible")]
        weights, _ = build_float_market_weights(panel.loc[panel["date"].isin(eligible["signal_date"])])
        market_tables = {}
        print(f"Screen read {plan.read_start.date()} to {plan.read_end.date()}, "
              f"{len(eligible)} eligible month-ends, {len(specs)} candidates.", flush=True)
        tables = run_factor_evaluation(
            panel, trading, stage="screen", factor_specs=_track_factors(specs, eligible, weights, market_tables),
            target_spec=target, sampling_spec=sampling, splits=splits, n_groups=settings["n_groups"],
            min_stocks=settings["min_stocks"], selection_rules=settings["selection_rules"], plan=plan,
        )
        del panel, weights
        monthly = pd.concat([table.assign(window=window) for window, table in market_tables.items()], ignore_index=True)
        combined = _combined_stats(tables)
        tables.update({
            "combined_factor_evaluation": combined,
            "paired_window_comparison": _paired_stats(tables["factor_evaluation"], combined),
            "monthly_market_state": monthly,
            "market_state_summary": _state_summary(monthly),
            "monthly_ic_pair_check": _verify_screen(tables, market_tables, settings["n_groups"]),
        })
        for artifact, table in tables.items():
            table.to_csv(output / f"{artifact}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        save_screen_selection(output, snapshot, tables["selection_report"])
        save_json(output / "experiment_config.json", snapshot)
        if _snapshot(name, settings) != snapshot:
            raise ValueError("Experiment inputs or definitions changed during Screen.")
    return directory / "screen"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default="holding_ret_lookback_sensitivity_v1")
    args = parser.parse_args(argv)
    try:
        print(f"Screen saved to {run_screen(args.experiment)}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
