"""Command-line entry point for experiments on a prepared daily panel."""

import argparse

import pandas as pd

from . import config
from .data.calendar import clean_trade_calendar, get_required_data_range, get_trading_dates
from .experiment import (
    experiment_snapshot,
    lock_selection,
    read_locked_selection,
    save_json,
    save_screen_selection,
    stage_output,
    validate_name,
)
from .portfolio.backtest import run_backtests
from .research.pipeline import build_factor_data, get_stage_splits, run_factor_evaluation


_FINAL_TEST_NOTICE = (
    "Finalize and Backtest both use Final Test data. Once you observe either result, "
    "treat that date range as used for any later factor or parameter revision, "
    "even under a new experiment name."
)


def load_research_data(
    *, panel_path, calendar_path, splits, lookback, forward_horizon, required_columns,
    limit_end=True,
):
    """Load only the requested columns and dates from prepared local files."""
    raw_calendar = pd.read_csv(calendar_path, dtype=str, keep_default_na=False)
    calendar = clean_trade_calendar(raw_calendar)
    trading_dates = get_trading_dates(calendar)
    required = get_required_data_range(
        calendar, splits[0][1], splits[-1][2], lookback=lookback,
        forward_horizon=forward_horizon,
    )
    start = pd.Timestamp(required["data_start_date"])
    end = pd.Timestamp(required["data_end_date"])
    filters = [("date", ">=", start)]
    if limit_end:
        filters.append(("date", "<=", end))

    daily_panel = pd.read_parquet(
        panel_path,
        engine="pyarrow",
        columns=list(dict.fromkeys(["date", "code", *required_columns])),
        filters=filters,
    )
    if daily_panel.empty:
        raise ValueError(f"Prepared panel contains no rows for {start.date()} through {end.date()}.")
    if daily_panel["date"].min() > start or daily_panel["date"].max() < end:
        raise ValueError(f"Prepared panel must cover {start.date()} through {end.date()}.")

    if limit_end:
        trading_dates = trading_dates[(trading_dates >= start) & (trading_dates <= end)]
    return daily_panel, trading_dates


def _save_tables(directory, tables):
    for name, table in tables.items():
        table.to_csv(
            directory / f"{name}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d",
        )


def _run(args):
    experiment_name = validate_name(args.experiment)
    settings = config.load_experiment_config()
    factor_specs = settings["factor_specs"]
    if not factor_specs:
        raise ValueError("Configure at least one candidate factor.")
    for name in factor_specs:
        validate_name(name)
    if len({name.casefold() for name in factor_specs}) != len(factor_specs):
        raise ValueError("Factor names must be unique even on case-insensitive filesystems.")

    experiment_dir = config.RESULTS_ROOT / experiment_name
    screen_dir = experiment_dir / "screen"
    stage = args.stage if args.mode == "evaluate" else "backtest"
    split_stage = "screen" if stage in {"screen", "lock"} else "finalize"
    data_splits = get_stage_splits(settings["splits"], split_stage)
    snapshot = experiment_snapshot(experiment_name, settings)
    if stage == "lock":
        locked = lock_selection(screen_dir, snapshot, args.select)
        print(f"Locked factors: {', '.join(locked['selected_factors'])}")
        return

    selection = None if stage == "screen" else read_locked_selection(screen_dir, snapshot)
    if selection is not None:
        print(_FINAL_TEST_NOTICE)
    active_factors = factor_specs if selection is None else {
        name: factor_specs[name] for name in selection["selected_factors"]
    }
    target = settings["target_spec"]
    required_columns = [col for spec in active_factors.values() for col in spec["required_columns"]]
    if args.mode == "evaluate":
        required_columns.extend(target["required_columns"])
    else:
        required_columns.extend(["open", "tradestatus"])

    # Backtest exit coverage is checked against its own schedule by run_backtests.
    forward_horizon = target["horizon"] if stage == "finalize" and data_splits[-1][3] else 0
    with stage_output(experiment_dir, stage) as output:
        daily_panel, trading_dates = load_research_data(
            panel_path=settings["panel_path"], calendar_path=settings["calendar_path"],
            splits=data_splits, lookback=max(spec["lookback"] for spec in active_factors.values()),
            forward_horizon=forward_horizon, required_columns=required_columns,
            limit_end=args.mode == "evaluate",
        )
        if args.mode == "evaluate":
            tables = run_factor_evaluation(
                daily_panel, trading_dates, stage=stage, factor_specs=active_factors,
                target_spec=target, splits=data_splits, n_groups=settings["n_groups"],
                min_stocks=settings["min_stocks"],
                selection_rules=settings["selection_rules"] if stage == "screen" else (),
                selected_factors=None if selection is None else selection["selected_factors"],
            )
            if stage == "screen":
                _save_tables(output, {name: tables[name] for name in ("factor_evaluation", "selection_report")})
                save_screen_selection(output, snapshot, tables["selection_report"])
            else:
                _save_tables(output, tables)
        else:
            for name, factor_spec in active_factors.items():
                factor_df = build_factor_data(daily_panel, trading_dates, factor_spec)
                tables = run_backtests(
                    factor_df=factor_df, daily_panel=daily_panel, trading_dates=trading_dates,
                    splits=data_splits, n_groups=settings["n_groups"], min_stocks=settings["min_stocks"],
                    **settings["backtest"],
                )
                for table in tables.values():
                    table.insert(0, "factor", name)
                factor_dir = output / name
                factor_dir.mkdir()
                _save_tables(factor_dir, tables)
                del tables, factor_df

        save_json(output / "experiment_config.json", snapshot)
        if selection is not None:
            save_json(output / "selected_factors.json", selection)
        if experiment_snapshot(experiment_name, settings) != snapshot:
            raise ValueError("Experiment inputs or definitions changed during execution.")
    print(f"{stage} saved to {experiment_dir / stage}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=_FINAL_TEST_NOTICE)
    parser.add_argument("--mode", required=True, choices=("evaluate", "backtest"))
    parser.add_argument("--stage", choices=("screen", "lock", "finalize"))
    parser.add_argument("--select", nargs="+", metavar="FACTOR", help="Confirm specific Screen candidates")
    parser.add_argument("--experiment", default=config.DEFAULT_EXPERIMENT_NAME)
    args = parser.parse_args(argv)
    if (args.mode == "evaluate") != (args.stage is not None):
        parser.error("--stage is required for evaluate and unavailable for backtest")
    if args.select is not None and args.stage != "lock":
        parser.error("--select requires --mode evaluate --stage lock")
    try:
        _run(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
