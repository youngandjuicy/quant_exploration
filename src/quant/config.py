
from pathlib import Path


# ==================================================
# 1. 项目路径
# ==================================================

# config.py 位于 src/quant/ 下
# parents[2] 指向项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DATA_INTERIM_DIR = PROJECT_ROOT / "data" / "interim"
DATA_PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
PANEL_PATH = DATA_PROCESSED_DIR / "daily_panel.parquet"
CALENDAR_PATH = DATA_RAW_DIR / "baostock" / "metadata" / "trade_calendar.csv"
RESULTS_ROOT = PROJECT_ROOT / "results"


# ==================================================
# 2. BaoStock 日线数据配置
# ==================================================

DAILY_FIELDS = (
    "date,code,open,high,low,close,preclose,"
    "volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
)

DAILY_FREQUENCY = "d"

# 1：后复权
DAILY_ADJUST_FLAG = "1"

# None resolves panel buffers from the configured factors, target and backtest.
# Explicit values remain available for standalone range calculations.
PANEL_LOOKBACK = None
PANEL_FORWARD_HORIZON = None

# ==================================================
# 3. 正式研究配置
# ==================================================

# 研究区间
RESEARCH_START_DATE = "2018-01-01"
RESEARCH_END_DATE = "2025-12-31"

# 数据集划分
DISCOVERY_START_DATE = "2018-01-01"
DISCOVERY_END_DATE = "2022-12-31"

VALIDATION_START_DATE = "2023-01-01"
VALIDATION_END_DATE = "2024-12-31"

TEST_START_DATE = "2025-01-01"
TEST_END_DATE = "2025-12-31"

# 因子参数
MOMENTUM_WINDOW = 20
CHIP_LOOKBACK = 250

# 沪深 A 股
A_SHARE_CODE_PREFIXES = (
    "sh.6",
    "sz.0",
    "sz.30",
)

DEFAULT_TARGET = "forward_5d"
DEFAULT_SAMPLING = "daily"


def load_experiment_config(*, factors=None, target=None, sampling=None):
    """Resolve the selected factors, target and sampling independently."""
    from .research.chip_distribution import compute_holding_ret, compute_holding_ret_adj
    from .research.factors import compute_momentum
    from .research.labels import TARGET_SPECS
    from .research.sampling import SAMPLING_SPECS

    chip_columns = ["volume", "amount", "turn", "tradestatus", "isST"]
    factor_registry = {
        "momentum": {
            "function": compute_momentum,
            "params": {"window": MOMENTUM_WINDOW},
            "lookback": MOMENTUM_WINDOW,
            "required_columns": ["close", "tradestatus", "isST"],
        },
        "holding_ret": {
            "function": compute_holding_ret,
            "params": {"window": CHIP_LOOKBACK},
            "lookback": CHIP_LOOKBACK,
            "required_columns": chip_columns,
        },
        "holding_ret_adj": {
            "function": compute_holding_ret_adj,
            "params": {"window": CHIP_LOOKBACK},
            "lookback": CHIP_LOOKBACK,
            "required_columns": [*chip_columns, "close", "adjustflag"],
        },
    }
    names = list(factor_registry if factors is None else factors)
    if not names or len(set(names)) != len(names) or not set(names).issubset(factor_registry):
        raise ValueError(f"Choose unique configured factors: {', '.join(factor_registry)}")

    target_name = DEFAULT_TARGET if target is None else target
    sampling_name = DEFAULT_SAMPLING if sampling is None else sampling
    if target_name not in TARGET_SPECS:
        raise ValueError(f"Unknown target: {target_name!r}. Choose from {', '.join(TARGET_SPECS)}.")
    if sampling_name not in SAMPLING_SPECS:
        raise ValueError(f"Unknown sampling: {sampling_name!r}. Choose from {', '.join(SAMPLING_SPECS)}.")
    target_spec = TARGET_SPECS[target_name]
    sampling_spec = SAMPLING_SPECS[sampling_name]
    required_sampling = target_spec["required_sampling"]
    if required_sampling is not None and sampling_name != required_sampling:
        raise ValueError(f"Target {target_name!r} requires sampling {required_sampling!r}, got {sampling_name!r}.")

    return {
        "panel_path": PANEL_PATH,
        "calendar_path": CALENDAR_PATH,
        "factor_specs": {name: factor_registry[name] for name in names},
        "target_spec": {**target_spec, "params": target_spec["params"].copy()},
        "sampling_spec": {**sampling_spec, "params": sampling_spec["params"].copy()},
        "splits": (
            ("Discovery", DISCOVERY_START_DATE, DISCOVERY_END_DATE, False),
            ("Validation", VALIDATION_START_DATE, VALIDATION_END_DATE, False),
            ("Final_Test", TEST_START_DATE, TEST_END_DATE, True),
        ),
        "n_groups": 10,
        "min_stocks": 30,
        # An empty list requires an explicit manual selection. Rules, when set,
        # use split, metric, op and threshold and all must pass.
        "selection_rules": [],
        "backtest": {
            "frequency": "weekly",
            "buy_cost_bps": 10,
            "sell_cost_bps": 10,
            "annual_risk_free_rate": 0.0,
        },
    }

