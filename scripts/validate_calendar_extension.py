"""Validate BaoStock calendar extension against a disposable copy."""

import hashlib
from io import BytesIO
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from quant import config
from quant.data import baostock_client
from quant.data.calendar import (
    CalendarCoverageError,
    clean_trade_calendar,
    ensure_trading_calendar,
    get_required_data_range,
)


RESEARCH_START = "2015-01-01"
RESEARCH_END = "2024-12-31"
TIMEOUT_SECONDS = 45


def _validate_copy(calendar_path):
    try:
        _run_extension(calendar_path)
    except Exception as exc:
        print(f"验证失败（{type(exc).__name__}）：{exc}", flush=True)
        raise SystemExit(1) from None


def _run_extension(calendar_path):
    options = {
        "lookback": config.PANEL_LOOKBACK,
        "forward_horizon": config.PANEL_FORWARD_HORIZON,
    }
    try:
        ensure_trading_calendar(
            RESEARCH_START, RESEARCH_END, calendar_path=calendar_path, dry_run=True, **options,
        )
    except CalendarCoverageError as exc:
        print(f"待补范围（离线预检）：{exc}", flush=True)
    else:
        raise ValueError("临时副本已覆盖本研究区间，本次无法验证真实扩展请求")

    query = baostock_client.query_trade_dates
    requests = 0

    def report_query(start_date, end_date):
        nonlocal requests
        requests += 1
        print(f"BaoStock 实际日历请求 {requests}：{start_date} 至 {end_date}", flush=True)
        frame = query(start_date, end_date)
        expected = (pd.Timestamp(end_date) - pd.Timestamp(start_date)).days + 1
        print(f"BaoStock 返回日期：{len(frame)} 个（预期 {expected} 个）", flush=True)
        return frame

    # Instrument only the real calendar query in this isolated process.
    baostock_client.query_trade_dates = report_query
    try:
        _, data_range = ensure_trading_calendar(
            RESEARCH_START, RESEARCH_END, calendar_path=calendar_path, **options,
        )
    finally:
        baostock_client.query_trade_dates = query
    if not requests:
        raise RuntimeError("未发出真实交易日历请求")

    raw = pd.read_csv(calendar_path, dtype=str, keep_default_na=False)
    dates = pd.DatetimeIndex(pd.to_datetime(raw["calendar_date"], format="%Y-%m-%d"))
    if not dates.is_unique or not dates.is_monotonic_increasing:
        raise ValueError("临时日历日期重复或排序异常")
    if not raw["is_trading_day"].isin(["0", "1"]).all():
        raise ValueError("临时日历存在非法的 is_trading_day 标记")
    if len(dates) != (dates[-1] - dates[0]).days + 1:
        raise ValueError("临时日历的自然日覆盖有缺口")

    checked_range = get_required_data_range(
        clean_trade_calendar(raw), RESEARCH_START, RESEARCH_END, **options,
    )
    if checked_range != data_range:
        raise ValueError("重新读取临时日历得到的行情区间与扩展结果不一致")

    print(f"更新后日历覆盖：{dates[0].date()} 至 {dates[-1].date()}（{len(dates)} 个自然日）", flush=True)
    print(f"更新后交易日数量：{raw['is_trading_day'].eq('1').sum()}", flush=True)
    print("校验通过：请求日期完整，标记为 0/1，合并日期连续、唯一且升序", flush=True)
    print(f"最终行情需求：{data_range['data_start_date']} 至 {data_range['data_end_date']}", flush=True)


def main():
    official_path = Path(config.CALENDAR_PATH)
    original_bytes = official_path.read_bytes()
    original_hash = hashlib.sha256(original_bytes).hexdigest()
    original = clean_trade_calendar(pd.read_csv(BytesIO(original_bytes), dtype=str, keep_default_na=False))
    print(f"研究区间：{RESEARCH_START} 至 {RESEARCH_END}", flush=True)
    print(f"原始日历覆盖：{original['date'].min().date()} 至 {original['date'].max().date()}", flush=True)
    print(f"正式日历原始 SHA-256：{original_hash}", flush=True)

    status = 1
    unchanged = False
    try:
        with TemporaryDirectory(prefix="validate-calendar-") as directory:
            temporary_calendar = Path(directory) / official_path.name
            temporary_calendar.write_bytes(original_bytes)
            # Bound the SDK's blocking I/O without modifying its transport.
            worker = get_context("spawn").Process(target=_validate_copy, args=(temporary_calendar,))
            worker.start()
            try:
                worker.join(TIMEOUT_SECONDS)
                if worker.is_alive():
                    print(f"验证失败：BaoStock 日历扩展在 {TIMEOUT_SECONDS} 秒内未完成", flush=True)
                else:
                    status = 0 if worker.exitcode == 0 else 1
            finally:
                if worker.is_alive():
                    worker.kill()
                    worker.join()
                worker.close()
    finally:
        final_hash = hashlib.sha256(official_path.read_bytes()).hexdigest()
        unchanged = final_hash == original_hash
        print(f"正式日历最终 SHA-256：{final_hash}", flush=True)
        print(f"正式日历 SHA-256 保持不变：{'是' if unchanged else '否'}", flush=True)
    return status if unchanged else 1


if __name__ == "__main__":
    raise SystemExit(main())
