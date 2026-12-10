"""Monthly long-only holdings and cash for the E009 research comparison."""

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from quant.portfolio.costs import _validate_cost_bps


EPSILON = 1e-12
PERIOD_DATES = ["signal_date", "execution_date", "next_execution_date"]
ORDER_COLUMNS = [
    "date", "signal_date", "phase", "code", "side", "reason", "target_quantity",
    "planned_quantity", "filled_quantity", "remaining_quantity", "planned_amount",
    "filled_amount",
]
MARK_COLUMNS = [
    "date", "signal_date", "phase", "code", "quantity", "valuation_price",
    "valuation_date", "stale_days", "market_value", "quote_reason",
]


@dataclass(frozen=True, slots=True)
class Quote:
    reason: str
    opening_price: float = math.nan
    prior_close: float = math.nan
    prior_date: pd.Timestamp | None = None

    def mark(self, date):
        if self.reason == "ok":
            return self.opening_price, date
        return self.prior_close, self.prior_date


MISSING_QUOTE = Quote("missing_quote")


def build_quote_snapshots(panel, execution_dates, codes=None):
    """Use normal, finite closes strictly before each execution-day open."""
    event_dates = pd.DatetimeIndex(pd.to_datetime(execution_dates)).astype("datetime64[ns]").unique().sort_values()
    universe = sorted(panel["code"].unique() if codes is None else set(codes))
    data = panel.loc[panel["code"].isin(universe), ["date", "code", "open", "close", "tradestatus"]].copy()
    data["date"] = pd.to_datetime(data["date"]).astype("datetime64[ns]")
    data["code"] = data["code"].astype(object)
    for column in ("open", "close", "tradestatus"):
        data[column] = pd.to_numeric(data[column], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    events = pd.MultiIndex.from_product([event_dates, universe], names=["date", "code"]).to_frame(index=False)
    events["code"] = events["code"].astype(object)
    opening = data.loc[data["date"].isin(event_dates), ["date", "code", "open", "tradestatus"]]
    observed = events.merge(opening, how="left", on=["date", "code"], validate="one_to_one", indicator=True)
    observed["code"] = observed["code"].astype(object)
    observed["reason"] = np.select(
        [
            observed["_merge"].eq("left_only"),
            observed["tradestatus"].eq(0),
            observed["tradestatus"].ne(1),
            ~np.isfinite(observed["open"]) | observed["open"].le(0),
        ],
        ["missing_quote", "suspended", "invalid_tradestatus", "invalid_open"],
        default="ok",
    )
    past = data.loc[
        data["tradestatus"].eq(1) & np.isfinite(data["close"]) & data["close"].gt(0),
        ["date", "code", "close"],
    ].rename(columns={"date": "prior_date", "close": "prior_close"})
    if not past["prior_date"].is_monotonic_increasing:
        past = past.sort_values("prior_date", kind="stable")
    observed = pd.merge_asof(
        observed[["date", "code", "reason", "open"]].sort_values("date", kind="stable"),
        past,
        by="code",
        left_on="date",
        right_on="prior_date",
        allow_exact_matches=False,
    )
    snapshots = {date: {} for date in event_dates}
    for row in observed.itertuples(index=False):
        snapshots[row.date][row.code] = Quote(
            row.reason, row.open, row.prior_close, None if pd.isna(row.prior_date) else row.prior_date,
        )
    return snapshots


def _value_holdings(positions, quotes, date):
    marks = {}
    for code, quantity in positions.items():
        quote = quotes.get(code, MISSING_QUOTE)
        price, price_date = quote.mark(date)
        marks[code] = (quantity, price, price_date, quantity * price, quote.reason)
    return math.fsum(mark[3] for mark in marks.values()), marks


def _record_order(orders, date, signal, phase, code, side, reason, target, planned, filled, price):
    orders.append((
        date, signal, phase, code, side, reason, target, planned, filled, planned - filled,
        planned * price, filled * price if filled else 0.0,
    ))


def _execute(cash, positions, targets, quotes, date, signal, phase, rate, orders):
    """Execute only the allowed net variation; reserve fees before scaling buys."""
    buys = []
    sold = 0.0
    reserved_cash = 0.0
    for code in sorted(positions.keys() | targets.keys()):
        current = positions.get(code, 0.0)
        budget = targets.get(code, 0.0)
        quote = quotes.get(code, MISSING_QUOTE)
        price, _ = quote.mark(date)
        if budget == 0.0:
            goal = 0.0
        elif math.isfinite(price):
            goal = budget / price
        else:
            goal = math.nan
        change = goal - current
        if quote.reason != "ok":
            current_value = current * price if current else 0.0
            if math.isfinite(current_value):
                reserved_cash += max(0.0, budget - current_value)
            if not math.isfinite(change) or abs(change) > EPSILON:
                side = "buy" if change > 0 or (current == 0 and budget > 0) else "sell"
                _record_order(
                    orders, date, signal, phase, code, side, quote.reason, goal, abs(change), 0.0, price,
                )
                if current == 0 and budget > 0:
                    orders[-1] = (*orders[-1][:-2], budget, 0.0)
            continue
        if change < -EPSILON:
            amount = -change * price
            sold += amount
            if goal > 0.0:
                positions[code] = goal
            else:
                del positions[code]
        elif change > EPSILON:
            buys.append((code, goal, change, price))

    cash += sold * (1.0 - rate)
    requested = math.fsum(change * price for _, _, change, price in buys)
    spendable_cash = max(0.0, cash - reserved_cash)
    scale = min(1.0, spendable_cash / (requested * (1.0 + rate))) if requested else 1.0
    bought = 0.0
    for code, goal, change, price in buys:
        filled = change * scale
        if filled > 0:
            positions[code] = positions.get(code, 0.0) + filled
            bought += filled * price
        if change - filled > EPSILON:
            _record_order(orders, date, signal, phase, code, "buy", "insufficient_cash", goal, change, filled, price)
    cash -= bought * (1.0 + rate)
    if cash < -EPSILON * max(1.0, bought):
        raise AssertionError("Executed buys exceeded available cash.")
    return max(0.0, cash), bought, sold, (bought + sold) * rate


def _mark_rows(marks, date, signal, phase):
    for code, (quantity, price, price_date, value, reason) in marks.items():
        age = (date.normalize() - price_date.normalize()).days if price_date is not None else None
        yield date, signal, phase, code, quantity, price, price_date, age, value, reason


def simulate_account(schedule, targets, quotes, cost_bps, *, initial_cash=1.0):
    """Run one independent long-only group from first entry through terminal open."""
    rate = _validate_cost_bps(cost_bps, "cost_bps")
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite.")
    periods = schedule[PERIOD_DATES].apply(pd.to_datetime).sort_values("execution_date", ignore_index=True)
    if periods.empty or periods.isna().any().any():
        raise ValueError("The monthly account requires nonempty complete periods.")
    if (periods["next_execution_date"] <= periods["execution_date"]).any() or (
        periods["execution_date"].iloc[1:].tolist() != periods["next_execution_date"].iloc[:-1].tolist()
    ):
        raise ValueError("Holding periods must be consecutive and nonoverlapping.")
    positions = {}
    cash = initial_cash
    beginning_equity = initial_cash
    month_rows, orders, stale, residual = [], [], [], []
    target_groups = {pd.Timestamp(signal): frame for signal, frame in targets.groupby("signal_date", sort=False)}
    for index, (signal, entry, exit_) in enumerate(periods.itertuples(index=False, name=None)):
        if signal not in target_groups:
            raise ValueError(f"No target holdings for signal {signal.date()}.")
        wanted = target_groups[signal].set_index("code")["weight"]
        if wanted.index.has_duplicates or not np.isfinite(wanted).all() or (wanted <= 0).any() or not np.isclose(
            wanted.sum(), 1.0, rtol=0.0, atol=1e-8,
        ):
            raise ValueError("Every period must have unique, positive target weights totaling one.")
        opening_buy = opening_sell = opening_cost = 0.0
        if math.isfinite(beginning_equity):
            desired = (wanted * beginning_equity).to_dict()
            cash, opening_buy, opening_sell, opening_cost = _execute(
                cash, positions, desired, quotes[entry], entry, signal, "rebalance", rate, orders,
            )
        else:
            # Without equity, new position sizes and spendable allocation cannot be determined.
            for code in wanted.index:
                _record_order(
                    orders, entry, signal, "rebalance", code, "unknown", "unvalued_equity",
                    math.nan, math.nan, 0.0, math.nan,
                )

        terminal_sell = terminal_cost = 0.0
        final = index == len(periods) - 1
        if final:
            cash, _, terminal_sell, terminal_cost = _execute(
                cash, positions, {}, quotes[exit_], exit_, signal, "liquidation", rate, orders,
            )
        market_value, marks = _value_holdings(positions, quotes[exit_], exit_)
        equity = cash + market_value
        if not math.isfinite(cash) or cash < 0 or (math.isfinite(equity) and equity <= 0):
            raise AssertionError("Monthly cash must be nonnegative and valued equity must be positive.")
        if any(not math.isfinite(q) or q <= 0 for q in positions.values()):
            raise AssertionError("Retained share quantities must be positive and finite.")
        end_rows = list(_mark_rows(marks, exit_, signal, "liquidation" if final else "period_end"))
        old_marks = [row for row in end_rows if row[6] is None or row[7] > 0]
        stale.extend(old_marks)
        if final:
            residual.extend(end_rows)

        sell_amount = opening_sell + terminal_sell
        cost = opening_cost + terminal_cost
        cost_return = cost / beginning_equity
        net_return = equity / beginning_equity - 1
        month_rows.append({
            "signal_date": signal, "execution_date": entry, "next_execution_date": exit_,
            "beginning_equity": beginning_equity, "equity": equity, "cash": cash,
            "market_value": market_value, "cash_ratio": cash / equity,
            "stock_exposure": market_value / equity, "n_positions": len(positions),
            "n_unvalued": sum(not math.isfinite(value[3]) for value in marks.values()),
            "stale_market_value": math.fsum(row[8] for row in old_marks if math.isfinite(row[8])),
            "stale_days_max": max((row[7] for row in old_marks if row[7] is not None), default=0),
            "buy_amount": opening_buy, "sell_amount": sell_amount,
            "opening_sell_amount": opening_sell, "terminal_sell_amount": terminal_sell,
            "opening_cost": opening_cost, "terminal_cost": terminal_cost, "transaction_cost": cost,
            "cost_return": cost_return, "buy_turnover": opening_buy / beginning_equity,
            "sell_turnover": sell_amount / beginning_equity,
            "turnover": (opening_buy + sell_amount) / beginning_equity,
            "one_way_turnover": max(opening_buy, sell_amount) / beginning_equity,
            "gross_return": net_return + cost_return, "net_return": net_return,
            "net_nav": equity / initial_cash,
        })
        beginning_equity = equity

    monthly = pd.DataFrame(month_rows)
    monthly["gross_nav"] = (1.0 + monthly["gross_return"]).cumprod(skipna=False)
    return {
        "monthly": monthly,
        "unfilled": pd.DataFrame(orders, columns=ORDER_COLUMNS),
        "stale": pd.DataFrame(stale, columns=MARK_COLUMNS),
        "residual": pd.DataFrame(residual, columns=MARK_COLUMNS),
    }

