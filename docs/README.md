# Quant Exploration

A-share quantitative research framework built with Python.

本项目以 BaoStock 沪深 A 股日线数据为基础，提供完整的量化研究工作流，包括数据构建、横截面因子评价、实验管理和分段组合回测。

项目采用模块化设计，将数据准备、因子研究和投资组合回测分离，既可以用于当前的因子实验，也可以作为后续复现量化研报、研究新因子和构建多因子策略的基础框架。

内置因子包括 20 个市场交易日动量 `momentum` 和筹码收益 `holding_ret`。实验可分别指定因子、收益标签和信号采样方式。默认使用五交易日收益标签和日采样，输出 Rank IC、分组收益、单调性和理论多空收益。组合回测单独配置，默认周频调仓，买入和卖出各 10 bp。

研究假设、已发布结果、研报对照和后续决策见[实验日志](../reports/experiment_log.md)。

---

# 1. 项目工作流

项目包含三条主要工作流：

1. Data Pipeline：获取行情数据，管理缓存，构建标准化日线面板。
2. Research Pipeline：组合 Factor、Target 和 Sampling，规划信号及收益端点，从本地面板取得数据并评价横截面预测能力。
3. Portfolio Backtest：根据因子构建投资组合，计算实际持有期收益和交易成本。

整体数据流如下：

```mermaid
flowchart LR
    B["BaoStock"] --> D["数据构建"]
    M["股票基本资料"] --> D
    K["交易日历"] <--> D
    C["日线缓存与覆盖索引"] <--> D

    D --> P["Daily Panel"]
    D --> U["股票下载清单"]

    P --> A["数据集审计"]
    U --> A

    P --> S["Screen"]
    K --> S

    S --> L["Lock"]
    L --> F["Finalize"]
    L --> T["Backtest"]

    P --> F
    P --> T
    K --> F
    K --> T
```

**重要原则：**

- 数据构建阶段负责联网下载、缓存和行情更新。
- 因子评价与组合回测直接读取本地 Parquet 和交易日历。
- Screen、Lock、Finalize 和 Backtest 使用统一的实验名称和锁定名单。
- Finalize 与 Backtest 是两个独立的工作流，分别评价因子预测能力和组合投资表现。

# 2. 环境安装

## 2.1 环境要求

- Python >= 3.10
- BaoStock
- Pandas
- NumPy
- PyArrow
- 项目其他依赖以 `pyproject.toml` 为准。

## 2.2 安装项目

在项目根目录执行：

```powershell
python -m pip install -e .
```

采用 editable install，安装后可以直接通过 `quant` 包名导入 `src/quant/` 中的模块。

例如：

```powershell
python -m quant.main --help
```

后续命令均默认从项目根目录执行。

# 3. 项目目录结构

```text
quant_exploration/
│
├── data/
│   ├── raw/
│   │   └── baostock/
│   │       ├── metadata/
│   │       │   ├── stock_basic.csv
│   │       │   └── trade_calendar.csv
│   │       │
│   │       └── daily/
│   │           └── .coverage/
│   │
│   ├── interim/
│   │   └── universe_manifest.csv
│   │
│   └── processed/
│       └── daily_panel.parquet
│
├── results/
│   ├── <experiment>/
│   │   ├── screen/
│   │   ├── finalize/
│   │   └── backtest/
│   │
│   └── data_audit/
│
├── scripts/
│   ├── download_metadata.py
│   ├── build_daily_panel.py
│   ├── audit_dataset.py
│   ├── audit_cache_integrity.py
│   ├── run_holding_ret_sensitivity.py
│   ├── run_holding_ret_threshold_sensitivity.py
│   └── validate_calendar_extension.py
│
├── src/
│   └── quant/
│       ├── config.py
│       ├── main.py
│       ├── experiment.py
│       │
│       ├── data/
│       ├── research/
│       └── portfolio/
│
├── tests/
│
├── pyproject.toml
└── docs/
    └── README.md
```

## 3.1 主要数据文件

| 路径 | 内容 |
|---|---|
| `data/raw/baostock/metadata/stock_basic.csv` | 股票基本资料 |
| `data/raw/baostock/metadata/trade_calendar.csv` | 市场交易日历 |
| `data/raw/baostock/daily/` | 原始单股日线缓存 |
| `data/raw/baostock/daily/.coverage/` | 分段行情缓存及 JSON 覆盖索引 |
| `data/processed/daily_panel.parquet` | 标准化日线面板 |
| `data/interim/universe_manifest.csv` | 正式构建使用的候选股票清单 |
| `results/<experiment>/` | 各实验的评价和回测结果 |
| `results/data_audit/` | 数据审计报告 |

## 3.2 两张重要的元数据表

**股票基本资料 `stock_basic.csv`**

包含证券代码、证券名称、上市日期、退市日期、证券类型和上市状态。

主要用于确定研究期间可能参与研究的股票集合。

**交易日历 `trade_calendar.csv`**

包含自然日期及 `is_trading_day` 标记。

用于确定市场交易日序列，计算因子回看区间、未来收益区间以及组合调仓和退出日期。

两者承担不同职责：

- 股票基本资料决定哪些股票可能属于研究对象。
- 交易日历决定研究使用哪些市场交易日。

# 4. 数据准备

数据构建由 `scripts/build_daily_panel.py` 统一管理。

## 4.1 初始化元数据

首次使用或缺少股票基本资料时执行：

```powershell
python scripts/download_metadata.py
```

该命令下载股票基本资料和交易日历，并保存到本地。

## 4.2 数据构建预检查

用与研究相同的因子、标签和采样检查数据。

