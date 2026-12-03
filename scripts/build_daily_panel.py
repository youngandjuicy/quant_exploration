"""Build the cached BaoStock daily panel independently of experiments."""

import argparse

import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from quant import config
from quant.data.calendar import ensure_trading_calendar, get_trading_dates
from quant.data.pipeline import build_daily_panel_to_parquet, summarize_cache_coverage
from quant.data.universe import clean_stock_basic, filter_a_share_stocks


BATCH_SIZE = 100
METADATA_DIR = config.DATA_RAW_DIR / "baostock" / "metadata"
STOCK_BASIC_PATH = METADATA_DIR / "stock_basic.csv"
TRADE_CALENDAR_PATH = config.CALENDAR_PATH
UNIVERSE_OUTPUT_PATH = config.DATA_INTERIM_DIR / "universe_manifest.csv"
DATASET_OUTPUT_PATH = config.DATA_PROCESSED_DIR / "daily_panel.parquet"


def load_stock_metadata():
    if not STOCK_BASIC_PATH.is_file():
        raise FileNotFoundError(
            f"缺少股票基本资料：{STOCK_BASIC_PATH}\n"
            "请先运行 python scripts/download_metadata.py 获取股票元数据"
        )

    stock_basic = pd.read_csv(STOCK_BASIC_PATH, dtype=str, keep_default_na=False)
    if stock_basic.empty:
        raise ValueError("股票基本资料为空")

    return clean_stock_basic(stock_basic)


def build_download_universe(a_stocks, research_start_date, research_end_date):
    research_start = pd.Timestamp(research_start_date)
    research_end = pd.Timestamp(research_end_date)
    overlaps_study = (
        (a_stocks["ipo_date"] <= research_end)
        & (a_stocks["out_date"].isna() | (a_stocks["out_date"] >= research_start))
    )
    candidates = a_stocks.loc[overlaps_study].sort_values("code").reset_index(drop=True)
    if candidates.empty:
        raise ValueError("研究区间内没有符合条件的 A 股")
    if candidates["code"].duplicated().any():
        raise ValueError("历史股票下载清单存在重复代码")
    return candidates


def save_universe(candidates):
    UNIVERSE_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    output = candidates[["code", "code_name", "ipo_date", "out_date"]]
    output.to_csv(UNIVERSE_OUTPUT_PATH, index=False, encoding="utf-8-sig")
    print(f"历史股票清单已保存至 {UNIVERSE_OUTPUT_PATH}")


def print_cache_plan(report):
    print("\n========== 缓存覆盖分析 ==========")
    for title, key in (
        ("完整命中", "full_hits"),
        ("需要下载完整区间", "full_downloads"),
        ("需要下载前缀", "prefix"),
        ("需要下载尾部", "tail"),
        ("需要补齐内部缺口", "internal_gaps"),
        ("预计新增请求区间数量", "download_requests"),
    ):
        print(f"{title}：{report[key]}")

    reasons = {
        "no_cache": "没有历史缓存",
        "frequency_mismatch": "行情频率不同",
        "adjustment_mismatch": "复权方式不同",
        "fields_mismatch": "字段配置不同",
        "unverified_legacy": "旧文件缺少已确认的请求范围",
        "missing_cache_file": "索引引用的文件缺失",
        "outside_target": "现有覆盖与目标区间无交集",
        "single_snapshot_required": "当前行情配置需要单一快照",
        "force_refresh": "已选择强制刷新",
    }
    for reason, count in sorted(report["reuse_reasons"].items()):
        print(f"缓存未复用原因 · {reasons.get(reason, reason)}：{count} 只")
    print("\n========== 预检结论 ==========")
    print("可以开始构建。预检未下载行情或写入文件。")


