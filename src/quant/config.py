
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
FORWARD_HORIZON = 5

# 沪深 A 股
A_SHARE_CODE_PREFIXES = (
    "sh.6",
    "sz.0",
    "sz.30",
)

DEFAULT_EXPERIMENT_NAME = "momentum_v1"


def load_experiment_config():
    """Return the current experiment definition and its callable specifications."""
    from .research.chip_distribution import compute_holding_ret
    from .research.factors import compute_momentum
    from .research.labels import compute_forward_return

    return {
        "panel_path": PANEL_PATH,
        "calendar_path": CALENDAR_PATH,
        "factor_specs": {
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
                "required_columns": ["volume", "amount", "turn", "tradestatus", "isST"],
            },
        },
        "target_spec": {
            "name": "forward_return",
            "function": compute_forward_return,
            "params": {"horizon": FORWARD_HORIZON},
            "horizon": FORWARD_HORIZON,
            "required_columns": ["open", "close", "tradestatus"],
        },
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