```powershell
python scripts/build_daily_panel.py --dry-run --factors momentum --target forward_5d --sampling monthly
```

该模式离线运行，不写入文件。主要检查以下内容。

- 股票基本资料是否完整。
- 本地交易日历是否覆盖所需日期。
- 当前研究区间对应的候选股票数量。
- 每只股票的行情缓存覆盖情况。
- 尚未覆盖的日期区间。
- 预计需要产生的下载请求数量。
- 现有 Daily Panel 的日期和字段能否满足构建范围。

如果本地交易日历覆盖不足，会报告需要补充的日期范围。日历、面板和缓存的覆盖检查分别报告。

## 4.3 正式构建

执行：

```powershell
python scripts/build_daily_panel.py
```

正式构建包含以下步骤：

1. 清洗股票基本资料。
2. 根据研究区间筛选沪深 A 股候选股票。
3. 检查并按需扩展交易日历。
4. 根据行情缓存覆盖索引计算每只股票的缺失日期区间。
5. 下载缺失行情。
6. 合并已有缓存与新下载数据。
7. 清洗并校验行情。
8. 分批构建 Parquet。
9. 发布完整的 Daily Panel。
10. 保存本次构建的股票下载清单。

## 4.4 股票池筛选规则

当前研究股票池采用以下规则：

- `type == 1`：普通股票。
- 股票代码符合配置中的沪深 A 股代码前缀。
- 股票上市期间与研究区间存在交集。

对于股票 \(i\)，筛选条件为：

\[
IPO_i \leq ResearchEnd
\]

并且：

\[
OUT_i \text{ 为空}
\quad \text{或} \quad
OUT_i \geq ResearchStart
\]

上市日期和退市日期的边界均包含在内。

已退市股票可以参与历史研究。

这里需要区分：

**候选股票集合不等于每天实际参与因子计算的股票集合。**

每天的有效股票还取决于行情记录、因子计算条件和收益标签是否有效。

## 4.5 行情日期范围

行情下载区间不仅包含正式研究区间，还需要额外的历史和未来缓冲。

主要考虑：

- 因子计算需要历史行情。
- 未来收益标签需要未来行情。
- 组合回测需要实际执行日和退出日的行情。

数据构建根据所选因子的最大回看计算起点，根据 Target 在 Sampling 信号上的端点规划计算标签终点，再取标签终点与独立回测退出日中的较晚日期。`PANEL_LOOKBACK` 和 `PANEL_FORWARD_HORIZON` 可设定正式构建的最小缓冲，设为 `None` 时由所选方案自动推导。计划所需行情字段取自因子、标签与回测字段的并集。

研究阶段使用同一套端点规划在本地面板读取所需行情。Screen 只规划 Discovery 和 Validation，两个分段的标签退出日必须在本段内。Final Test 可由 `allow_future_buffer` 启用期后行情。自然形成的尾部不足、缺失的全市场行情日和股票级成交失败有独立的检查结果。

### 单次构建扩展历史覆盖

`--max-factor-lookback` 为本次构建设置历史覆盖下限，以市场交易日计。实际缓冲取它与所选因子、标签及 `PANEL_LOOKBACK` 要求中的最大值。省略该参数时使用原有配置。它只调整数据准备范围，因子公式、`CHIP_LOOKBACK`、研究分段、股票池和复权方式沿用原设置。

为 E004 准备 500 日窗口时，先执行离线预检。

```powershell
python scripts/build_daily_panel.py --dry-run --sampling monthly --target forward_5d --max-factor-lookback 500
```

预检按现有月末采样逻辑定位首个信号日，并倒数 500 个市场交易日（含信号日）报告因子窗口起点。面板仍为评价流水线在首个研究交易日前保留完整历史缓冲，构建起点可能更早。如果本地日历历史不足，预检会给出拟补日历区间。能够确定其余边界时，预检一并报告已知范围内的缓存缺口和预计请求数。此时退出码为 `2`，准确的历史起点由正式构建补齐并校验交易日历后确定。正式构建按每只股票的缓存覆盖请求缺失区间。

确认预检报告后，手动运行正式构建。

```powershell
python scripts/build_daily_panel.py --sampling monthly --target forward_5d --max-factor-lookback 500
```