def print_panel_coverage(path, calendar, start_date, end_date, required_columns):
    if not path.is_file():
        print("本地 Daily Panel 尚未生成。")
        return

    panel = pq.ParquetFile(path)
    columns = set(panel.schema_arrow.names)
    if missing := required_columns - columns:
        print(f"本地 Daily Panel 缺少所需字段：{sorted(missing)}")
    if "date" not in columns:
        return

    dates = set()
    for batch in panel.iter_batches(columns=["date"]):
        dates.update(value for value in pc.unique(batch.column(0)).to_pylist() if value is not None)
    observed = pd.DatetimeIndex(sorted(dates))
    expected = get_trading_dates(calendar)
    expected = expected[(expected >= pd.Timestamp(start_date)) & (expected <= pd.Timestamp(end_date))]
    missing_dates = expected.difference(observed)
    if missing_dates.empty and required_columns.issubset(columns):
        print("本地 Daily Panel 已覆盖本方案所需字段和交易日。")
    elif not missing_dates.empty:
        first, last = missing_dates[0].date(), missing_dates[-1].date()
        print(f"本地 Daily Panel 缺少 {len(missing_dates)} 个所需交易日，首末缺口：{first} 至 {last}。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="构建沪深 A 股历史日线面板")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="显示行情范围及缓存缺口，不下载行情或写入文件",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="重新下载目标区间并替换其中的行情，保留区间之外的缓存",
    )
    parser.add_argument("--factors", nargs="+", metavar="FACTOR", help="指定本次准备的候选因子")
    parser.add_argument("--target", metavar="TARGET", help="指定本次准备的收益标签")
    parser.add_argument("--sampling", metavar="SAMPLING", help="指定本次准备的信号采样方式")
    args = parser.parse_args(argv)

    try:
        settings = config.load_experiment_config(factors=args.factors, target=args.target, sampling=args.sampling)
        required_columns = {"date", "code", "open", "tradestatus", *settings["target_spec"]["required_columns"]}
        for spec in settings["factor_specs"].values():
            required_columns.update(spec["required_columns"])
        if missing := required_columns - set(config.DAILY_FIELDS.split(",")):
            raise ValueError(f"Daily Panel 行情配置无法提供所需字段：{sorted(missing)}")
        stock_basic = load_stock_metadata()
        calendar, data_range = ensure_trading_calendar(
            config.RESEARCH_START_DATE, config.RESEARCH_END_DATE,
            calendar_path=TRADE_CALENDAR_PATH, dry_run=args.dry_run,
            lookback=config.PANEL_LOOKBACK, forward_horizon=config.PANEL_FORWARD_HORIZON,
            settings=settings,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    a_stocks = filter_a_share_stocks(stock_basic)
    candidates = build_download_universe(
        a_stocks,
        config.RESEARCH_START_DATE,
        config.RESEARCH_END_DATE,
    )
    codes = candidates["code"].tolist()
    start_date = data_range["data_start_date"]
    end_date = data_range["data_end_date"]
    delisted_during_period = candidates["out_date"].between(start_date, end_date).sum()

    print("========== 数据构建预检 ==========")
    print(f"因子 {', '.join(settings['factor_specs'])}，标签 {settings['target_spec']['name']}，采样 {settings['sampling_spec']['name']}")
    print(f"研究区间 {config.RESEARCH_START_DATE} 至 {config.RESEARCH_END_DATE}")
    print(
        "研究交易日范围",
        data_range["research_first_trading_date"],
        "至",
        data_range["research_last_trading_date"],
    )
    print(f"行情下载区间 {start_date} 至 {end_date}")
    print(f"沪深 A 股 {len(a_stocks)} 只，下载清单 {len(codes)} 只")
    print(f"行情覆盖期内有退市日期记录的股票 {delisted_during_period} 只")
    print(f"每批 {BATCH_SIZE} 只，预计 {(len(codes) + BATCH_SIZE - 1) // BATCH_SIZE} 批")
    print(f"复权方式 {config.DAILY_ADJUST_FLAG}")
    print(f"输出文件 {DATASET_OUTPUT_PATH}")
    if args.dry_run:
        print_panel_coverage(DATASET_OUTPUT_PATH, calendar, start_date, end_date, required_columns)
        print_cache_plan(summarize_cache_coverage(codes, start_date, end_date, force_refresh=args.force_refresh))
        return

    build_daily_panel_to_parquet(
        codes=codes,
        start_date=start_date,
        end_date=end_date,
        output_path=DATASET_OUTPUT_PATH,
        batch_size=BATCH_SIZE,
        force_refresh=args.force_refresh,
    )
    save_universe(candidates)


if __name__ == "__main__":
    main()
