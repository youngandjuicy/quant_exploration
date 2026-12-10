"""E010 compares three monthly hysteresis bands using frozen E007–E009 inputs."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from quant import config
from quant.experiment import save_json, stage_output, validate_name
from scripts import holding_ret_hysteresis, holding_ret_hysteresis_evaluation
from scripts import holding_ret_monthly_account as account
from scripts import run_holding_ret_monthly_e009 as e009


DEFAULT_EXPERIMENT = "holding_ret_hysteresis_e010"
BASELINE = "holding_ret_backtest_monthly_e009"
FACTORS = {f"holding_ret_hysteresis_{bps}bps": bps for bps in (50, 100, 200)}
RAW, ZERO = "holding_ret", "holding_ret_adj"


def _input_paths():
    results = config.RESULTS_ROOT
    original = results / e009.BASELINE
    finalize = original / "finalize"
    baseline = results / BASELINE / "backtest"
    targets = results / e009.TARGET_BASELINE / "backtest"
    threshold = results / "holding_ret_threshold_sensitivity_v1" / "screen"
    return {
        "panel": config.PANEL_PATH,
        "calendar": config.CALENDAR_PATH,
        "e002_market": results / "mkt_holding_ret_20261203/market_state/mkt_holding_ret_monthly.csv",
        "e007_config": finalize / "experiment_config.json",
        "e007_lock": original / "screen/selected_factors.json",
        "e007_signals": finalize / "signals.csv",
        "e007_schedule": finalize / "monthly_schedule.csv",
        "e007_screen_market": original / "screen/paired_comparison/paired_monthly.csv",
        "e007_final_market": finalize / "paired_comparison/paired_monthly.csv",
        "e007_ic": finalize / "monthly_rank_ic.csv",
        "e007_groups": finalize / "monthly_group_returns.csv",
        "e007_evaluation": finalize / "factor_evaluation.csv",
        "e006_summary": threshold / "threshold_summary.csv",
        "e006_groups": threshold / "threshold_group_returns.csv",
        "e008_schedule": targets / "monthly_schedule.csv",
        "e008_holdings": targets / "monthly_holdings.csv",
        "e009_config": baseline / "experiment_config.json",
        "e009_groups": baseline / "group_returns.csv",
        "e009_spread": baseline / "monthly_portfolio_returns.csv",
        "e009_performance": baseline / "performance_summary.csv",
        "e009_account": Path(account.__file__).resolve(),
        "e009_runner": Path(e009.__file__).resolve(),
        "e010_runner": Path(__file__).resolve(),
        "e010_state": Path(holding_ret_hysteresis.__file__).resolve(),
        "e010_evaluation": Path(holding_ret_hysteresis_evaluation.__file__).resolve(),
    }


def _load_states(paths, schedule):
    market = pd.read_csv(paths["e002_market"], parse_dates=["date"]).set_index("date").sort_index()
    signals = pd.read_csv(paths["e007_signals"], parse_dates=["signal_date"]).rename(columns={"signal_date": "date"})
    dates = pd.DatetimeIndex(signals["date"].sort_values())
    if not dates.is_unique or not dates.equals(market.index):
        raise ValueError("E002 monthly signal dates do not match the full E007 calendar.")
    if not dates.to_period("M").equals(pd.period_range(dates[0], dates[-1], freq="M")):
        raise ValueError("The market series is missing a calendar month.")
    pair = pd.concat([
        pd.read_csv(paths[key], parse_dates=["date"], usecols=["date", "mkt_holding_ret"])
        for key in ("e007_screen_market", "e007_final_market")
    ]).set_index("date").sort_index()
    planned = pd.DatetimeIndex(schedule["signal_date"].sort_values())
    if not pair.index.equals(planned):
        raise ValueError("Paired E007 market observations do not cover the eligible calendar.")
    pd.testing.assert_series_equal(market.loc[planned, "mkt_holding_ret"], pair["mkt_holding_ret"])
    series = market["mkt_holding_ret"]
    zero = np.sign(series.where(np.isfinite(series)))
    prior = zero.ffill().shift()
    baseline_states = pd.DataFrame({
        "market_return": series, "state": zero,
        "status": np.where(zero.notna(), "observed", "missing"),
        "is_missing": zero.isna(), "held_in_band": False,
        "is_switch": prior.notna() & zero.notna() & prior.ne(zero),
    }).assign(factor=ZERO, threshold_bps=0)
    states = [baseline_states]
    for factor, bps in FACTORS.items():
        states.append(holding_ret_hysteresis.compute_hysteresis_states(series, bps / 10_000).assign(
            factor=factor, threshold_bps=bps,
        ))
    monthly = pd.concat(states).rename_axis("date").reset_index()
    monthly = monthly.merge(signals[["date", "split", "status"]].rename(
        columns={"status": "schedule_status"},
    ), on="date", validate="many_to_one")
    monthly["eligible"] = monthly["schedule_status"].eq("eligible")
    monthly["zero_state"] = monthly["date"].map(zero)
    monthly["differs_from_zero"] = (
        monthly["state"].notna() & monthly["zero_state"].notna() & monthly["state"].ne(monthly["zero_state"])
    )
    return monthly


def _state_diagnostics(states):
    summaries = []
    for (factor, threshold), monthly in states.groupby(["factor", "threshold_bps"], sort=False):
        subsets = [("Full", monthly), *monthly.groupby("split", sort=False)]
        for split, data in subsets:
            s = data["state"]
            unchanged = s.notna() & s.shift().notna() & s.eq(s.shift())
            durations = s.dropna().groupby((~unchanged).cumsum()).size()
            summaries.append({
                "factor": factor, "threshold_bps": threshold, "split": split,
                "n_calendar_months": len(data), "n_eligible_months": int(data["eligible"].sum()),
                "n_switches": int(data["is_switch"].sum()),
                "n_same_state_months": int(unchanged.sum()),
                "n_held_in_band": int(data["held_in_band"].sum()),
                "n_market_missing": int(data["is_missing"].sum()),
                "mean_run_months": durations.mean(),
                "n_different_from_zero": int(data["differs_from_zero"].sum()),
                "n_eligible_different_from_zero": int((data["eligible"] & data["differs_from_zero"]).sum()),
            })
    return pd.DataFrame(summaries)


def _new_targets(frozen, monthly_states):
    """Use exact available targets and explicitly tag reversals of frozen deciles."""
    s = monthly_states.loc[monthly_states["eligible"] & monthly_states["factor"].isin(FACTORS),
                           ["factor", "split", "date", "state", "zero_state"]].rename(columns={"date": "signal_date"})
    if not s["state"].isin([-1, 1]).all():
        raise ValueError("An eligible E010 signal lacks a nonzero state for the scheduled account.")
    s["source_factor"] = np.where(s["state"].lt(0) & s["zero_state"].lt(0), ZERO, RAW)
    s["reverse_frozen_groups"] = s["state"].lt(0) & s["source_factor"].eq(RAW)
    source = frozen.rename(columns={"factor": "source_factor"})
    targets = s.merge(source, on=["split", "signal_date", "source_factor"], how="left", validate="many_to_many")
    if targets[["group", "weight", "code"]].isna().any().any():
        raise ValueError("E010 states do not map to all E008 frozen targets.")
    mask = targets["reverse_frozen_groups"]
    targets.loc[mask, "group"] = 11 - targets.loc[mask, "group"]
    if targets.duplicated(["factor", "split", "signal_date", "code"]).any():
        raise ValueError("Duplicate stock target in E010.")
    if not np.allclose(targets.groupby(["factor", "split", "signal_date", "group"])["weight"].sum(), 1.0):
        raise ValueError("E010 group weights must sum to one.")
    membership = targets.groupby(["factor", "split", "signal_date"], as_index=False).agg(
        target_stock_count=("code", "size"),
        target_g1_count=("group", lambda values: values.eq(1).sum()),
    )
    source_log = s.merge(membership, on=["factor", "split", "signal_date"], validate="one_to_one")
    source_log["strict_g1_count"] = (source_log["target_stock_count"] + 9) // 10
    return targets[["factor", "split", *e009.DATES, "group", "code", "weight"]], source_log


def _simulate_new_accounts(targets, schedule, quotes, report):
    schedules = {split: rows.sort_values("execution_date") for split, rows in schedule.groupby("split")}
    collections = {"monthly": [], "stale": [], "residual": [], "orders": []}
    for (factor, split, group), rows in targets.groupby(["factor", "split", "group"], sort=False):
        periods = schedules[split]
        for bps in e009.COST_SCENARIOS:
            simulation = account.simulate_account(periods, rows[["signal_date", "code", "weight"]], quotes, bps)
            monthly = simulation["monthly"]
            if (
                len(monthly) != len(periods)
                or not monthly["n_unvalued"].eq(0).all()
                or not np.allclose(monthly["cash"] + monthly["market_value"], monthly["equity"])
                or not np.allclose(monthly["transaction_cost"], (monthly["buy_amount"] + monthly["sell_amount"]) * bps / 10_000)
            ):
                raise ValueError(f"Account reconciliation failed for {factor}/{split}/G{group}/{bps}.")
            identity = {"factor": factor, "split": split, "group": group, "cost_bps": bps}
            for key in ("monthly", "stale", "residual"):
                collections[key].append(simulation[key].assign(**identity))
            failed = simulation["unfilled"]
            orders = failed.assign(unfilled_amount=failed["planned_amount"] - failed["filled_amount"]).groupby(
                ["date", "signal_date", "phase", "side", "reason"], as_index=False,
            ).agg(order_count=("code", "size"), unfilled_amount=("unfilled_amount", "sum"))
            collections["orders"].append(orders.assign(**identity))
    report(f"Simulated {len(collections['monthly'])} E010 group accounts with E009 execution.")
    return {
        key: pd.concat([f for f in frames if not f.empty] or frames[:1], ignore_index=True)
        for key, frames in collections.items()
    }


def _combine_new_legs(groups):
    # The new candidates have the same long G10 / short G1 rule as E009's adjusted factor.
    return pd.concat([
        e009._combine_legs(rows.assign(factor=ZERO)).assign(factor=name)
        for name, rows in groups.groupby("factor", sort=False)
    ], ignore_index=True)


def _cost_table(performance, spread):
    legs = spread.assign(
        mean_leg_turnover=(spread["turnover_long"] + spread["turnover_short"]) / 2,
        total_leg_turnover=spread["turnover_long"] + spread["turnover_short"],
    ).groupby(e009.TABLE_KEYS, as_index=False).agg(
        mean_monthly_leg_turnover=("mean_leg_turnover", "mean"),
        mean_monthly_sum_leg_turnover=("total_leg_turnover", "mean"),
        mean_monthly_leg_fee_sum=("cost_return", "mean"),
    )
    strategies = performance.loc[
        performance["portfolio_type"].eq("synthetic_long_short") & performance["return_type"].eq("net"),
    ].drop(columns=["group"])
    enriched = strategies.merge(legs, on=e009.TABLE_KEYS, validate="one_to_one")
    keys = ["split", "cost_bps"]
    fields = ["total_return", "sharpe_ratio", "max_drawdown", "mean_monthly_leg_turnover"]
    zero = enriched.loc[enriched["factor"].eq(ZERO)].set_index(keys)
    for field in fields:
        enriched[f"{field}_difference_vs_zero"] = enriched[field] - enriched.set_index(keys).index.map(zero[field])
    return enriched


def _static_reference(path):
    table = pd.read_csv(path)
    combined = table[table["split"].eq("Combined")]
    best = [combined.loc[combined[field].idxmax(), "threshold_bps"] for field in ("mean_ic", "icir", "mean_long_short")]
    ranks = ("highest_combined_ic", "highest_combined_icir", "highest_combined_theoretical_spread")
    # Preserve the existing research evaluation only, without adding a static backtest.
    return table[table["threshold_bps"].isin(best)].assign(**{
        label: lambda frame, bps=bps: frame["threshold_bps"].eq(bps) for label, bps in zip(ranks, best)
    })


def run_experiment(experiment_name=DEFAULT_EXPERIMENT):
    name = validate_name(experiment_name)
    destination = config.RESULTS_ROOT / name
    if destination.exists():
        raise FileExistsError(f"Experiment already exists: {destination}.")
    logs = []

    def report(message):
        logs.append(message)
        print(message, flush=True)

    paths = _input_paths()
    hashes = {key: e009._sha256(path) for key, path in paths.items()}
    baseline = e009._read_json(paths["e009_config"])
    for key in ("panel", "calendar", "e007_lock", "e007_schedule", "e008_schedule", "e008_holdings", "e007_config"):
        if hashes[key] != baseline["inputs_and_code"][key]["sha256"]:
            raise ValueError(f"Input {key} differs from frozen E009 provenance.")
    for key, original in (("e009_account", "account"), ("e009_runner", "runner")):
        if hashes[key] != baseline["inputs_and_code"][original]["sha256"]:
            raise ValueError(f"E009 execution source {original} differs from the published version.")
    schedule, frozen = e009._read_targets(paths["e008_schedule"].parent, paths["e007_schedule"].parent)
    monthly_states = _load_states(paths, schedule)
    diagnostics = _state_diagnostics(monthly_states)
    targets, target_sources = _new_targets(frozen, monthly_states)
    report(f"{len(schedule)} eligible holds, {monthly_states['date'].nunique()} chronological market months.")
    reversed_dates = target_sources.loc[target_sources["reverse_frozen_groups"], "signal_date"].drop_duplicates()
    report("Frozen decile reversal dates: " + ", ".join(reversed_dates.sort_values().dt.strftime("%Y-%m-%d")))
    research_states = monthly_states.loc[monthly_states["factor"].isin(FACTORS)].rename(
        columns={"market_return": "mkt_holding_ret"},
    )
    factor_tables = holding_ret_hysteresis_evaluation.evaluate_hysteresis(
        paths["e007_ic"].parent, paths["e006_groups"].parent, research_states,
    )
    panel = pd.read_parquet(
        paths["panel"], columns=["date", "code", "open", "close", "tradestatus"],
        filters=[("date", "<=", schedule["next_execution_date"].max())],
    )
    events = pd.DatetimeIndex(pd.unique(schedule[["execution_date", "next_execution_date"]].to_numpy().ravel()))
    quotes = account.build_quote_snapshots(panel, events, codes=targets["code"].unique())
    del panel
    new = _simulate_new_accounts(targets, schedule, quotes, report)
    new_groups = new["monthly"]
    new_spread = _combine_new_legs(new_groups)
    groups = pd.concat([
        pd.read_csv(paths["e009_groups"], parse_dates=e009.DATES), new_groups,
    ], ignore_index=True)
    spreads = pd.concat([
        pd.read_csv(paths["e009_spread"], parse_dates=e009.DATES), new_spread,
    ], ignore_index=True)
    performance = pd.concat([
        pd.read_csv(paths["e009_performance"]), e009._summarize(new_groups, new_spread),
    ], ignore_index=True)
    costs = _cost_table(performance, spreads)
    tables = {
        **factor_tables,
        "monthly_market_states": monthly_states,
        "state_diagnostics": diagnostics,
        "state_switches": monthly_states[monthly_states["is_switch"]],
        "static_threshold_reference": _static_reference(paths["e006_summary"]),
        "target_sources": target_sources,
        "monthly_schedule": schedule,
        "group_returns": groups,
        "monthly_portfolio_returns": spreads,
        "performance_summary": performance,
        "cost_sensitivity": costs,
        "unfilled_summary_e010": new["orders"],
        "stale_marks_e010": new["stale"],
        "residual_holdings_e010": new["residual"],
    }
    if hashes != {key: e009._sha256(path) for key, path in paths.items()}:
        raise ValueError("An experiment input or the execution code changed during E010.")
    metadata = {
        "experiment_name": name,
        "parameters": FACTORS,
        "state_formula": "First finite M initializes sign(M). Thereafter M > h selects +1, M < -h selects -1, else hold. Nonfinite M holds an initialized state.",
        "market_unit": "Return in decimal units; h = threshold_bps / 10000.",
        "market_series": "All 96 E002 market months from 2018–2025, verified against E007 on 91 eligible signals; no split resets.",
        "state_diagnostics": "Switch counts include cross-split transitions. Full run durations use whole series; per-split durations are clipped at both ends.",
        "portfolio_targets": "For +1, published E008 raw deciles. For -1, published adjusted deciles when zero state is -1; otherwise reverse frozen raw decile labels and keep equal-weight constituents.",
        "frozen_decile_reversal_dates": [d.strftime("%Y-%m-%d") for d in reversed_dates.sort_values()],
        "portfolio_limitation": "Reversing published deciles preserves membership within each bucket but may differ from freshly sorting a negated stock factor at quantile boundaries or ties.",
        "factor_evaluation": "Exact re-use of E007 signed Rank IC and grouping; E006 200 bp exact reversed groups supply absent Discovery orientations.",
        "comparison": "Base candidates use the published E009 group and strategy returns and E007 factor evaluation directly.",
        "schedule": baseline["planned_periods"],
        "evaluation_splits": e009._read_json(paths["e007_config"])["splits"],
        "observed_final_test": True,
        "cost_bps_each_side": list(e009.COST_SCENARIOS),
        "direction_groups": {**baseline["direction_groups"], **{factor: [10, 1] for factor in FACTORS}},
        "account_policy": baseline["account_policy"],
        "quote_policy": baseline["quote_policy"],
        "mark_policy": baseline["mark_policy"],
        "synthetic_spread_policy": baseline["synthetic_spread_policy"],
        "inputs_and_code": {key: {"path": str(path), "sha256": hashes[key]} for key, path in paths.items()},
    }
    report(f"Validated {len(spreads)} strategy-month rows across the five candidates and three costs.")
    with stage_output(destination, "study") as output:
        for filename, frame in tables.items():
            frame.to_csv(output / f"{filename}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        save_json(output / "experiment_config.json", metadata)
        (output / "run.log").write_text("\n".join(logs) + "\n", encoding="utf-8")
    return destination / "study"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    args = parser.parse_args(argv)
    print(f"Published: {run_experiment(args.experiment)}")


if __name__ == "__main__":
    main()
