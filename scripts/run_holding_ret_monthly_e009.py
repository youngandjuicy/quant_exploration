"""Run the E009 monthly account backtest on the frozen E008 targets."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from quant import config
from quant.experiment import experiment_snapshot, read_locked_selection, save_json, stage_output, validate_name
from quant.portfolio.metrics import compute_performance_metrics
from scripts import holding_ret_monthly_account as account
from scripts.run_holding_ret_monthly_backtest import BASELINE, COST_SCENARIOS, DATES, DIRECTIONS, EXCLUDED_CODE

DEFAULT_EXPERIMENT = "holding_ret_backtest_monthly_e009"
TARGET_BASELINE = "holding_ret_backtest_monthly_v1"
PERIOD_COUNTS = {"Discovery": 58, "Validation": 22, "Final_Test": 11}
TABLE_KEYS = ["factor", "split", "cost_bps"]


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _read_targets(baseline, original):
    dates = [*DATES, "next_signal_date"]
    schedule = pd.read_csv(baseline / "monthly_schedule.csv", parse_dates=dates)
    published = pd.read_csv(original / "monthly_schedule.csv", parse_dates=dates)
    pd.testing.assert_frame_equal(schedule, published[schedule.columns])
    if schedule.groupby("split").size().to_dict() != PERIOD_COUNTS:
        raise ValueError("The frozen schedule does not contain the expected complete periods.")
    holdings = pd.read_csv(baseline / "monthly_holdings.csv", parse_dates=DATES)
    if set(holdings["factor"]) != set(DIRECTIONS) or holdings["code"].eq(EXCLUDED_CODE).any():
        raise ValueError("The E008 target factors or exclusion do not match this study.")
    schedule_keys = ["split", *DATES]
    actual_keys = holdings[schedule_keys].drop_duplicates()
    if len(actual_keys) != len(schedule) or len(actual_keys.merge(schedule, on=schedule_keys)) != len(schedule):
        raise ValueError("The E008 holdings do not match the locked schedule.")
    group_keys = ["factor", "split", "signal_date"]
    ordered_groups = tuple(range(1, 11))
    groups = holdings.groupby(group_keys)["group"].unique().map(lambda ids: tuple(sorted(ids)))
    if len(groups) != len(DIRECTIONS) * len(schedule) or not groups.map(lambda ids: ids == ordered_groups).all():
        raise ValueError("Every factor and signal must have ten target groups.")
    if holdings.duplicated([*group_keys, "code"]).any():
        raise ValueError("Duplicate stock target for a factor and signal.")
    return schedule, holdings


def _combine_legs(groups):
    pieces = []
    for (factor, split, bps), data in groups.groupby(TABLE_KEYS, sort=False):
        long_group, short_group = DIRECTIONS[factor]
        columns = [*DATES, "gross_return", "cost_return", "stock_exposure", "turnover"]
        long = data.loc[data.group.eq(long_group), columns]
        short = data.loc[data.group.eq(short_group), columns]
        joined = long.merge(short, on=DATES, suffixes=("_long", "_short"), validate="one_to_one")
        if len(joined) != len(data) // 10:
            raise ValueError("The two strategy legs have different execution periods.")
        joined["gross_return"] = joined["gross_return_long"] - joined["gross_return_short"]
        joined["cost_return"] = joined["cost_return_long"] + joined["cost_return_short"]
        joined["net_return"] = joined["gross_return"] - joined["cost_return"]
        joined["g10_minus_g1_gross"] = (1 if long_group == 10 else -1) * joined["gross_return"]
        joined["net_stock_exposure"] = joined["stock_exposure_long"] - joined["stock_exposure_short"]
        joined["gross_stock_exposure"] = joined["stock_exposure_long"] + joined["stock_exposure_short"]
        for kind in ("gross", "net"):
            joined[f"{kind}_nav"] = (1 + joined[f"{kind}_return"]).cumprod(skipna=False)
        pieces.append(joined.assign(
            factor=factor, split=split, cost_bps=bps, long_group=long_group, short_group=short_group,
        ))
    return pd.concat(pieces, ignore_index=True)


def _summarize(groups, spread):
    rows = []
    for kind, frame in (("long_only_group", groups), ("synthetic_long_short", spread)):
        keys = [*TABLE_KEYS, "group"] if kind == "long_only_group" else TABLE_KEYS
        for identity, data in frame.groupby(keys, sort=False):
            data = data.sort_values("execution_date")
            for basis in ("gross", "net"):
                returns = data[f"{basis}_return"]
                if not np.isfinite(returns).all():
                    raise ValueError(f"Incomplete valuation for {identity}: {basis} returns are unavailable.")
                stats = compute_performance_metrics(returns, periods_per_year=12, annual_risk_free_rate=0.0)
                rows.append({
                    **dict(zip(keys, identity)), "portfolio_type": kind, "return_type": basis,
                    **stats, "mean_monthly_cost_return": data["cost_return"].mean(),
                })
    return pd.DataFrame(rows)


def run_experiment(experiment_name=DEFAULT_EXPERIMENT):
    name = validate_name(experiment_name)
    root = config.RESULTS_ROOT / name
    if root.exists():
        raise FileExistsError(f"Experiment already exists: {root}. Use a new --experiment name.")
    original = config.RESULTS_ROOT / BASELINE
    target_base = config.RESULTS_ROOT / TARGET_BASELINE / "backtest"
    settings = config.load_experiment_config(
        factors=list(DIRECTIONS), target="monthly_open_to_open_return", sampling="monthly",
    )
    snapshot = experiment_snapshot(BASELINE, settings)
    selected = read_locked_selection(original / "screen", snapshot)
    original_config = original / "finalize/experiment_config.json"
    e008_config = target_base / "experiment_config.json"
    saved = _read_json(e008_config)
    if (snapshot != _read_json(original_config)
            or saved["baseline_configuration"] != snapshot
            or saved["locked_selection"] != selected or selected["selected_factors"] != list(DIRECTIONS)
            or saved["excluded_portfolio_codes"] != [EXCLUDED_CODE]):
        raise ValueError("The saved E008 targets are not bound to the current E007 factor definitions.")
    source_paths = {
        "panel": settings["panel_path"], "calendar": settings["calendar_path"],
        "e007_config": original_config, "e007_lock": original / "screen/selected_factors.json",
        "e007_schedule": original / "finalize/monthly_schedule.csv",
        "e008_config": e008_config, "e008_schedule": target_base / "monthly_schedule.csv",
        "e008_holdings": target_base / "monthly_holdings.csv",
        "runner": Path(__file__).resolve(), "account": Path(account.__file__).resolve(),
    }
    hashes = {label: _sha256(path) for label, path in source_paths.items()}
    if (hashes["panel"] != saved["input_sha256"]["panel_path"]
            or hashes["calendar"] != saved["input_sha256"]["calendar_path"]):
        raise ValueError("Daily Panel or calendar content differs from the data used for E008.")
    schedule, holdings = _read_targets(target_base, original / "finalize")
    panel = pd.read_parquet(
        settings["panel_path"], columns=["date", "code", "open", "close", "tradestatus"],
        filters=[("date", "<=", schedule["next_execution_date"].max())],
    )
    event_dates = pd.DatetimeIndex(pd.unique(schedule[["execution_date", "next_execution_date"]].to_numpy().ravel()))
    quotes = account.build_quote_snapshots(panel, event_dates, codes=holdings["code"].unique())
    del panel
    print(f"Loaded {len(holdings):,} E008 targets, {len(schedule)} periods and {len(event_dates)} execution dates.", flush=True)
    schedules = {split: rows.sort_values("execution_date") for split, rows in schedule.groupby("split")}
    accumulated = {kind: [] for kind in ("monthly", "unfilled", "stale", "residual")}
    for (factor, split, group), targets in holdings.groupby(["factor", "split", "group"], sort=False):
        periods = schedules[split]
        for bps in COST_SCENARIOS:
            simulation = account.simulate_account(
                periods, targets[["signal_date", "code", "weight"]], quotes, bps,
            )
            monthly = simulation["monthly"]
            if (len(monthly) != len(periods)
                    or not np.allclose(monthly.equity, monthly.cash + monthly.market_value)
                    or (monthly[["cash", "market_value", "buy_amount", "sell_amount", "transaction_cost"]] < -1e-12).any().any()
                    or not np.allclose(monthly.transaction_cost, (monthly.buy_amount + monthly.sell_amount) * bps / 10_000)
                    or not np.allclose(monthly.net_return + monthly.cost_return, monthly.gross_return)):
                raise ValueError(f"Account reconciliation failed for {(factor, split, group, bps)}.")
            for kind, frame in simulation.items():
                accumulated[kind].append(frame.assign(factor=factor, split=split, group=group, cost_bps=bps))
    tables = {
        kind: pd.concat([frame for frame in frames if not frame.empty] or frames[:1], ignore_index=True)
        for kind, frames in accumulated.items()
    }
    groups = tables["monthly"]
    spread = _combine_legs(groups)
    performance = _summarize(groups, spread)
    if (hashes != {label: _sha256(path) for label, path in source_paths.items()}
            or snapshot != experiment_snapshot(BASELINE, settings)):
        raise ValueError("A frozen input or the execution code changed during E009.")
    info = {
        "experiment_name": name, "factor_baseline": BASELINE, "target_baseline": TARGET_BASELINE,
        "factor_snapshot": snapshot, "locked_selection": selected,
        "inputs_and_code": {label: {"path": str(path), "sha256": hashes[label]} for label, path in source_paths.items()},
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=config.PROJECT_ROOT, text=True).strip(),
        "planned_periods": PERIOD_COUNTS, "direction_groups": DIRECTIONS, "cost_bps_each_side": COST_SCENARIOS,
        "base_cost_bps": 10, "initial_equity_per_account": 1.0, "periods_per_year": 12, "annual_risk_free_rate": 0.0,
        "periods": "Independent monthly open-to-open segments; 2025 is an observed sample.",
        "quote_policy": "Existing Daily Panel open and close; valid trade requires normal status and positive finite open. No adjustment-flag mask.",
        "mark_policy": "On untradable or missing open, carry the most recent normal close available before execution and disclose its date.",
        "account_policy": "Independent long-only groups; fractional research units. Sell executable excess first; prorate executable purchases to cash after fees.",
        "gross_return_policy": "Actual account path, adding back fees as a fraction of beginning equity.",
        "synthetic_spread_policy": "Long group's gross return minus short group's gross return; subtract both groups' actual fee returns. No borrow, margin or real short position.",
    }
    with stage_output(root, "backtest") as output:
        for filename, frame in {
            "monthly_schedule": schedule, "group_returns": groups, "monthly_portfolio_returns": spread,
            "performance_summary": performance, "unfilled_orders": tables["unfilled"],
            "stale_marks": tables["stale"], "residual_holdings": tables["residual"],
        }.items():
            frame.to_csv(output / f"{filename}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        save_json(output / "experiment_config.json", info)
    return root / "backtest"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    args = parser.parse_args(argv)
    print(f"Published: {run_experiment(args.experiment)}")


if __name__ == "__main__":
    main()

