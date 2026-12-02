# Quant Exploration

A-share quantitative research framework built with Python.

本项目以 BaoStock 沪深 A 股日线数据为基础，提供完整的量化研究工作流，包括数据构建、横截面因子评价、实验管理和分段组合回测。

项目采用模块化设计，将数据准备、因子研究和投资组合回测分离，既可以用于当前的因子实验，也可以作为后续复现量化研报、研究新因子和构建多因子策略的基础框架。

当前内置实验以 **20 个市场交易日动量因子** 为示例：

- 因子：过去 20 个市场交易日的价格动量。
- 评价标签：未来 5 个市场交易日的收益。
- 因子评价：Rank IC、分组收益、单调性和理论多空收益。
- 组合回测：支持周频和月频调仓，默认采用周频。
- 交易成本：默认买入和卖出各 10 bp。

> 注意：20 日动量是当前框架的示例因子，不代表项目只能研究动量因子。更换因子和研究配置时，应尽量复用现有数据、评价和回测模块。

---

# 1. 项目工作流

项目包含三条主要工作流：

1. Data Pipeline：获取行情数据，管理缓存，构建标准化日线面板。
2. Research Pipeline：构造因子和收益标签，评价因子的横截面预测能力。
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

执行：

```powershell
python scripts/build_daily_panel.py --dry-run
```

该模式不执行行情下载，主要检查：

- 股票基本资料是否完整。
- 本地交易日历是否覆盖所需日期。
- 当前研究区间对应的候选股票数量。
- 每只股票的行情缓存覆盖情况。
- 尚未覆盖的日期区间。
- 预计需要产生的下载请求数量。

如果本地交易日历覆盖不足，会报告需要补充的日期范围。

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

`PANEL_LOOKBACK` 和 `PANEL_FORWARD_HORIZON` 为 `None` 时，数据构建会根据实验配置推导最大行情缓冲需求。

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

项目采用四阶段工作流：

```text
Screen → Lock → Finalize → Backtest
```

## 5.1 Screen：候选因子评价

运行：

```powershell
python -m quant.main --experiment paper_v1 --mode evaluate --stage screen
```

主要功能：

- 读取候选因子配置。
- 构造因子数据。
- 构造未来收益标签。
- 在 Discovery 和 Validation 两个分段评价候选因子。
- 生成因子评价报告和筛选提名。

输出包括：

```text
results/paper_v1/screen/
├── factor_evaluation.csv
├── selection_report.csv
├── selected_factors.json
└── experiment_config.json
```

其中：

- `factor_evaluation.csv`：候选因子的评价结果。
- `selection_report.csv`：筛选规则及其检查结果。
- `selected_factors.json`：待确认的候选名单。
- `experiment_config.json`：实验配置快照。

Screen 阶段只使用 Discovery 和 Validation，不将 Final Test 作为因子筛选依据。

两个分段都会排除未来标签跨越当前分段边界的信号日期。

## 5.2 Lock：确认因子名单

Screen 完成后，需要人工确认入选因子。

例如：

```powershell
python -m quant.main --experiment paper_v1 --mode evaluate --stage lock --select momentum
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
python -m quant.main --experiment paper_v1 --mode evaluate --stage finalize
```

Finalize 只评价 Lock 阶段确认的因子。

评价覆盖：

- Discovery
- Validation
- Final Test

主要指标包括：

- 每日 Rank IC。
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
python -m quant.main --experiment paper_v1 --mode backtest
```

Backtest 使用与 Finalize 相同的锁定名单，但独立构建投资组合。

它不依赖前瞻收益标签，而是直接使用因子和实际调仓计划计算持有期收益。

回测覆盖三个独立分段：

- Discovery
- Validation
- Final Test

每个分段独立建立组合和计算净值。

主要输出：

```text
results/paper_v1/backtest/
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

# 6. 收益与评价指标

## 6.1 因子定义

当前示例为 20 日动量：

\[
Mom_{20,t}=
\frac{Close_t}{Close_{t-20}}-1
\]

其中 \(t-20\) 表示 20 个市场交易日前，而不是该股票自身向前数 20 条有效行情记录。

未来收益标签：

\[
R_{t,t+5}=
\frac{Close_{t+5}}{Open_{t+1}}-1
\]

表示信号日之后的下一个交易日开盘买入，在第五个市场交易日收盘时计算收益。

因子评价使用市场交易日精确定位端点。

## 6.2 Rank IC

每个交易日单独计算股票横截面上的 Spearman 秩相关系数：

\[
RankIC_t=
Corr_{\text{Spearman}}
(F_{i,t},R_{i,t}^{future})
\]

它衡量因子对未来股票收益排序的预测能力。

每日 Rank IC 再用于计算各分段的统计指标。

## 6.3 分组收益

每个交易日根据因子值将股票分为十个等数量组。

- Group 1：因子值最低。
- Group 10：因子值最高。

分组收益基于未来收益标签计算。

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
- 实验因子与收益标签。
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

## 8.1 配置快照与实验复现

每个实验都会保存配置快照。

快照记录：

- 有效实验参数。
- 输入文件路径和文件属性。
- 相关源码摘要。
- 依赖版本。

同名实验继续执行时，会检查原有快照。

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
| `quant.research.labels` | 前瞻收益标签计算 |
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
python -m quant.main --experiment paper_v1 --mode evaluate --stage screen
```

查看 Screen 结果，人工确认入选因子：

```powershell
python -m quant.main --experiment paper_v1 --mode evaluate --stage lock --select momentum
```

执行正式评价：

```powershell
python -m quant.main --experiment paper_v1 --mode evaluate --stage finalize
```

最后执行组合回测：

```powershell
python -m quant.main --experiment paper_v1 --mode backtest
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