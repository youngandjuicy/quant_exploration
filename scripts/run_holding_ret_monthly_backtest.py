"""Run the E008 monthly baseline using E007's locked factors and the existing portfolio functions."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from quant import config
from quant.experiment import experiment_snapshot, read_locked_selection, save_json, stage_output, validate_name
from quant.main import load_research_data
from quant.portfolio.backtest import _compute_group_performance
from quant.portfolio.construction import build_equal_weight_portfolios
from quant.portfolio.costs import compute_group_net_returns, compute_long_short_net_returns
from quant.portfolio.returns import compute_stock_holding_returns
from quant.research.pipeline import build_factor_data, get_stage_splits
from quant.research.planning import bind_coverage

BASELINE = "holding_ret_adj_oos_2025_v1"
DEFAULT_EXPERIMENT = "holding_ret_backtest_monthly_v1"
DIRECTIONS = {"holding_ret": (1, 10), "holding_ret_adj": (10, 1)}
EXCLUDED_CODE = "sz.302132"
COST_SCENARIOS = (5, 10, 20)
QUOTE_BASIS = 1
DATES = ["signal_date", "execution_date", "next_execution_date"]
POSITION_KEYS = [*DATES, "group"]


def build_stock_returns(portfolio, quotes):
    """Check each actual price endpoint without changing signal membership or weights."""
    quotes = quotes.assign(**{field: pd.to_numeric(quotes[field], errors="coerce")
                              for field in ("open", "tradestatus", "adjustflag")})
    basis = quotes["adjustflag"].eq(QUOTE_BASIS)
    acceptable = quotes[["date", "code", "open", "tradestatus"]].copy()
    acceptable["open"] = acceptable["open"].where(basis)
    holdings = compute_stock_holding_returns(portfolio, acceptable)
    for side, day in (("entry", "execution_date"), ("exit", "next_execution_date")):
        fields = quotes[["date", "code", "adjustflag", "open", "tradestatus"]].assign(quote_found=True).rename(columns={
            "date": day, "quote_found": "_quote_found",
            "adjustflag": f"{side}_adjustflag",
            "open": f"{side}_quoted_open",
            "tradestatus": f"{side}_quoted_tradestatus",
        })
        holdings = holdings.merge(fields, on=[day, "code"], how="left", validate="many_to_one")
        found = holdings.pop("_quote_found").eq(True).to_numpy(dtype=bool, na_value=False)
        status = holdings[f"{side}_quoted_tradestatus"].to_numpy(dtype=float, na_value=np.nan)
        price = holdings[f"{side}_quoted_open"].to_numpy(dtype=float, na_value=np.nan)
        flag = holdings[f"{side}_adjustflag"].to_numpy(dtype=float, na_value=np.nan)
        holdings[f"{side}_quote_status"] = np.select(
            [~found, status != 1, flag != QUOTE_BASIS, ~np.isfinite(price) | (price <= 0)],
            ["missing_quote", "not_trading", "unexpected_adjustflag", "invalid_open"],
            default="ok",
        )
    return holdings


def evaluate_periods(holdings, factor, split, cost_bps):
    """Apply the existing cost, terminal sale, compounding, and strict performance rules."""
    groups = compute_group_net_returns(holdings, cost_bps, cost_bps, liquidate_at_end=True)
    groups = groups.sort_values(["group", "execution_date"]).reset_index(drop=True)
    for kind in ("gross", "net"):
        groups[f"{kind}_nav"] = groups.groupby("group")[f"{kind}_return"].transform(
            lambda values: (1 + values).cumprod(skipna=False),
        )
    counts = holdings.assign(valid_holding=np.isfinite(holdings["stock_return"])).groupby(
        POSITION_KEYS, as_index=False,
    ).agg(n_holdings=("code", "size"), n_valid_holdings=("valid_holding", "sum"))
    groups = groups.merge(counts, on=POSITION_KEYS, validate="one_to_one")

    long_group, short_group = DIRECTIONS[factor]
    spread = compute_long_short_net_returns(holdings, cost_bps, cost_bps, long_group, short_group)
    spread["long_group"] = long_group
    spread["short_group"] = short_group
    spread["short_pnl_before_cost"] = -spread["short_gross_return"]
    # Keep a common ranking diagnostic apart from the strategy-specific spread.
    spread["g10_minus_g1_gross"] = spread["long_short_gross_return"] * (1 if long_group == 10 else -1)

    frames = []
    for kind in ("gross", "net"):
        account = groups[["group", "execution_date", f"{kind}_return"]].rename(
            columns={f"{kind}_return": "net_return"},
        )
        theoretical = spread[["execution_date", f"{kind}_long_short_return" if kind == "net"
                             else "long_short_gross_return"]].copy()
        theoretical.columns = ["execution_date", "net_return"]
        theoretical["group"] = "theoretical_long_short"
        for series in (account, theoretical):
            stats = _compute_group_performance(series, periods_per_year=12, annual_risk_free_rate=0.0)
            stats["return_type"] = kind
            frames.append(stats)
    performance = pd.concat(frames, ignore_index=True)
    for frame in (groups, spread, performance):
        frame.insert(0, "cost_bps", cost_bps)
        frame.insert(0, "split", split)
        frame.insert(0, "factor", factor)
    return groups, spread, performance


def continuity_diagnostics(panel, trading_dates, schedule, holdings):
    """Measure preclose discontinuities on holdings, retaining the unmodified baseline."""
    earliest = trading_dates[trading_dates.get_loc(schedule["execution_date"].min()) - 1]
    relevant = panel["date"].ge(earliest) & panel["code"].ne(EXCLUDED_CODE)
    data = panel.loc[relevant, ["date", "code", "close", "preclose", "tradestatus", "adjustflag", "pctChg"]].copy()
    data["session"] = trading_dates.get_indexer(data["date"])
    previous = data.groupby("code", sort=False)[["session", "close", "tradestatus", "adjustflag"]].shift()
    comparable = (
        data["session"].sub(previous["session"]).eq(1)
        & data["tradestatus"].eq(1) & previous["tradestatus"].eq(1)
        & data["adjustflag"].eq(QUOTE_BASIS) & previous["adjustflag"].eq(QUOTE_BASIS)
        & np.isfinite(data["preclose"]) & data["preclose"].gt(0)
        & np.isfinite(previous["close"]) & previous["close"].gt(0)
    )
    gap = comparable & ~np.isclose(data["preclose"], previous["close"], rtol=1e-8, atol=1e-8)
    breaks = data.loc[gap, ["date", "code", "preclose", "close", "pctChg"]].copy()
    breaks["previous_close"] = previous.loc[gap, "close"]
    breaks["preclose_gap_pct"] = breaks["preclose"] / breaks["previous_close"] - 1

    breaks["date"] = breaks["date"].astype("datetime64[ns]")
    periods = schedule.sort_values("next_execution_date")
    in_period = pd.merge_asof(breaks.sort_values("date"), periods[[*DATES, "split"]],
                              left_on="date", right_on="next_execution_date", direction="forward")
    in_period = in_period.loc[in_period["date"].gt(in_period["execution_date"])]
    exposures = in_period.merge(
        holdings[["factor", "split", "signal_date", "code", "group", "weight", "stock_return"]],
        on=["split", "signal_date", "code"], how="inner", validate="many_to_many",
    )
    return in_period, exposures.assign(weighted_stock_return=exposures["weight"] * exposures["stock_return"])


def diagnostics(holdings, groups, spread, exposures):
    base = groups.loc[groups.cost_bps.eq(10)]
    pair = spread.loc[spread.cost_bps.eq(10)]
    pair_counts = pair.groupby(["factor", "split"])[["long_short_gross_return", "net_long_short_return"]].count()
    group_counts = base.groupby(["factor", "split"])[["gross_return", "net_return", "net_nav"]].count()
    detail = holdings.assign(
        invalid_return=~np.isfinite(holdings["stock_return"]),
        entry_invalid=holdings.entry_quote_status.ne("ok"),
        exit_invalid=holdings.exit_quote_status.ne("ok"),
        cross_basis=holdings.entry_adjustflag.notna() & holdings.exit_adjustflag.notna()
                    & holdings.entry_adjustflag.ne(holdings.exit_adjustflag),
        other_basis=holdings.entry_adjustflag.eq(3) & holdings.exit_adjustflag.eq(3),
    ).groupby(["factor", "split"]).agg(
        holdings=("code", "size"), invalid_returns=("invalid_return", "sum"),
        invalid_entry=("entry_invalid", "sum"), invalid_exit=("exit_invalid", "sum"),
        cross_basis=("cross_basis", "sum"), both_flags_3=("other_basis", "sum"),
    )
    affected = exposures.drop_duplicates(["factor", "split", "signal_date", "code"])
    return detail.join(group_counts.add_prefix("valid_group_months_")).join(
        pair_counts.add_prefix("valid_strategy_months_"),
    ).join(affected.groupby(["factor", "split"]).size().rename("holdings_with_preclose_gap")).fillna(0).reset_index()


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_experiment(experiment_name=DEFAULT_EXPERIMENT):
    name = validate_name(experiment_name)
    root = config.RESULTS_ROOT / name
    if root.exists():
        raise FileExistsError(f"Experiment already exists: {root}. Use a new --experiment name.")
    old = config.RESULTS_ROOT / BASELINE
    settings = config.load_experiment_config(
        factors=list(DIRECTIONS), target="monthly_open_to_open_return", sampling="monthly",
    )
    snapshot = experiment_snapshot(BASELINE, settings)
    locked = read_locked_selection(old / "screen", snapshot)
    saved = json.loads((old / "finalize/experiment_config.json").read_text(encoding="utf-8"))
    if snapshot != saved or locked["selected_factors"] != list(DIRECTIONS):
        raise ValueError("The current factor definitions or research inputs differ from E007 Finalize.")
    hashes = {key: _sha256(settings[key]) for key in ("panel_path", "calendar_path")}
    factors, target, sampling = settings["factor_specs"], settings["target_spec"], settings["sampling_spec"]
    splits = get_stage_splits(settings["splits"], "finalize")
    panel, dates, plan = load_research_data(
        panel_path=settings["panel_path"], calendar_path=settings["calendar_path"], splits=splits,
        lookback=max(spec["lookback"] for spec in factors.values()),
        required_columns=["open", "preclose", "pctChg", *(
            col for spec in factors.values() for col in spec["required_columns"]
        )], target_spec=target, sampling_spec=sampling,
    )
    signals = bind_coverage(plan, panel["date"].unique())
    schedule = signals.loc[signals.status.eq("eligible"), [*DATES, "next_signal_date", "split"]].copy()
    published = pd.read_csv(old / "finalize/monthly_schedule.csv", dtype=str)
    published_schedule = published[schedule.columns]
    checks = schedule.copy()
    for col in checks.columns.drop("split"):
        checks[col] = checks[col].dt.strftime("%Y-%m-%d")
    pd.testing.assert_frame_equal(checks.reset_index(drop=True), published_schedule, check_dtype=False)
    for col in schedule.columns.drop("split"):
        schedule[col] = schedule[col].astype("datetime64[ns]")
    for _, periods in schedule.groupby("split"):
        if not (periods["next_execution_date"].iloc[:-1].to_numpy() == periods["execution_date"].iloc[1:].to_numpy()).all():
            raise ValueError("Independent backtest periods must be consecutive within each split.")

    quote_dates = schedule[["execution_date", "next_execution_date"]].stack()
    quotes = panel.loc[panel.date.isin(quote_dates) & panel.code.ne(EXCLUDED_CODE),
                       ["date", "code", "open", "tradestatus", "adjustflag"]]
    factor_panel = panel.loc[panel.date.between(plan.factor_start, plan.factor_end)]
    stock_tables = []
    for factor, spec in factors.items():
        values = build_factor_data(factor_panel, plan.factor_calendar, spec)
        # Preserve the E007 market calculation; exclude the verified bad-price stock only from portfolios.
        values = values.loc[values.date.isin(schedule["signal_date"]) & values.code.ne(EXCLUDED_CODE)]
        print(f"{factor}: {len(values):,} permitted signal rows", flush=True)
        for split, periods in schedule.groupby("split", sort=False):
            portfolio = build_equal_weight_portfolios(values, periods, n_groups=settings["n_groups"],
                                                       min_stocks=settings["min_stocks"])
            positions = build_stock_returns(portfolio, quotes)
            stock_tables.append(positions.assign(factor=factor, split=split))
        del values
    del factor_panel
    holdings = pd.concat(stock_tables, ignore_index=True)
    valid_gaps, exposures = continuity_diagnostics(panel, dates, schedule, holdings)
    del panel
    results = [evaluate_periods(period, factor, split, bps)
               for (factor, split), period in holdings.groupby(["factor", "split"], sort=False)
               for bps in COST_SCENARIOS]
    groups, spread, performance = (pd.concat(frames, ignore_index=True) for frames in zip(*results))
    quality = diagnostics(holdings, groups, spread, exposures)
    failures = holdings.loc[~np.isfinite(holdings.stock_return)]
    print(quality.to_string(index=False), flush=True)
    print(f"Unverified price continuity gaps: {len(valid_gaps):,} within scheduled holding periods; "
          f"{len(exposures):,} portfolio exposures.", flush=True)
    if not failures.empty:
        print("Examples of invalid returns:", flush=True)
        print(failures.loc[:, ["factor", "split", *DATES, "group", "code",
                              "entry_quote_status", "exit_quote_status"]].head(8).to_string(index=False), flush=True)
    if hashes != {key: _sha256(settings[key]) for key in hashes} or snapshot != experiment_snapshot(BASELINE, settings):
        raise ValueError("A locked data input or workflow definition changed during execution.")

    experiment = {
        "experiment_name": name,
        "baseline": BASELINE,
        "baseline_configuration": saved,
        "locked_selection": locked,
        "input_sha256": hashes,
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=config.PROJECT_ROOT, text=True).strip(),
        "runner_sha256": _sha256(Path(__file__)),
        "direction_groups": {factor: {"long": lg, "short": sg} for factor, (lg, sg) in DIRECTIONS.items()},
        "cost_bps_each_side": list(COST_SCENARIOS),
        "base_cost_bps": 10,
        "annual_risk_free_rate": 0.0,
        "quote_adjustflag_required": QUOTE_BASIS,
        "excluded_portfolio_codes": [EXCLUDED_CODE],
        "missing_holdings_policy": "legacy strict; periods and subsequent NAV are missing, no renormalization",
        "continuity_review": "consecutive normal flag-1 preclose versus prior close, rtol=atol=1e-8; diagnosis only",
        "theoretical_spread": "standalone leg gross difference less estimated leg costs; no short account or final liquidation",
    }
    with stage_output(root, "backtest") as output:
        for filename, frame in {
            "signals": signals,
            "monthly_schedule": schedule,
            "group_returns": groups,
            "monthly_portfolio_returns": spread,
            "monthly_holdings": holdings[["factor", "split", *DATES, "group", "code", "weight"]],
            "performance_summary": performance,
            "data_quality_summary": quality,
            "invalid_holdings": failures,
            "price_continuity": exposures,
        }.items():
            frame.to_csv(output / f"{filename}.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        save_json(output / "experiment_config.json", experiment)
    return root / "backtest"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    args = parser.parse_args(argv)
    print(f"Published: {run_experiment(args.experiment)}")


if __name__ == "__main__":
    main()

