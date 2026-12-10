"""Plot the published E009 monthly synthetic long-short returns at 10 bp."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib import dates as mdates, font_manager, pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np
import pandas as pd


EXPERIMENT = Path(__file__).resolve().parents[1] / "results/holding_ret_backtest_monthly_e009"
COST_BPS = 10
SPLITS = {
    "Discovery": "发现期",
    "Validation": "验证期",
    "Final_Test": "最终检验期",
}
FACTORS = {
    "holding_ret": ("原始", "#255E87", (0, (5, 2.6))),
    "holding_ret_adj": ("调整", "#AD4D2B", "-"),
}
DATES = ["signal_date", "execution_date", "next_execution_date"]
INK = "#192C3B"
MUTED = "#4C5D6B"


def load_curves(backtest):
    """Rebuild and validate six account paths against their published schedules and metrics."""
    monthly = pd.read_csv(
        backtest / "monthly_portfolio_returns.csv",
        usecols=[*DATES, "factor", "split", "cost_bps", "net_return", "net_nav"],
    )
    schedule = pd.read_csv(backtest / "monthly_schedule.csv", usecols=["split", *DATES])
    performance = pd.read_csv(
        backtest / "performance_summary.csv",
        usecols=[
            "factor", "split", "cost_bps", "portfolio_type", "return_type",
            "n_periods", "total_return", "max_drawdown",
        ],
    )
    monthly = monthly.loc[monthly["cost_bps"].eq(COST_BPS)].copy()
    performance = performance.loc[
        performance["cost_bps"].eq(COST_BPS)
        & performance["portfolio_type"].eq("synthetic_long_short")
        & performance["return_type"].eq("net")
    ].set_index(["split", "factor"])
    expected_accounts = {(split, factor) for split in SPLITS for factor in FACTORS}
    if set(monthly.groupby(["split", "factor"], dropna=False).groups) != expected_accounts:
        raise ValueError("10 bp 策略数据缺少账户或包含未知因子及阶段。")
    if (
        not performance.index.is_unique
        or set(performance.index) != expected_accounts
        or set(schedule["split"]) != set(SPLITS)
    ):
        raise ValueError("绩效表或日程的分段与策略数据不一致。")

    for table in (monthly, schedule):
        for column in DATES:
            table[column] = pd.to_datetime(table[column], format="%Y-%m-%d", errors="raise")

    curves = {}
    for (split, factor), rows in monthly.groupby(["split", "factor"], sort=False):
        if (
            rows[DATES].isna().any().any()
            or not rows["signal_date"].is_unique
            or not rows["next_execution_date"].is_unique
            or not (
                rows["signal_date"].lt(rows["execution_date"])
                & rows["execution_date"].lt(rows["next_execution_date"])
            ).all()
        ):
            raise ValueError(f"{split} / {factor} 含缺失、重复或无效的日期。")
        ascending = rows["next_execution_date"].is_monotonic_increasing
        rows = rows.sort_values("next_execution_date", ignore_index=True)
        planned = schedule.loc[schedule["split"].eq(split), DATES].sort_values(
            "next_execution_date", ignore_index=True,
        )
        if not rows[DATES].equals(planned):
            raise ValueError(f"{split} / {factor} 的实际持有期与已发布的逐月日程不一致。")

        returns = rows["net_return"].to_numpy()
        if not np.isfinite(returns).all() or (returns <= -1).any():
            raise ValueError(f"{split} / {factor} 包含缺失或无效的月度净收益。")
        nav = np.r_[1.0, np.cumprod(1.0 + returns)]
        drawdown = nav / np.maximum.accumulate(nav) - 1.0
        benchmark = performance.loc[(split, factor)]
        np.testing.assert_allclose(nav[1:], rows["net_nav"], rtol=1e-10, atol=1e-12)
        np.testing.assert_allclose(
            [len(rows), nav[-1] - 1.0, drawdown.min()],
            [benchmark["n_periods"], benchmark["total_return"], benchmark["max_drawdown"]],
            rtol=1e-10,
            atol=1e-12,
        )
        dates = pd.DatetimeIndex([rows["execution_date"].iloc[0], *rows["next_execution_date"]])
        curves[split, factor] = pd.DataFrame({"nav": nav, "drawdown": drawdown}, index=dates)
        print(
            f"{split} / {factor} | {len(rows)} 月 | 净值 {nav[-1]:.6f} | "
            f"累计净收益 {nav[-1] - 1.0:+.4%} | 最大回撤 {drawdown.min():.4%} | "
            f"原始日期{'升序' if ascending else '已重新排序'}"
        )

    return curves


def chinese_font():
    """Pick an installed Chinese font for PNG and keep SVG text editable."""
    installed = {entry.name for entry in font_manager.fontManager.ttflist}
    names = ["Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "SimHei"]
    candidates = [name for name in names if name in installed]
    if not candidates:
        raise RuntimeError("绘图需要中文字体，例如 Microsoft YaHei 或 Noto Sans CJK SC。")
    return [*candidates, "sans-serif"]


def plot_curves(curves, output, metric):
    is_nav = metric == "nav"
    title = "筹码收益策略净值" if is_nav else "筹码收益策略回撤"
    detail = "各阶段独立从 1.0 起算" if is_nav else "以各阶段净值的历史峰值为基准"
    ylabel = "策略净值（倍）" if is_nav else "回撤（%）"
    reference = 1.0 if is_nav else 0.0
    if is_nav:
        limits = 0, max(curve[metric].max() for curve in curves.values()) * 1.08
    else:
        limits = min(curve[metric].min() for curve in curves.values()) * 1.12, 0.02

    with plt.rc_context({
        "font.family": chinese_font(),
        "axes.unicode_minus": True,
        "path.simplify": False,
        "svg.fonttype": "none",
        "svg.hashsalt": "holding_ret_e009",
    }):
        fig, axes = plt.subplots(1, 3, figsize=(15.5, 6.15), sharey=True, facecolor="white")
        fig.subplots_adjust(left=0.072, right=0.976, bottom=0.18, top=0.704, wspace=0.13)
        fig.text(0.072, 0.945, title, size=25, weight="bold", color=INK, va="top")
        fig.text(
            0.072, 0.866, f"单边成本 {COST_BPS} bp　·　月度合成多空净收益　·　{detail}",
            color=MUTED, size=11.5, va="top",
        )
        handles = [
            Line2D([], [], color=color, ls=style, lw=2.2, label=f"{label}筹码收益（{factor}）")
            for factor, (label, color, style) in FACTORS.items()
        ]
        fig.legend(
            handles=handles, loc="upper right", bbox_to_anchor=(0.979, 0.951),
            frameon=False, handlelength=2.8, labelcolor=INK, fontsize=10,
        )
        for ax, (split, split_label) in zip(axes, SPLITS.items()):
            n_periods = len(curves[split, "holding_ret"]) - 1
            ax.text(
                0, 1.135, f"{split_label}　·　{n_periods} 个月", transform=ax.transAxes,
                va="bottom", color=INK, weight="bold", size=13,
            )
            ax.axhline(reference, color="#8495A3", linewidth=1.05, zorder=2)
            for factor_index, (factor, (label, color, style)) in enumerate(FACTORS.items()):
                curve = curves[split, factor][metric]
                ax.plot(curve.index, curve, color=color, ls=style, lw=2.05, zorder=3)
                point = curve.index[-1] if is_nav else curve.idxmin()
                value = curve.loc[point]
                ax.scatter(point, value, s=26, color=color, edgecolor="white", linewidth=0.65, zorder=4)
                annotation = (
                    f"{label} {value:.3f}（{value - 1:+.2%}）" if is_nav
                    else f"{label}最大回撤 {value:.2%}"
                )
                ax.text(
                    0.01 + 0.51 * factor_index, 1.066, annotation, transform=ax.transAxes,
                    va="bottom", color=color, size=10.3,
                )
            locator = mdates.AutoDateLocator(minticks=4, maxticks=6)
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
            ax.yaxis.set_major_locator(MaxNLocator(nbins=7 if is_nav else 6))
            if not is_nav:
                ax.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
            ax.set_ylim(*limits)
            ax.margins(x=0.035)
            ax.set_axisbelow(True)
            ax.grid(axis="y", color="#DFE5EA", linewidth=0.65)
            ax.tick_params(axis="both", colors=MUTED, labelsize=9, length=0, pad=8)
            ax.spines[["top", "right"]].set_visible(False)
            for side in ("bottom", "left"):
                ax.spines[side].set_color("#BBC6CE")
                ax.spines[side].set_linewidth(0.75)

        axes[0].set_ylabel(ylabel, color=INK, fontsize=11.5, labelpad=10)
        fig.supxlabel("持有期结束日期", x=0.52, y=0.079, size=11.5, color=INK)
        fig.text(
            0.072, 0.033, "初始点为首次入场日，其余点为月度退出日。最终检验期为已观察样本。",
            size=9, color=MUTED,
        )
        output.mkdir(parents=True, exist_ok=True)
        stem = "equity_curve_10bp" if is_nav else "drawdown_curve_10bp"
        fig.savefig(output / f"{stem}.png", dpi=240)
        fig.savefig(output / f"{stem}.svg", metadata={"Date": None})
        plt.close(fig)


def main():
    curves = load_curves(EXPERIMENT / "backtest")
    for metric in ("nav", "drawdown"):
        plot_curves(curves, EXPERIMENT / "figures", metric)


if __name__ == "__main__":
    main()