上述命令用月末信号检查历史窗口，保留 `forward_5d` 所对应的构建尾端。E004 后续 Screen 仍使用 `monthly_open_to_open_return`，其 Discovery 和 Validation 的收益端点已在现有行情尾端以内。正式构建成功后，用[同一组参数审计面板](#101-数据集审计)。如果要续跑绑定旧面板或日历的实验，实验快照会检测输入文件变化。

## 4.6 缓存机制

项目使用本地行情缓存，避免重复下载。

缓存覆盖由 JSON 索引管理，按照股票代码、频率、复权方式和行情字段摘要区分。

当前支持：

- 读取已有的旧格式单股 CSV 缓存。
- 根据覆盖区间计算行情缺口。
- 只下载未覆盖的日期区间。
- 成功的空查询结果也会登记为已覆盖。
- 请求失败时不将失败区间登记为成功覆盖。

复权方式方面：

- 后复权和不复权行情允许拼接多个成功下载区间。
- 前复权使用单一快照。

需要强制刷新时：

```powershell
python scripts/build_daily_panel.py --dry-run --force-refresh
```

检查刷新计划后：

```powershell
python scripts/build_daily_panel.py --force-refresh
```

强制刷新会重新请求目标区间，并用新结果替换该区间内的旧数据，区间外缓存仍然保留。

## 4.7 数据发布与中断恢复

行情构建采用临时文件和正式文件分离的方式。

所有 Parquet 批次成功后，才替换正式面板。

因此：

- 下载中断时，已经成功登记的行情缓存可以在下次运行时复用。
- Parquet 构建失败时，不会提前替换上一次成功发布的正式面板。
- 股票下载清单在正式构建成功后保存。

# 5. 因子评价与实验管理

实验入口：

```text
src/quant/main.py
```

实验管理模块：

```text
src/quant/experiment.py
```

Screen 和 Lock 确定候选名单。锁定后可以独立运行 Finalize 和 Backtest。

```text
Screen → Lock → Finalize
              └→ Backtest
```

### Factor、Target 和 Sampling

| 组件 | 职责 | 内置选项 |
|---|---|---|
| Factor | 使用历史行情计算每只股票的值，输出 `date, code, factor` | `momentum`、`holding_ret` |
| Target | 根据信号日、市场日历与行情确定收益端点，输出 `date, code, target` | `forward_5d`、`monthly_open_to_open_return` |
| Sampling | 从市场日历选择进入横截面评价的信号日 | `daily` 选择每个交易日，`monthly` 选择每月最后一个交易日 |

两个内置因子都适用下面的兼容规则。

| Target | `daily` | `monthly` |
|---|---|---|
| `forward_5d` | 支持 | 支持 |
| `monthly_open_to_open_return` | 组合校验会拒绝 | 支持 |

`forward_5d` 使用信号后第一个市场交易日的开盘价和第五个市场交易日的收盘价。`monthly_open_to_open_return` 从月末信号的下一个交易日开盘持有到下一次月末信号后的开盘。买卖端点的日期、正常交易状态和价格均须有效。月末采样配五日标签时，持有端点依然由五交易日标签确定。

规划先按 Sampling 生成信号，再调用 Target 规划买入和退出日，校验分段与覆盖，按范围读取 Daily Panel。因子和标签通过 `date, code` 对齐。分组只使用当日因子，标签缺失的股票保留分组归属，有效标签进入组收益统计。

## 5.1 Screen：候选因子评价

以下命令分别创建三种独立的评价实验。

```powershell
python -m quant.main --experiment momentum_daily_v2 --mode evaluate --stage screen --factors momentum --target forward_5d --sampling daily
python -m quant.main --experiment momentum_monthly_5d_demo_v2 --mode evaluate --stage screen --factors momentum --target forward_5d --sampling monthly
python -m quant.main --experiment holding_ret_monthly_v2 --mode evaluate --stage screen --factors holding_ret --target monthly_open_to_open_return --sampling monthly
```

主要功能：

- 读取候选因子配置。
- 构造因子数据。
- 构造未来收益标签。
- 在 Discovery 和 Validation 两个分段评价候选因子。
- 生成因子评价报告和筛选提名。

输出包括：

```text
results/momentum_monthly_5d_demo_v2/screen/
├── factor_evaluation.csv
├── selection_report.csv
├── signals.csv
├── target_coverage.csv
├── monthly_rank_ic.csv
├── selected_factors.json
└── experiment_config.json
```

其中：

- `factor_evaluation.csv`：候选因子的评价结果。
- `selection_report.csv`：筛选规则及其检查结果。
- `signals.csv` 记录信号及收益端点、分段越界、市场行情缺口和尾部覆盖不足。
- `target_coverage.csv` 按分段和因子统计目标有效性，区分缺失个股行情、停牌状态和无效价格。
- `daily_rank_ic.csv` 或 `monthly_rank_ic.csv` 记录逐信号横截面 IC。分组和理论多空明细同样按采样方式命名。
- `selected_factors.json`：待确认的候选名单。
- `experiment_config.json`：实验配置快照。

Screen 阶段只使用 Discovery 和 Validation，不将 Final Test 作为因子筛选依据。

两个分段都会排除未来标签跨越当前分段边界的信号日期。

E007 使用标准 Screen 比较 250 日的 `holding_ret` 与零阈值 `holding_ret_adj`。两者已在同一配置下锁定并完成 Finalize。2025 年结果与同期对照见实验日志。[E007 实验日志](../reports/experiment_log.md#e007)

## 5.2 Lock：确认因子名单

Screen 完成后，需要人工确认入选因子。

后续阶段使用 Screen 相同的实验名、候选因子、标签和采样。`--select` 指定本次要锁定的候选因子。

```powershell
python -m quant.main --experiment momentum_monthly_5d_demo_v2 --mode evaluate --stage lock --factors momentum --target forward_5d --sampling monthly --select momentum
```

Lock 的作用是：

- 确认实际入选的因子。
- 将待确认名单从 `pending` 更新为 `locked`。
- 为后续 Finalize 和 Backtest 固定研究对象。

如果配置中没有筛选规则，需要通过 `--select` 显式指定因子。

如果配置了筛选规则，可以确认全部提名或其中的子集。

## 5.3 Finalize：正式因子评价

运行：

```powershell
python -m quant.main --experiment momentum_monthly_5d_demo_v2 --mode evaluate --stage finalize --factors momentum --target forward_5d --sampling monthly
```

Finalize 只评价 Lock 阶段确认的因子。

评价覆盖：

- Discovery
- Validation
- Final Test

主要指标包括：

- 每个采样信号日的 Rank IC。
- 分组收益。
- 分组收益单调性。
- 理论多空收益。
- 各分段汇总统计。

Finalize 用于检验已经锁定的因子在完整研究设计下的表现。

特别注意：

Final Test 是样本外检验区间。运行并查看其结果后，应将该区间视为已经使用过的样本外数据，不应反复根据测试结果调整因子。

## 5.4 Backtest：组合回测

运行：

```powershell
python -m quant.main --experiment momentum_monthly_5d_demo_v2 --mode backtest --factors momentum --target forward_5d --sampling monthly
```

Backtest 使用与 Finalize 相同的锁定名单，但独立构建投资组合。

命令中的 Factor、Target 和 Sampling 用于校验原实验快照。持有期收益直接使用因子和实际调仓计划，调仓频率及成本来自独立的 `backtest` 配置。

回测覆盖三个独立分段：

- Discovery
- Validation
- Final Test

每个分段独立建立组合和计算净值。

主要输出：

```text
results/momentum_monthly_5d_demo_v2/backtest/
├── experiment_config.json
├── selected_factors.json
└── momentum/
    ├── schedule.csv
    ├── portfolio.csv
    ├── stock_returns.csv
    ├── group_returns.csv
    ├── group_performance.csv
    └── long_short_returns.csv
```

## 5.5 E008 月频组合基准

```powershell
python scripts/run_holding_ret_monthly_backtest.py
```

入口从本地行情重算 E007 锁定的两个 250 日因子，复用其 58 / 22 / 11 个完整月度日程。原始因子多 G1、空 G10，零阈值调整因子多 G10、空 G1。两种策略都报告统一的 G10 − G1 供对照。每组仍是独立等权多头组合。多空收益为两腿各 100% 名义的毛价差减估算费用，无借券融资和多空期末清算。

E008 用全市场数据计算 E007 的市场状态，在生成组合目标前剔除 `sz.302132`。入场和退出只接受 `adjustflag=1` 的正常交易、有限正开盘价。无法取得合规端点时保留原目标及权重，按旧模型保留缺失收益。两端正常交易且标记为 1 的相邻行情也会检查 `preclose` 与上日收盘价的连续性，发现差异只记录。成本按单边 5、10、20 bp 估算，基准 10 bp，无风险利率为零。三个分段独立核算；2025 年为已观察样本。

结果存于 `results/holding_ret_backtest_monthly_v1/backtest/`。可用新 `--experiment` 命名，已有目录会被拒绝。

| 文件 | 内容 |
| --- | --- |
| `group_returns.csv` | G1–G10 按月毛／净收益及净值、目标和有效持仓数、权重换手、建仓调仓和清仓费用 |
| `monthly_portfolio_returns.csv` | 因子方向对应的两腿收益、理论多空价差与估算净收益、双腿换手和成本 |
| `monthly_holdings.csv` | 信号日的目标股票、组号和权重 |
| `performance_summary.csv` | 分段、组合、费用情景及毛／净绩效；存在缺失周期时完整指标留空 |
| `data_quality_summary.csv`、`invalid_holdings.csv`、`price_continuity.csv` | 覆盖数量、失败端点和持有期覆盖的价格衔接疑点 |
| `signals.csv`、`monthly_schedule.csv`、`experiment_config.json` | 信号与执行日程、排除原因、E007 锁定配置和输入摘要 |

## 5.6 E009 月频持仓结转回测

```powershell
python -m scripts.run_holding_ret_monthly_e009
```

默认结果路径为 `results/holding_ret_backtest_monthly_e009/backtest/`。可用 `--experiment NAME` 指定新的实验目录，程序会拒绝覆盖已有结果。运行时校验 E007 锁定身份及 E008 已发布的日程和目标组合。两套因子各按十个等权目标分组回测。Discovery、Validation 和 Final Test 各自从现金账户开始，分别覆盖 58、22、11 个计划持有月。2025 年已在此前实验中观察，继续标记为已观察样本。

- **成交与结转**　使用 Daily Panel 的 `open` 和 `close`，将其视为研究价格。开盘成交要求端点记录存在、交易状态为正常且开盘价有限并大于零。缺失记录、停牌和无效开盘价分别记录。买入失败的预算留在现金中。已有持仓卖不出时保留数量，使用本次开盘前最近一次可信估值，并记录价格日期、陈旧天数和市值。下一调仓日再按当时的目标和报价判断。期末实际可卖出的头寸完成清仓，其余列为残余持仓。
- **资金与费用**　每组独立维护现金和可分割研究份额，权益等于现金加持仓市值。调仓先卖出和减仓，再买入和增仓。现金不足时对可执行买单同比例缩减。以单边 5、10、20 bp 计费，基准为 10 bp，仅按实际净成交金额收费。各组净收益来自实际权益路径，毛收益在同一持仓路径上加回当期成交费用占期初权益的比例。全可成交且无费用的情形用于核对旧权重模型。
- **合成多空与行情限制**　原始因子 G1 多、G10 空，调整因子 G10 多、G1 空。两腿各按 100% 名义测算，策略毛收益为两组毛收益之差，净收益再减两腿的实际分组费用率。借券、保证金与融资费用在合成口径之外。E009 的报价资格采用交易状态和有效开盘价，沿用 E008 的持仓范围及样本排除；Daily Panel 中已有的价格口径与连续性局限仍会影响结果。

| 文件 | 内容 |
| --- | --- |
| `group_returns.csv` | 按因子、分段、成本和组别记录的月度毛／净收益、净值、成交、费用、现金比例和实际持仓敞口 |
| `monthly_portfolio_returns.csv` | 两套策略的月度合成多空收益和双腿费用 |
| `performance_summary.csv` | 各分组与合成多空的累计、年化收益、波动率、Sharpe、回撤与胜率 |
| `unfilled_orders.csv`、`stale_marks.csv`、`residual_holdings.csv` | 未成交原因、估值日期及陈旧市值、期末残余持仓 |
| `monthly_schedule.csv`、`experiment_config.json` | 执行日程、输入身份和模拟假设 |

# 6. 收益与评价指标

## 6.1 因子定义

当前示例为 20 日动量：

\[
Mom_{20,t}=
\frac{Close_t}{Close_{t-20}}-1
\]

其中 \(t-20\) 表示 20 个市场交易日前，而不是该股票自身向前数 20 条有效行情记录。

五日收益标签 `forward_5d` 使用下一个市场交易日的开盘价和第五个市场交易日的收盘价。

\[
R_{t,t+5}=
\frac{Close_{t+5}}{Open_{t+1}}-1
\]

月度标签 `monthly_open_to_open_return` 使用月末信号后的首个市场交易日开盘价和下一次月末信号后的首个市场交易日开盘价。它要求月末采样。

## 6.2 Rank IC

每个采样信号日单独计算股票横截面上的 Spearman 秩相关系数。

\[
RankIC_t=
Corr_{\text{Spearman}}
(F_{i,t},R_{i,t}^{future})
\]

它衡量因子对未来股票收益排序的预测能力。

汇总按 Sampling 定义计算。日采样保留原 ICIR 口径。月采样用样本标准差计算 ICIR 并乘以 `sqrt(12)` 年化，同时输出普通单样本均值 T 值与一阶自相关。自相关只配对相邻且均有有效 IC 的月份。IC 胜率是有效信号期中 IC 大于零的比例。月采样汇总中原名 `n_*_days` 的字段以月度信号期计数。

日采样的五日收益标签存在持有期重叠，相邻 IC 观测可能具有相关性。统计量保留既有定义，本项目未对重叠持有期作推断修正。

## 6.3 分组收益

每个采样信号日按因子值划分为默认十个等数量组。

- Group 1：因子值最低。
- Group 10：因子值最高。

组收益对有效标签等权平均。理论多空收益为最高组减最低组。

同时计算分组收益的单调性，用于观察因子值与未来收益之间是否存在稳定的排序关系。

注意：分组收益的 Spearman 相关系数基于十个组合，而 Rank IC 基于当天所有有效股票，两者不能混淆。

## 6.4 组合回测

当前支持周频和月频调仓。

调仓规则：

1. 每个周期最后一个市场交易日产生信号。
2. 下一个市场交易日开盘执行调仓。
3. 每个分组独立构建等权组合。
4. 持有至下一次计划执行日。
5. 计算开盘到开盘的持有期收益。

每组目标权重为：

\[
w_i=\frac{1}{N_g}
\]

其中 \(N_g\) 为当前分组的股票数量。

默认交易成本：

| 项目 | 默认值 |
|---|---:|
| 买入成本 | 10 bp |
| 卖出成本 | 10 bp |

成本计算包含：

- 初始建仓成本。
- 正常调仓成本。
- 期末清仓成本。

各组多头组合的净值采用逐期净收益复利计算。

理论多空收益则保留为逐期收益序列，不应将其直接等同于已经完整模拟融资融券、保证金和借券费用的真实多空账户收益。

## 6.5 市场筹码收益

`mkt_holding_ret` 是每个市场交易日的股票 `holding_ret` 加权均值。样本来自现有沪深 A 股面板，只有筹码收益有限且权重为有限正数的股票进入当日分子和分母。流通市值加权是本项目的研报复现假设。指标在当日成交数据齐备后可计算，由独立脚本发布。

权重按股票和交易日依次使用以下来源。`float_market_value`、`float_shares`、`unadjusted_close` 是可选的本地面板字段，BaoStock 的 `close` 只有在该条记录标为 `adjustflag=3` 时作为未复权收盘价使用。

1. 直接提供的流通市值。
2. 流通股本乘未复权收盘价。
3. `volume / (turn / 100)` 推算的流通股本乘未复权收盘价。
4. `amount / (turn / 100)` 作为代理，等于推算的流通股本乘**当日成交均价**。

BaoStock 的 `volume` 以股计，`amount` 以人民币元计，`turn` 是成交股数除以当日流通股数再乘 100 的百分数。第三、四种口径要求 `0 < turn <= 100`。成交均价代理在日内价格波动时可能与收盘市值不同，低换手率的舍入也会放大估计误差。缺失权重按当日缺失处理。 [BaoStock 字段说明](https://baostock.com/mainContent?file=DailyUpdates.md)

```powershell
python -m pip install -e '.[plots]'
python scripts/build_market_holding_ret.py --experiment market_chip_v1
```

脚本离线读取本地面板和日历，默认使用研究配置的观察区间，并读取 250 个市场交易日的因子历史。可以用 `--start-date`、`--end-date` 指定观察区间。产物写到 `results/<experiment>/market_state/`，同名已发布目录受覆盖保护。

| 产物 | 内容 |
|---|---|
| `mkt_holding_ret.csv` | 每个市场交易日的 `date, mkt_holding_ret` |
| `mkt_holding_ret_monthly.csv` | 真实月末交易日的当日值。月中结束不提前采样，缺失值原样保留 |
| `weight_coverage.csv` | 有效股票数和权重、各来源的贡献、缺失与异常权重、单股最大权重占比 |
| `summary.csv`、`mkt_holding_ret.png` | 均值、中位数、样本标准差、正值比例、有效期数，以及日频与月末序列图 |
| `experiment_config.json` | 输入、区间、权重口径和来源记录 |

`market_weight_coverage` 的分母是当天面板中**可观测**的全部正权重。它表示同时具有有效因子的股票覆盖了多少可观测权重。`weight_count_coverage` 表示权重可得的股票行比例，`factor_sample_coverage` 表示有效因子样本中有权重的股票比例。`max_weight_share` 和 `max_weight_to_median` 用于检查集中度和极端权重，统计不据此剔除股票。

## 6.6 筹码收益调整因子

`holding_ret_adj` 使用研报初始的零阈值口径。对股票 \(i\) 和交易日 \(t\)，因子为 `holding_ret[i,t] * sign(mkt_holding_ret[t])`。正市场状态保留原值，负状态反号，零状态使有效原值变为零。市场状态缺失时输出 `NaN`，原始因子缺失也继续保留。 [开源金工研报转载](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)

因子从同一份 Daily Panel 计算原始筹码收益，并复用市场权重与聚合函数。每日所有股票共用由当日行情得出的市场符号，因子接口仍为 `date, code, factor`，实验产物用 `holding_ret_adj` 标识该因子。市场指标的流通市值代理仍是本项目的复现假设。已保存的市场月频 CSV 用于诊断对照，计算因子时直接使用当日面板。

```powershell
python -m quant.main --experiment holding_ret_adj_monthly_demo --mode evaluate --stage screen --factors holding_ret holding_ret_adj --target monthly_open_to_open_return --sampling monthly
```

两个因子可在同一 Screen 比较。`monthly_rank_ic.csv` 按因子和信号月输出，`monthly_group_returns.csv` 和 `monthly_long_short_returns.csv` 分别记录十分组与理论多空。相同有效股票样本中，市场符号非零时，调整后 Rank IC 应等于原 Rank IC 乘以该月末的市场符号。项目的 IC 胜率为 `IC > 0` 的比例，理论多空为第 10 组减第 1 组。对照研报时应分别核对胜率和多空方向。

## 6.7 筹码回看窗口敏感性（E004）

实验入口从现有配置复制 `holding_ret` 和 `holding_ret_adj` 的因子定义，分别设置 20、40、60、120、250、500 个市场交易日的窗口，共 12 个候选因子。250 日版本保留原名，其余因子名附上窗口后缀，例如 `holding_ret_20` 和 `holding_ret_adj_20`。每个窗口用自己的原始因子和同一套流通市值代理权重计算当日市场状态。

先确认 [500 日历史覆盖](#单次构建扩展历史覆盖)。从项目根目录运行以下命令，使用尚未存在的实验名称。

```powershell
python scripts/run_holding_ret_sensitivity.py --experiment holding_ret_lookback_sensitivity_demo
```

入口以月末采样和 `monthly_open_to_open_return` 标签运行 Discovery、Validation 的 Screen。结果写入 `results/<experiment>/screen/`，同名目录会被拒绝。分段和合并指标分别见 `factor_evaluation.csv` 和 `combined_factor_evaluation.csv`，原始与调整因子的指标差异见 `paired_window_comparison.csv`。`monthly_market_state.csv` 记录各窗口的逐月市场状态，`monthly_ic_pair_check.csv` 记录 Rank IC 符号核对。

已发布实验的实际样本、配置和研究结论见 [E004 实验记录](../reports/experiment_log.md#e004)。

## 6.8 市场筹码收益切分阈值敏感性（E006）

该入口在本地面板上计算一次 250 日 `holding_ret`，由信号日的市场筹码收益决定原始因子方向。两组实验共用月末信号、`monthly_open_to_open_return` 标签、十分组与至少 30 只股票的要求。Screen 使用 Discovery 和 Validation 两段。

- **阈值网格**从 −6% 到 +2%，每次变动 1 个百分点。用 `sign(M − c)` 调整原始因子，恰等于阈值时，非缺失因子取零。
- **剔除半宽**以 −2% 为中心，从 0 到 10 个百分点。市场值落在闭区间 `[c − δ, c + δ]` 时，整个月退出 IC、分组和多空统计。市场状态缺失单独记录。

从项目根目录运行，选用尚未存在的实验名称。

```powershell
python scripts/run_holding_ret_threshold_sensitivity.py --experiment holding_ret_threshold_sensitivity_demo
```

结果发布到 `results/<experiment>/screen/`。`threshold_summary.csv` 和 `exclusion_band_summary.csv` 各自包含分段、合并指标及样本月数。对应前缀的月度 IC、市场状态、分组和多空明细分别保存，快照记录阈值、带宽和权重口径。正式实验设置和结论见 [E006 实验记录](../reports/experiment_log.md#e006)。

## 6.9 市场状态滞回（E010）

从项目根目录运行，使用尚未发布的实验名称。默认输出到 `results/holding_ret_hysteresis_e010/study/`，可用 `--experiment NAME` 指定新目录。

```powershell
python -m scripts.run_holding_ret_hysteresis_e010
```

固定测试 0.5%、1.0%、2.0% 三个滞回半宽。首次有效市场筹码收益以当月符号初始化，之后超过上界或低于下界时采用对应方向。闭区间内及缺失观测沿用已有状态。E010 按 E002 的完整 96 个月顺序更新状态，其中 91 个月与 E007 的有效持有期逐月核对。状态跨分段连续，Discovery、Validation 和 Final Test 的组合账户仍分别初始化。2025 年为已观察样本。

因子评价以 E007 已发布的原始 Rank IC 按当月状态变号，分组收益复用 E007 和 E006 已发布的精确结果。组合复用 E008/E009 对照持仓和 E009 账户，以单边 5、10、20 bp 计费，原始因子及零阈值对照直接读取 E009 已发布结果。2019-06-28、2019-10-31、2022-06-30 对涉及反转的候选用冻结等权十分组反置组号（`11 - group`），保留各组的股票及等权权重，组界可能与逐股因子反号后重新排序的精确分组不同。

`factor_evaluation.csv` 记录因子评价，`monthly_market_states.csv` 和 `state_diagnostics.csv` 记录状态、切换与持续期，`target_sources.csv` 标记组合目标来源及冻结组反置。组合结果见 `performance_summary.csv` 和 `cost_sensitivity.csv`，复核说明见 [E010 实验记录](../reports/experiment_log.md#e010)。

# 7. 回测输出文件说明

| 文件 | 主要内容 |
|---|---|
| `schedule.csv` | 每期信号日、执行日、下一次执行日 |
| `portfolio.csv` | 每期持仓股票、分组、目标权重和股票数量 |
| `stock_returns.csv` | 个股持有期收益、买卖端行情和交易状态 |
| `group_returns.csv` | 十个组合的毛收益、净收益、换手和成本 |
| `group_performance.csv` | 各分段、各分组的绩效汇总 |
| `long_short_returns.csv` | 理论多空组合的逐期收益及相关统计 |

文件规模可能较大。

通常建议：

- 先查看 `group_performance.csv`。
- 再查看 `group_returns.csv`。
- 然后查看 `long_short_returns.csv`。
- 只有发现异常时，再追踪 `schedule.csv`、`portfolio.csv` 和 `stock_returns.csv`。

不需要通过人工逐行阅读所有持仓记录来判断回测是否正确。

# 8. 配置管理

主要配置文件：

```text
src/quant/config.py
```

配置内容包括：

- 数据路径。
- BaoStock 行情字段。
- 频率与复权方式。
- 研究区间。
- 数据缓冲参数。
- 实验因子、收益标签与采样方式。
- Discovery、Validation、Final Test 分段。
- 因子筛选规则。
- 分组数量和最小股票数量。
- 调仓频率。
- 买卖成本。

更换研报或研究方向时，应首先检查：

```python
RESEARCH_START_DATE
RESEARCH_END_DATE

PANEL_LOOKBACK
PANEL_FORWARD_HORIZON
```

同时调整实验配置中的因子、标签、分段和回测参数。

如果研报的因子回看期限、收益期限或调仓周期不同，需要保证数据构建范围覆盖所有相关需求。

### 注册研究组件

- **新增 Factor**。在研究模块中实现 `function(daily_panel, trading_dates, **params)`，返回唯一的 `date, code, factor`。在 `config.load_experiment_config()` 的 `factor_registry` 中登记 `function`、`params`、市场交易日 `lookback` 和 `required_columns`。因子值须只依赖截至该信号日可得的行情。
- **新增 Target**。在 `quant.research.labels.TARGET_SPECS` 中登记 `function`、`endpoints`、`params`、`required_columns` 和 `required_sampling`，并声明历史 `lookback`、预取日历的 `calendar_buffer_days`、`entry_price`、`exit_price` 与 `endpoint_policy`。`endpoints(trading_dates, signal_dates, **params)` 返回每个信号的 `signal_date, execution_date, next_execution_date`。`function(daily_panel, signals, **params)` 在计划允许的端点上产生 `date, code, target`，可用 `target_status` 附上股票级原因。
- **新增 Sampling**。在 `quant.research.sampling.SAMPLING_SPECS` 中登记从完整交易日历选择候选日期的 `function`、`params`、`summarize_ic` 和 `extra_ic_metrics`。收益端点交给 Target，横截面统计沿用共用评价代码。

## 8.1 配置快照与实验复现

每个实验都会保存配置快照。

快照记录：

- 有效 `factor_specs`、`target_spec` 和 `sampling_spec`，各自含实现标识与参数。
- 评价分组、分段、筛选规则及独立的回测配置。
- 输入文件路径和文件属性。
- 相关源码摘要。
- 依赖版本。

同名实验继续执行时，会检查原有快照。旧目录保留，新配置结构下请创建新实验名。

如果输入文件或配置发生变化，程序会拒绝继续使用原实验。

已经发布的同名阶段也不会被直接覆盖。

因此：

- 不要为了重新测试而随意修改已经完成的实验。
- 修改研究设计后，建议创建新的实验名称。
- 不要反复使用 Final Test 来选择参数。

# 9. 模块职责

| 模块 | 主要职责 |
|---|---|
| `quant.config` | 路径、数据字段和实验配置 |
| `quant.main` | 实验命令入口和工作流调度 |
| `quant.experiment` | 实验快照、名单锁定和阶段发布 |
| `quant.data.baostock_client` | BaoStock API 封装 |
| `quant.data.cache` | 行情缓存和覆盖索引管理 |
| `quant.data.calendar` | 交易日历清洗、日期范围推导和日历扩展 |
| `quant.data.universe` | 股票基本资料清洗和 A 股筛选 |
| `quant.data.panel` | 日线面板标准化与质量检查 |
| `quant.data.pipeline` | 缓存预检、行情下载和 Parquet 构建 |
| `quant.research.factors` | 因子计算 |
| `quant.research.chip_distribution` | 筹码收益因子 |
| `quant.research.labels` | Target 注册、收益端点与股票标签 |
| `quant.research.monthly` | 月度开盘至开盘标签的端点规划 |
| `quant.research.sampling` | Sampling 注册与信号日选择 |
| `quant.research.planning` | 统一规划回看、收益端点、分段与覆盖需求 |
| `quant.research.grouping` | 横截面分组 |
| `quant.research.evaluation` | Rank IC、分组收益和理论多空评价 |
| `quant.research.pipeline` | 分段因子评价和筛选报告 |
| `quant.portfolio.schedule` | 调仓计划 |
| `quant.portfolio.construction` | 等权组合构建 |
| `quant.portfolio.returns` | 个股持有期收益计算 |
| `quant.portfolio.costs` | 交易成本计算 |
| `quant.portfolio.metrics` | 组合绩效指标 |
| `quant.portfolio.backtest` | 完整组合回测编排 |

整体设计遵循以下原则：

- `scripts/` 面向项目使用者，提供独立操作入口。
- `data/` 负责数据获取、缓存、清洗和构建。
- `research/` 负责因子与统计评价。
- `portfolio/` 负责组合构建、收益和成本。
- `experiment.py` 负责实验治理和可复现性。

数据层不依赖具体因子实现，研究层不负责行情下载，回测层不负责实验名单筛选。

# 10. 数据审计与测试

## 10.1 数据集审计

```powershell
python scripts/audit_dataset.py
```

如果构建时指定了 `--factors`、`--target`、`--sampling` 或 `--max-factor-lookback`，审计时传入相同的参数，以便按同一日期范围核对面板。例如，完成上述 500 日扩展后执行以下命令。

```powershell
python scripts/audit_dataset.py --sampling monthly --target forward_5d --max-factor-lookback 500
```

用于检查：

- Daily Panel 是否完整。
- 股票下载清单与配置是否匹配。
- 日期和股票代码主键是否唯一。
- 行情字段及状态标记是否正常。
- 数据覆盖范围是否符合要求。

## 10.2 历史缓存审计

离线查看审计计划：

```powershell
python scripts/audit_cache_integrity.py --plan --sample-size 8 --seed 42
```

联网抽查固定历史区间：

```powershell
python scripts/audit_cache_integrity.py --sample-size 8 --seed 42
```

默认比较后复权日线的：

```text
2017-12-04 至 2026-01-12
```

审计报告分别记录：

- 请求失败。
- 股票日期键差异。
- 字段变化。
- 重复记录。

## 10.3 交易日历扩展验证

```powershell
python scripts/validate_calendar_extension.py
```

该脚本使用正式日历的副本验证历史日期扩展，不直接修改正式日历。

运行结束时会检查正式日历文件的 SHA-256，确认其未被意外修改。

## 10.4 单元测试

运行全部测试：

```powershell
python -m unittest discover -s tests -v
```

检查 Git 补丁格式：

```powershell
git diff --check
```

建议在重要代码修改后运行相关测试，提交前运行完整测试。

每次修改代码都在同一轮更新本 README，同步记录受影响的配置、命令、输入输出或运行流程。

# 11. 推荐使用流程

第一次使用项目：

```powershell
python -m pip install -e .

python scripts/download_metadata.py

python scripts/build_daily_panel.py --dry-run

python scripts/build_daily_panel.py

python scripts/audit_dataset.py
```

完成数据准备后，创建新实验：

```powershell
python -m quant.main --experiment paper_daily_v2 --mode evaluate --stage screen --factors momentum --target forward_5d --sampling daily
```

查看 Screen 结果，人工确认入选因子：

```powershell
python -m quant.main --experiment paper_daily_v2 --mode evaluate --stage lock --factors momentum --target forward_5d --sampling daily --select momentum
```

执行正式评价：

```powershell
python -m quant.main --experiment paper_daily_v2 --mode evaluate --stage finalize --factors momentum --target forward_5d --sampling daily
```

最后执行组合回测：

```powershell
python -m quant.main --experiment paper_daily_v2 --mode backtest --factors momentum --target forward_5d --sampling daily
```

整个过程遵循：

**数据准备 → 数据审计 → Screen → Lock → Finalize → Backtest**

# 12. 当前已知研究边界

本项目目前定位为个人量化研究和研报复现框架，不是完整的实盘交易系统。

需要特别注意以下限制：

1. **停牌处理**：当前回测对买入、卖出端点无法正常交易的个股采用较严格的无效处理方式，可能导致整个等权组合期收益缺失，并进一步影响后续净值和绩效统计。尚未完整模拟停牌后持仓冻结、延期卖出及跨期持仓管理。
2. **交易执行**：当前以行情开盘价计算持有期收益，尚未完整模拟订单簿冲击、盘口滑点和实际成交量约束。
3. **交易成本**：当前使用固定买卖成本率，尚未完整模拟融资融券费用、借券约束和动态交易成本。
4. **涨跌停约束**：不能将当前回测结果直接视为已经完整模拟涨跌停下的实际成交。
5. **历史股票池**：候选股票集合依赖本地股票基本资料对已退市证券的覆盖情况，正式研究前需要进行数据审计。
6. **样本外管理**：Final Test 一旦运行并查看结果，就应视为已经使用过的样本外数据。

因此，当前框架的主要用途是：

- 因子研究与横截面统计评价。
- 量化研报的研究流程复现。
- 分组组合及基础策略回测。
- 研究假设和因子有效性的实验验证。

涉及具体研报时，应优先遵循研报公开的股票池、因子定义、交易过滤、收益计算和回测规则。对于研报没有披露的细节，需要明确记录自己的实现假设，而不是将其当作研报原始方法。

---

# 13. 后续扩展方向

项目的设计目标是支持后续研究，而不是只服务于 20 日动量实验。

未来可以根据实际研究需求逐步扩展：

- 新增不同类型的横截面因子。
- 复现公开量化研报。
- 支持多因子合成与因子正交化。
- 扩展不同调仓频率和持有周期。
- 增加更精细的交易约束和成本模型。
- 接入其他行情数据源。
- 增加更丰富的统计检验和稳健性分析。

扩展时优先复用已有模块，避免为每一个新因子重新搭建一套研究流程。

**项目的核心目标不是不断增加工程复杂度，而是建立一套可复用、可验证、可复现的量化研究工具。**
