# 筹码收益因子实验日志

## 0. 项目研究概览

本项目用 BaoStock 沪深 A 股日线数据复现开源证券《筹码结构视角下的动量反转融合》的核心研究逻辑。研究从三个问题展开。个股筹码浮盈能否预测未来横截面收益？市场整体赚钱效应能否判断动量和反转方向？考虑交易费用和无法成交后，两种固定方向的组合分别表现如何？[研报作者公开稿](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)

扩展后的 Daily Panel 覆盖 **2015-12-16 至 2026-01-12**，包括回看预热和部分期后退出行情。主线使用 250 个市场交易日（含信号日）的筹码收益，月末最后一个交易日采样，收益从该信号后的首个交易日开盘到下一月末信号后的首个交易日开盘。各月分十分组，Rank IC 要求至少 30 只有效股票。因子评价的**理论多空为 G10 − G1**，分组对有效标签等权，未扣费用。IC 胜率为有效月份 IC 大于零的比例，月频 ICIR 为平均 IC 除以样本标准差，再乘以 `sqrt(12)`。[E004 月度日程](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_schedule.csv) · [E007 配置快照](../results/holding_ret_adj_oos_2025_v1/finalize/experiment_config.json)

| 样本段 | 信号所属区间 | 有效持有月 | 用途 |
| --- | --- | ---: | --- |
| Discovery | 2018-01-01 至 2022-12-31 | 58 | 发现阶段，退出端点须在本段内 |
| Validation | 2023-01-01 至 2024-12-31 | 22 | 分段验证，退出端点须在本段内 |
| Final Test | 2025-01-01 至 2025-12-31 | 11 | 冻结定义后的期外评价，按快照允许期后退出 |

Screen 使用前两段，Lock 固定因子名单与配置，Finalize 按锁定定义评价最终分段。2025 年已由 E005/E007 观察，E009 继续将其记为已观察样本。三个回测分段各自从现金开始。[E007 信号日历及排除原因](../results/holding_ret_adj_oos_2025_v1/finalize/signals.csv) · [E009 回测日程](../results/holding_ret_backtest_monthly_e009/backtest/monthly_schedule.csv)

- **因子证据**　E003 的零阈值调整在 Discovery 和 Validation 共 80 个月将平均 Rank IC 从 **−4.69% 提高到 +6.78%**。E007 的 2025 年调整后平均 IC 为 **−0.10%**，Screen 中的正 IC 未延续。
- **组合证据**　E008 暴露了少量个股缺失收益中断整组净值的问题。E009 引入实际仓位和现金后完成三个独立分段。10 bp 下，调整策略在三个分段的累计合成净收益为 **+187.73%、+72.22%、+14.23%**。解释结果时应同时考虑 2025 年只有 11 期、空头为合成口径，以及期末仍有残仓和长期陈旧估值。

**研究顺序**　[原始基准 E001](#e001) 和 [市场状态 E002](#e002) → [方向调整 E003](#e003) → [窗口 E004](#e004)、[基准复核 E005](#e005)、[阈值 E006](#e006) → [期外检验 E007](#e007) → [严格基准 E008](#e008) 和 [账户回测 E009](#e009)。[数据审计目录](../results/data_audit/)

<a id="e003"></a>

## 1. E003 · 基础因子与零阈值验证

**实验与状态**　`holding_ret_adj_monthly_20261204`，2026-12-04。Screen 已发布，名单为 `pending`。[配置快照](../results/holding_ret_adj_monthly_20261204/screen/experiment_config.json) · [名单状态](../results/holding_ret_adj_monthly_20261204/screen/selected_factors.json)

`holding_ret` 衡量当前成交均价相对留存筹码加权成本的收益。E003 沿用 [E002](#e002) 的市场权重代理，让 `holding_ret_adj = holding_ret × sign(mkt_holding_ret)`。市场筹码收益为正时保留排序，负时反转，零时有效因子取零，市场状态缺失时调整因子缺失。两个因子共用样本和收益标签。

| 分段 | 因子 | 有效月 | 平均 Rank IC | 年化 ICIR | IC 胜率 | 月均理论多空 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Discovery | 原始 | 58 | −5.41% | −1.265 | 43.10% | −0.95% |
| Discovery | 调整 | 58 | +6.57% | 1.588 | 62.07% | +2.30% |
| Validation | 原始 | 22 | −2.81% | −0.685 | 45.45% | −0.83% |
| Validation | 调整 | 22 | +7.34% | 2.046 | 68.18% | +2.88% |
| 合并 | 原始 | 80 | −4.69% | −1.113 | 43.75% | −0.91% |
| 合并 | 调整 | 80 | +6.78% | 1.707 | 63.75% | +2.46% |

合并统计直接基于 80 个逐月观测。52 个负市场状态月的 Rank IC 反号，28 个正状态月保持不变。两个分段均改善。研报表 1 的原始／调整平均 IC 为 −4.55%／+6.67%，可作方向参考。项目与研报的样本期、市场权重、原始因子胜率及多空腿口径仍需区分。研究决策是保留零阈值作为比较基准，先检验回看窗口敏感性。[分段指标](../results/holding_ret_adj_monthly_20261204/screen/factor_evaluation.csv) · [逐月 IC](../results/holding_ret_adj_monthly_20261204/screen/monthly_rank_ic.csv) · [逐月理论多空](../results/holding_ret_adj_monthly_20261204/screen/monthly_long_short_returns.csv) · [逐月十分组](../results/holding_ret_adj_monthly_20261204/screen/monthly_group_returns.csv) · [研报表 1](https://n.sinaimg.cn/spider20250418/452/w1080h172/20250418/cbd6-d3578774a64ec43163b8d01abe7d3480.png)

<a id="e004"></a>

## 2. E004 · 回看窗口敏感性

**实验与状态**　`holding_ret_lookback_sensitivity_v1`，2026-12-05。六个窗口共用 58 个 Discovery 月和 22 个 Validation 月，各窗口独立估计市场状态并使用零阈值。250 日沿用原有因子名，其他窗口用相应日数后缀。仅 Screen，名单为 `pending`。[配置快照](../results/holding_ret_lookback_sensitivity_v1/screen/experiment_config.json) · [名单状态](../results/holding_ret_lookback_sensitivity_v1/screen/selected_factors.json)

箭头为原始 → 调整。月均有效股票数按因子与标签同时有效的股票统计，同窗口两因子样本一致。

| 窗口（日） | D 平均 IC | V 平均 IC | 合并平均 IC | 合并年化 ICIR | 合并 IC 胜率 | 合并月均理论多空 | 月均有效股数 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | −2.04% → +1.63% | −2.71% → −1.55% | −2.22% → +0.75% | −0.640 → 0.214 | 38.75% → 57.50% | −0.98% → +0.77% | 4,098 |
| 40 | −4.15% → +2.41% | −2.37% → −1.29% | −3.66% → +1.39% | −0.940 → 0.346 | 45.00% → 52.50% | −1.12% → +0.71% | 4,076 |
| 60 | −4.58% → +5.41% | −2.24% → +0.09% | −3.93% → +3.94% | −0.986 → 0.989 | 45.00% → 61.25% | −1.06% → +1.49% | 4,054 |
| 120 | −5.41% → +5.14% | −2.39% → +6.39% | −4.58% → +5.49% | −1.090 → 1.336 | 41.25% → 61.25% | −1.05% → +2.04% | 3,985 |
| 250 | −5.41% → +6.57% | −2.81% → +7.34% | −4.69% → +6.78% | −1.113 → 1.707 | 43.75% → 63.75% | −0.91% → +2.46% | 3,825 |
| 500 | −5.82% → +5.01% | −2.69% → +6.02% | −4.96% → +5.29% | −1.183 → 1.272 | 40.00% → 61.25% | −0.98% → +1.71% | 3,499 |

250 日调整版在六个候选窗口中合并平均 IC、ICIR、IC 胜率和月均理论多空最高，平均 IC 分别高于 120 日和 500 日 **1.29、1.49 个百分点**。三者在两段均有正 IC，20 和 40 日调整版在 Validation 仍为负，60 日在该段接近零。窗口越长，月均有效股票越少，比较同时包含样本构成差异。480 个窗口与月份配对均通过 IC 符号关系核对。保留 250 日作为历史对照，E004 未根据最高 ICIR 锁定新参数。[分段指标](../results/holding_ret_lookback_sensitivity_v1/screen/factor_evaluation.csv) · [合并指标](../results/holding_ret_lookback_sensitivity_v1/screen/combined_factor_evaluation.csv) · [市场状态汇总](../results/holding_ret_lookback_sensitivity_v1/screen/market_state_summary.csv) · [逐月配对和有效股票数](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_ic_pair_check.csv) · [研报表 3](https://n.sinaimg.cn/spider20250418/570/w1080h290/20250418/c459-234994cf47e227e32893b397ccfd9356.png)

<a id="e005"></a>

## 3. E005/E006 · 基准复核与阈值敏感性

### E005 · 原始因子基准

`holding_ret_monthly_v2_check` 在 Factor、Target、Sampling 解耦后复核 E001。250 日原始因子的 58／22 个月 Screen 指标与 E001 历史记录一致，同期逐月结果与 E003、E004 的 250 日基准一致。E005 独立锁定原始因子并完成 Finalize，2025 年 11 个月平均 IC 为 **−5.20%**、年化 ICIR **−1.855**、IC 胜率 **27.27%**、月均理论多空 **+0.25%**。现存快照未写入具体执行时间。后续将 2025 年原始因子表现记作已观察证据。[E005 Screen](../results/holding_ret_monthly_v2_check/screen/factor_evaluation.csv) · [Screen 快照](../results/holding_ret_monthly_v2_check/screen/experiment_config.json) · [锁定名单](../results/holding_ret_monthly_v2_check/screen/selected_factors.json) · [E005 Finalize](../results/holding_ret_monthly_v2_check/finalize/factor_evaluation.csv)

<a id="e006"></a>

### E006 · 市场状态切分阈值

`holding_ret_threshold_sensitivity_v1`，2026-12-05。固定 250 日窗口，阈值从 −6% 至 +2%，每次变动 1 个百分点。以 `sign(M − c)` 调整因子，同一阈值的 D/V 日程保持 58／22 月。仅 Screen，名单为 `pending`。[配置快照](../results/holding_ret_threshold_sensitivity_v1/screen/experiment_config.json) · [名单状态](../results/holding_ret_threshold_sensitivity_v1/screen/selected_factors.json)

| 阈值 | 合并平均 IC | 年化 ICIR | IC 胜率 | 月均理论多空 | 动量月／有效月 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| −2% | +4.35% | 1.024 | 57.50% | +1.89% | 41/80 |
| 0% | +6.78% | 1.707 | 63.75% | +2.46% | 28/80 |
| +1% | +6.81% | 1.716 | 65.00% | +2.41% | 25/80 |

+1% 的合并 IC 只比 0% 高 **0.029 个百分点**，ICIR 高 **0.009**，月均理论多空低 **0.046 个百分点**，Validation 指标相同。项目的 −2% 结果弱于零阈值。阈值测试保留零阈值基准，未依据 IC 或 ICIR 的单项峰值更换阈值。[完整阈值网格](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_summary.csv) · [逐月 IC](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_monthly_ic.csv) · [研报表 7](https://n.sinaimg.cn/spider20250418/669/w1080h389/20250418/e504-3013e50a17b050313c32b54888f726a7.png)

剔除实验以 **−2%** 为中心，剔除距离阈值不超过半宽的月份。零半宽对应 −2% 基准。表中 D/V 为 Discovery/Validation。

| 半宽（百分点） | D 有效月 | V 有效月 | 合并有效月 | 合并剔除月 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 58 | 22 | 80 | 0 |
| 1 | 51 | 20 | 71 | 9 |
| 2 | 40 | 14 | 54 | 26 |
| 3 | 36 | 11 | 47 | 33 |
| 4 | 31 | 7 | 38 | 42 |
| 5 | 27 | 3 | 30 | 50 |
| 6 | 19 | 3 | 22 | 58 |
| 7 | 17 | 3 | 20 | 60 |
| 8 | 14 | 3 | 17 | 63 |
| 9 | 11 | 2 | 13 | 67 |
| 10 | 8 | 1 | 9 | 71 |

半宽扩大时合并 ICIR 大体上升但有回落，Validation 的改善缺乏一致性。半宽 9 个百分点时 Validation 只剩 2 个月，平均 IC 为 −5.12%。半宽 10 个百分点时合并只剩 9 个月，Validation 仅余 1 个月，ICIR 无法估计。同一保留月的因子方向和结果与零半宽版本相同。因此，变化主要反映月份构成，未据此锁定剔除规则。[剔除区间汇总](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_summary.csv) · [逐月剔除状态](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_market_state.csv) · [研报表 8](https://n.sinaimg.cn/spider20250418/770/w1080h490/20250418/6e9a-194e8055d21bf067d8aeb61797d1b6be.png)

<a id="e007"></a>

## 4. E007 · 2025 年期外检验

**Screen 与锁定**　`holding_ret_adj_oos_2025_v1` 的 Screen 在 2018–2024 年复核两个因子，与 E003、E004 250 日及 E005/E006 对应基准匹配。2026-12-06 锁定并发布 Finalize。研究对象是 250 日、**零阈值调整因子**，原始因子一同锁定作同期对照。[Screen 汇总](../results/holding_ret_adj_oos_2025_v1/screen/factor_evaluation.csv) · [锁定名单](../results/holding_ret_adj_oos_2025_v1/finalize/selected_factors.json) · [Finalize 配置](../results/holding_ret_adj_oos_2025_v1/finalize/experiment_config.json)

**Finalize**　2025 年有 11 个有效持有月，11 月信号于 2026-01-05 退出。12 月信号缺完整退出端点，状态为 `calendar_tail`。月度 IC 和有效股票数可在配对文件追溯，两个因子共用 53,598 个有效股票–信号日键。

| 因子 | 有效月 | 平均 Rank IC | 年化 ICIR | IC 胜率 | 月均理论多空 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 原始 | 11 | −5.20% | −1.855 | 27.27% | +0.25% |
| 调整 | 11 | −0.10% | −0.032 | 27.27% | +1.36% |

调整因子在 Discovery 和 Validation 的平均 IC 分别为 +6.57% 和 +7.34%，到 2025 年降至 **−0.10%**，明显衰减。相较同期原始因子，调整平均 IC 高 5.09 个百分点、理论多空高 1.11 个百分点，正 IC 月份比例相同。11 个月中市场状态 7 正、4 负，逐月 IC 的符号调整关系可复核。样本较短，预测表现仅作描述性比较。2025 年的账户回测另见 E008/E009。[Finalize 指标](../results/holding_ret_adj_oos_2025_v1/finalize/factor_evaluation.csv) · [配对明细](../results/holding_ret_adj_oos_2025_v1/finalize/paired_comparison/paired_monthly.csv) · [信号与排除原因](../results/holding_ret_adj_oos_2025_v1/finalize/signals.csv)

**+1% 事后对照**　2026-12-07，在已观察同一批 11 个月后另行检查 +1%。平均 IC **+1.37%**、年化 ICIR **0.429**、IC 胜率 **36.36%**、月均理论多空 **+1.19%**。唯一翻转的日期为 2025-11-28，市场筹码收益为 +0.826%。与零阈值相比，平均 IC 高 1.47 个百分点、理论多空低 0.17 个百分点。该对照保存在独立 `posthoc` 目录，E007 锁定定义仍为零阈值。[事后汇总](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/factor_evaluation.csv) · [逐月差异](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/paired_monthly.csv) · [事后配置来源](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/provenance.json)

<a id="e008"></a>

## 5. E008 · 初版组合回测与缺失诊断

`holding_ret_backtest_monthly_v1`，2026-12-09。按锁定因子构建月频等权十分组，使用相同调仓日程和固定多空方向。组合层沿用 `sz.302132` 的排除决定。两个价格端点均需正常交易、有效开盘价及 `adjustflag=1`。基准在组合收益计算中保留目标权重，未设置实际持仓和现金结转。[配置快照](../results/holding_ret_backtest_monthly_v1/backtest/experiment_config.json)

每个因子有 **360,858 个目标股票月**，其中 **1,371 个收益缺失（0.380%）**。两因子的缺失股票月键相同。按端点分类如下，两端同时无效的有 80 个股票月。

| 端点首要原因，每因子 | 入场端 | 退出端 |
| --- | ---: | ---: |
| 停牌或非正常交易（本次均为 `tradestatus=0`） | 285 | 1,020 |
| 行情记录缺失 | 0 | 107 |
| 复权标记异常触发过滤 | 21 | 18 |
| 无效端点合计 | 306 | 1,145 |

1 个复权标记异常的退出端点同时停牌，上表按首要原因为停牌计数。行情缺失和复权异常表示报价资格有问题，实际可成交性无法由这两个标签确定。[缺失明细](../results/holding_ret_backtest_monthly_v1/backtest/invalid_holdings.csv) · [数据质量汇总](../results/holding_ret_backtest_monthly_v1/backtest/data_quality_summary.csv)

| 分段 | 每因子缺失股票月 | 有效净收益组月（原始／调整） | 有效净值组月（原始／调整） | 每因子多空有效月（毛／净） |
| --- | ---: | ---: | ---: | ---: |
| Discovery | 1,011 | 104 / 97 | 0 / 0 | 6 / 1 |
| Validation | 206 | 87 / 85 | 14 / 14 | 6 / 2 |
| Final Test | 154 | 12 / 13 | 3 / 5 | 1 / 1 |

理论分组可以对有效标签取均值。实际持仓一旦建立，缺退出价格就会影响组合估值、后续的资金和持仓权重。E008 中任一成分收益缺失使整组当期收益缺失，净值从首个缺失期起中断。三档费用下全部 **396 行绩效**均为 `incomplete_returns`。这个失败基准记录了为何需要维护现金、实际仓位和历史估值。价格连续性审计另有记录，其中至少 1% 的差异 21 个、至少 20% 的差异 2 个，未按跳幅调整结果。[逐月分组与净值](../results/holding_ret_backtest_monthly_v1/backtest/group_returns.csv) · [逐月合成多空](../results/holding_ret_backtest_monthly_v1/backtest/monthly_portfolio_returns.csv) · [绩效状态](../results/holding_ret_backtest_monthly_v1/backtest/performance_summary.csv) · [价格连续性诊断](../results/holding_ret_backtest_monthly_v1/backtest/price_continuity.csv)

<a id="e009"></a>

## 6. E009 · 月频账户回测

### 6.1 组合与账户口径

`holding_ret_backtest_monthly_e009` 已完成。E009 复用 E007 锁定因子与 E008 的日程、等权组别、**721,716 条目标持仓**及 `sz.302132` 排除。月末产生信号，次一市场交易日开盘调仓。三个分段各自从现金独立初始化。

- **方向与资金**　原始因子多 G1、空 G10，调整因子多 G10、空 G1。两腿各按 100% 名义、分别用本腿期初权益核算。合成毛收益为多头组毛收益减空头组毛收益，合成净收益再扣两腿各自的费用率。空头腿以分组收益合成，未建立融券、保证金或融资账户。
- **持仓与现金**　每组权益为现金加实际持仓市值。调仓先执行可成交卖单，再按可用资金买入。买入失败留现金，资金不足时可执行买单同比例缩减。卖出失败保留仓位，下次调仓重试。估值使用当次开盘前最近正常交易的有效收盘价。停牌、缺行和无效开盘分别记录。
- **交易费用**　单边 5、10、20 bp，10 bp 为基准。按实际成交额收取费用，包含首次建仓、正常调仓和期末实际清仓。期末不可卖仓位继续按历史报价计入权益。E009 使用面板的 `open`、`close`，取消 E008 的 `adjustflag=1` 过滤，因此相对 E008 同时改变了账户处理和报价资格。

[配置、输入身份和方法快照](../results/holding_ret_backtest_monthly_e009/backtest/experiment_config.json) · [冻结的月度日程](../results/holding_ret_backtest_monthly_e009/backtest/monthly_schedule.csv) · [E008 目标持仓](../results/holding_ret_backtest_monthly_v1/backtest/monthly_holdings.csv)

### 6.2 净绩效和成本敏感性

**10 bp 合成多空净绩效。** 月胜率为净收益为正的月份占比，Sharpe 使用零无风险利率。各段单独复利。

| 因子 | 分段 | 持有月 | 累计净收益 | 年化净收益 | 年化波动 | Sharpe | 最大回撤 | 月胜率 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原始 | Discovery | 58 | +35.41% | +6.47% | 18.23% | 0.433 | −45.12% | 50.00% |
| 原始 | Validation | 22 | +6.59% | +3.54% | 17.39% | 0.284 | −15.20% | 59.09% |
| 原始 | Final Test | 11 | −8.33% | −9.05% | 13.19% | −0.656 | −14.94% | 36.36% |
| 调整 | Discovery | 58 | +187.73% | +24.44% | 17.12% | 1.371 | −15.08% | 62.07% |
| 调整 | Validation | 22 | +72.22% | +34.52% | 14.94% | 2.080 | −9.25% | 77.27% |
| 调整 | Final Test | 11 | +14.23% | +15.62% | 12.06% | 1.265 | −5.30% | 63.64% |

**单边成本敏感性。** 每格为累计净收益 / 年化净收益。

| 因子 | 分段 | 5 bp | 10 bp | 20 bp |
| --- | --- | ---: | ---: | ---: |
| 原始 | Discovery | +43.69% / +7.79% | +35.41% / +6.47% | +20.26% / +3.89% |
| 原始 | Validation | +9.12% / +4.87% | +6.59% / +3.54% | +1.72% / +0.94% |
| 原始 | Final Test | −7.00% / −7.62% | −8.33% / −9.05% | −10.92% / −11.85% |
| 调整 | Discovery | +209.37% / +26.32% | +187.73% / +24.44% | +148.90% / +20.76% |
| 调整 | Validation | +76.90% / +36.50% | +72.22% / +34.52% | +63.23% / +30.64% |
| 调整 | Final Test | +16.08% / +17.66% | +14.23% / +15.62% | +10.62% / +11.64% |

提高费率在六个策略分段中均降低净收益。调整策略在三段、三档费率下均高于原始策略，2025 年原始策略三档均为负。成本情景分别模拟，费用也影响现金约束下的实际成交量。2025 年只有 11 期，年化值应结合累计收益和回撤解读。[绩效汇总，筛选 `synthetic_long_short`、`net`](../results/holding_ret_backtest_monthly_e009/backtest/performance_summary.csv) · [逐月策略收益与净值](../results/holding_ret_backtest_monthly_e009/backtest/monthly_portfolio_returns.csv) · [净值图](../results/holding_ret_backtest_monthly_e009/figures/equity_curve_10bp.svg) · [回撤图](../results/holding_ret_backtest_monthly_e009/figures/drawdown_curve_10bp.svg)

### 6.3 换手、成交和估值风险

单组月度双边换手为 **（实际买入额 + 实际卖出额）÷ 该组期初权益**，含建仓与期末实际清仓。两腿平均以两腿比率的算术平均计，两腿之和对应各 100% 名义资金的合计成交活动，全部分组平均则涵盖两个因子的全部十分组。

| 分段 | 两腿平均（原始／调整） | 两腿之和（原始／调整） | 全部分组平均 |
| --- | ---: | ---: | ---: |
| Discovery | 102.28% / 125.52% | 204.57% / 251.04% | 154.71% |
| Validation | 106.37% / 122.43% | 212.75% / 244.85% | 156.48% |
| Final Test | 129.45% / 146.43% | 258.89% / 292.87% | 166.53% |

10 bp 下全组月末现金均值在 D/V/Final Test 依次为 **1.783%、4.559%、9.081%**，去除各段最后清仓月后为 **0.090%、0.046%、0.044%**。有 666,572 条现金不足的买单记录，其中包含部分成交，另有 545 条停牌买单记录。下表金额为**归一化模拟账户单位**（每组初始权益 1），汇总全部分组。未成交金额为保存的计划金额减成交金额，失败卖单按历史估值，跨月重试可重复出现。

| 分段 | 累计实际买入 | 累计实际卖出 | 累计未成交买单 | 累计未成交卖单 |
| --- | ---: | ---: | ---: | ---: |
| Discovery | 890.62 | 897.06 | 19.12 | 16.77 |
| Validation | 323.55 | 325.01 | 2.92 | 2.23 |
| Final Test | 214.27 | 221.94 | 1.59 | 1.21 |

**10 bp 陈旧估值与期末残仓。** 陈旧占比为陈旧市值/组权益，组月均值纳入无陈旧估值的组月。分段残仓比例为各组残仓市值之和除以该段各组期末权益之和。持仓行数纳入两个因子的分组记录，股票数按代码去重。

| 分段 | 停牌／缺报价结转组股月 | 陈旧占比均值／最大 | 最长自然日 | 残仓行／股票数 | 分段残仓占权益 | 单账户最高 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Discovery | 2,774 / 3,170 | 1.493% / 11.800% | 1,604 | 144 / 72 | 1.624% | 11.328% |
| Validation | 286 / 972 | 0.568% / 6.873% | 664 | 80 / 40 | 0.668% | 5.245% |
| Final Test | 256 / 188 | 0.445% / 2.411% | 334 | 48 / 24 | 0.557% | 2.017% |

三档均记录到有效估值，`n_unvalued=0`。这包括仍以历史价格估值的持仓，Discovery 最长陈旧 **1,604 个自然日**，10 bp 最大单账户期末残仓占权益 **11.33%**。本实验不模拟这些仓位的实际兑现价格。现有价格序列的历史复权和衔接异常也未在本轮修复。以上限制影响对净值、回撤及实际可交易性的解释。[组月收益、换手、现金和权益](../results/holding_ret_backtest_monthly_e009/backtest/group_returns.csv) · [未成交明细](../results/holding_ret_backtest_monthly_e009/backtest/unfilled_orders.csv) · [陈旧估值](../results/holding_ret_backtest_monthly_e009/backtest/stale_marks.csv) · [期末残仓](../results/holding_ret_backtest_monthly_e009/backtest/residual_holdings.csv)

## 7. 前置实验档案

<a id="e001"></a>

### E001 · 原始筹码收益基准

- **实验名称和日期**　`holding_ret_monthly_20261203`，2026-12-03。
- **研究动机和假设**　用存量筹码的估计成本构造个股价格锚。检验浮盈较高的股票在下月是否相对走弱，以及反转关系能否跨两个研究分段重现。
- **实验设计**　Factor 为 `holding_ret`，回看 250 个市场交易日（含信号日）。Target 为 `monthly_open_to_open_return`，Sampling 为 `monthly`，十分组。配置区间见样本分段，实际有效信号为 Discovery 2018-01 至 2022-10、Validation 2023-01 至 2024-10。
- **关键口径**　用 `amount / volume` 作为新增成交筹码成本。历史筹码按后续交易日的换手率逐日衰减，当前成交均价相对留存筹码加权成本的收益为因子值。停牌日无新增筹码，不衰减存量；缺失行情窗口失效。

**项目 Screen 结果**（历史记录，数值已与现存复核产物交叉核对）。

| 指标 | Discovery | Validation |
| --- | ---: | ---: |
| 有效月份 | 58 | 22 |
| 平均 Rank IC | −5.41% | −2.81% |
| 年化 ICIR | −1.265 | −0.685 |
| 月均理论多空（G10 − G1） | −0.95% | −0.83% |

- **研报对照和发现**　研报表 1 的原始因子平均 IC 为 −4.55%，与本项目两段的反转方向一致。项目高减低收益为负，研报列出的月均多空为 +1.02%，表面符号相反。研报正文同样描述高筹码收益股票未来表现较弱，收益对照仍需核对多空腿方向和样本口径。[研报正文 §2.2](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml) · [研报表 1](https://n.sinaimg.cn/spider20250418/452/w1080h172/20250418/cbd6-d3578774a64ec43163b8d01abe7d3480.png)
- **局限和后续决策**　两个分段的负均值支持反转基准，Validation 的负相关更弱。平均值无法解释逐月方向变化。保留原始因子作对照，用 E002、E003 检验市场状态能否解释排序方向切换。
- **状态和结果路径**　历史记录为 Screen，当时的名单状态为 `pending`。原路径 `results/holding_ret_monthly_20261203/` 在当前工作区缺失，原快照、后续状态和目录去向待确认。现存独立证据见 [E005](#e005) 的 [IC 汇总](../results/holding_ret_monthly_v2_check/screen/rank_ic_summary.csv)、[多空汇总](../results/holding_ret_monthly_v2_check/screen/long_short_summary.csv)，以及 [E003](#e003) Screen 中的原始因子行。各运行的阶段状态独立记录。

<a id="e002"></a>

### E002 · 市场筹码收益

- **实验名称和日期**　`mkt_holding_ret_20261203`，2026-12-03。
- **研究动机和假设**　以全市场个股筹码收益的加权均值刻画整体赚钱效应。采用流通市值加权属于本项目的复现假设，研报公开稿只说明采用加权均值，具体权重待确认。[研报正文 §2.2](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)
- **实验设计**　聚合 250 日 `holding_ret`，无收益 Target。观察频率为每个市场交易日，另取真实月末交易日观察值。历史预热从 2016-12-23 起，正式序列为 2018-01-02 至 2025-12-31。该序列用于描述市场状态，未按研究分段计算预测统计。
- **关键口径**　当日分子和分母都只包含因子有限且权重为有限正数的个股。快照记录实际使用的股票日中，2,159 条以 `volume / (turn / 100) × 未复权收盘价` 估计流通市值，7,758,038 条用 `amount / (turn / 100)` 回退估计。后者用成交均价对推算的流通股本定价。直接流通市值和直接流通股本两类来源均为零。[权重快照](../results/mkt_holding_ret_20261203/market_state/experiment_config.json) · [BaoStock 字段说明](https://baostock.com/mainContent?file=DailyUpdates.md)
- **项目结果**　1,942 个交易日均有效，日均值 −1.38%，中位数 −0.94%，样本标准差 5.83%，日频正值比例 41.45%。96 个有效月末中，38 个正值（39.58%）、58 个负值（60.42%），零值为 0。[日频摘要](../results/mkt_holding_ret_20261203/market_state/summary.csv) · [月末序列](../results/mkt_holding_ret_20261203/market_state/mkt_holding_ret_monthly.csv)
- **研报对照和发现**　项目月末负值占多数，但正值比例比研报披露的 18.8% 高 20.78 个百分点。项目对照使用月频的 39.58%。[研报正文 §2.2](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)
- **局限和后续决策**　成交均价代理与未复权收盘市值可能不同，低换手率的舍入误差可能放大权重。覆盖率以面板中可观测正权重为分母。先固定该代理做零阈值试验，市场状态比例差异保留为待解释问题。
- **状态和结果路径**　市场序列已发布。[结果目录](../results/mkt_holding_ret_20261203/market_state/) · [日频序列](../results/mkt_holding_ret_20261203/market_state/mkt_holding_ret.csv) · [权重覆盖与集中度](../results/mkt_holding_ret_20261203/market_state/weight_coverage.csv)

## 8. 当前状态与记录规则

- **已完成**　E009 已发布两因子、三分段、三档费率的组合回测。E008 作为缺失传播的历史基准保留，原「推进调整因子的 Backtest」待办已完成。
- **仍待确认**　E001 原始目录、原快照及具体执行记录缺失。E002 市场权重、与研报市场状态比例的差异，以及研报原始因子的胜率与多空腿口径仍无进一步核验。E005 的确切执行时刻未写入快照。E009 产物提供归一化模拟金额和历史估值，无法确认人民币实盘成交额、融券与融资成本或残仓的实际回收额。
- **维护**　保留失败实验和当时的研究决策，修订数字时附来源与字段，区分项目实测、外部参考和实现假设。按发布产物分别标注 Screen、Lock、Finalize 和 Backtest 状态。新配置另存新实验，已观察样本继续如实标记。

<a id="e010"></a>

## 9. E010 · 市场状态滞回

**研究问题。** 市场筹码收益在零附近反复变号时，保留上期方向能否减少切换和交易，并改善预测与组合表现？固定 250 日窗口，对照原始因子和 E009 零阈值。市场收益存为小数，只测试半宽 0.005、0.010、0.020。首次有效值取当月符号。此后 \(M_t>h\) 转为 +1，\(M_t<-h\) 转为 −1，闭区间内保持原状态。观测缺失时结转已初始化状态，调整因子为当月 `holding_ret × S_t`。[配置快照](../results/holding_ret_hysteresis_e010/study/experiment_config.json) · [运行日志](../results/holding_ret_hysteresis_e010/study/run.log)

### 9.1 状态诊断

连续更新 E002 的 **96 个自然月**，91 个有效评价月的市场值与 E007 逐月一致。状态跨分段延续。2024 年 12 月虽然没有纳入持有收益，市场观测仍参与状态更新，三个半宽随后都在 2025 年 1 月的 −0.449% 市场状态下保持 +1。96 个月均无缺失。

| 规则 | 切换次数 | 平均持续月数 | 带内保持月 | 与零阈值不同的有效月 |
| --- | ---: | ---: | ---: | ---: |
| 零阈值 | 24 | 3.84 | 0 | 0 |
| 0.5% | 18 | 5.05 | 9 | 6 |
| 1.0% | 14 | 6.40 | 16 | 7 |
| 2.0% | 12 | 7.38 | 30 | 12 |

带内保持只表示市场方向未更新。每月因子排序和组合成分仍会变化。[逐月状态](../results/holding_ret_hysteresis_e010/study/monthly_market_states.csv) · [分段诊断](../results/holding_ret_hysteresis_e010/study/state_diagnostics.csv) · [切换日期](../results/holding_ret_hysteresis_e010/study/state_switches.csv)

### 9.2 因子评价

复用 E007 逐月原始 IC，以当月状态决定符号。理论十分组取相同样本的正序或反序产物。E007 当月缺少反序组时，从 E006 的 +2% 静态阈值产物读取同日严格反序分组。原始筹码收益未重算。理论多空为 G10 − G1，不扣费用。

| 规则 | Discovery 平均 IC / ICIR | Validation 平均 IC / ICIR | 2025 平均 IC / ICIR |
| --- | ---: | ---: | ---: |
| 原始 | −5.41% / −1.265 | −2.81% / −0.685 | −5.20% / −1.855 |
| 零阈值 | +6.57% / 1.588 | +7.34% / 2.046 | −0.10% / −0.032 |
| 0.5% | +7.06% / 1.736 | +7.01% / 1.925 | −3.84% / −1.284 |
| 1.0% | +6.32% / 1.516 | +7.01% / 1.925 | −2.96% / −0.960 |
| 2.0% | +5.66% / 1.331 | +7.01% / 1.925 | −5.20% / −1.855 |

0.5% 在 Discovery 的平均 IC、ICIR 和理论多空最高。Validation 三档实际方向相同，IC 与 ICIR 均低于零阈值。2025 年为已观察样本，三档的平均 IC 都低于零阈值。E006 的静态公式为 `holding_ret × sign(M_t − c)`。筛查中静态 +1% 的合并 IC 和 ICIR 最高（+6.81%、1.716），静态 0% 的月均理论多空最高（+2.46%）。两者只作历史参考。[因子汇总](../results/holding_ret_hysteresis_e010/study/factor_evaluation.csv) · [逐月 IC](../results/holding_ret_hysteresis_e010/study/monthly_rank_ic.csv) · [十分组](../results/holding_ret_hysteresis_e010/study/monthly_group_returns.csv) · [逐月理论多空](../results/holding_ret_hysteresis_e010/study/monthly_long_short_returns.csv) · [E006 静态参考](../results/holding_ret_hysteresis_e010/study/static_threshold_reference.csv)

### 9.3 组合与成本

复用 E009 的月频日程、独立账户、停牌结转、实际成交计费和两腿各 100% 名义的合成多空。三个阶段仍为 58／22／11 个持有月。原始策略多 G1、空 G10，零阈值与滞回策略多 G10、空 G1。两个基准的组合结果直接取自 E009。

**组合近似。** 2019-06-28、2019-10-31、2022-06-30 的已有逐股产物缺少严格反序所需的组内排名，影响 6 个候选因子月。组合端反置这几月的冻结等权组号并保留成分，严格重分组在对应日期的 G1 各会多 1 只股票。近似会影响相应账户的后续路径，因子层的精确结果不受影响。[持仓来源及组别边界](../results/holding_ret_hysteresis_e010/study/target_sources.csv)

**10 bp 净绩效。** 净收益为两腿毛收益之差减两腿费用率。月均换手按每腿实际买卖总额除以本腿期初权益，再平均两腿。费用列为两腿月均费用率之和。

| 规则 | 分段 | 累计净收益 | 年化净收益 | 年化波动 | Sharpe | 最大回撤 | 月胜率 | 两腿平均换手 | 两腿费用（bp） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原始 | Discovery | +35.41% | +6.47% | 18.23% | 0.433 | −45.12% | 50.00% | 102.28% | 20.46 |
| 原始 | Validation | +6.59% | +3.54% | 17.39% | 0.284 | −15.20% | 59.09% | 106.37% | 21.27 |
| 原始 | Final Test | −8.33% | −9.05% | 13.19% | −0.656 | −14.94% | 36.36% | 129.45% | 25.89 |
| 零阈值 | Discovery | +187.73% | +24.44% | 17.12% | 1.371 | −15.08% | 62.07% | 125.52% | 25.10 |
| 零阈值 | Validation | +72.22% | +34.52% | 14.94% | 2.080 | −9.25% | 77.27% | 122.43% | 24.49 |
| 零阈值 | Final Test | +14.23% | +15.62% | 12.06% | 1.265 | −5.30% | 63.64% | 146.43% | 29.29 |
| 0.5% | Discovery | +205.76% | +26.02% | 16.89% | 1.463 | −15.26% | 60.34% | 119.44% | 23.89 |
| 0.5% | Validation | +72.21% | +34.51% | 14.97% | 2.076 | −9.24% | 77.27% | 122.85% | 24.57 |
| 0.5% | Final Test | +1.47% | +1.61% | 13.10% | 0.182 | −11.03% | 54.55% | 141.16% | 28.23 |
| 1.0% | Discovery | +185.87% | +24.27% | 17.16% | 1.360 | −14.02% | 60.34% | 112.79% | 22.56 |
| 1.0% | Validation | +72.21% | +34.51% | 14.97% | 2.076 | −9.24% | 77.27% | 122.85% | 24.57 |
| 1.0% | Final Test | +6.44% | +7.04% | 12.77% | 0.593 | −7.64% | 63.64% | 141.69% | 28.34 |
| 2.0% | Discovery | +179.32% | +23.68% | 17.31% | 1.322 | −16.38% | 62.07% | 113.19% | 22.64 |
| 2.0% | Validation | +72.21% | +34.51% | 14.97% | 2.076 | −9.24% | 77.27% | 122.85% | 24.57 |
| 2.0% | Final Test | +1.53% | +1.67% | 13.10% | 0.186 | −8.56% | 63.64% | 129.45% | 25.89 |

**三档费率累计净收益。** 每格按 5 / 10 / 20 bp 排列。

| 规则 | Discovery | Validation | Final Test |
| --- | ---: | ---: | ---: |
| 原始 | +43.69% / +35.41% / +20.26% | +9.12% / +6.59% / +1.72% | −7.00% / −8.33% / −10.92% |
| 零阈值 | +209.37% / +187.73% / +148.90% | +76.90% / +72.22% / +63.23% | +16.08% / +14.23% / +10.62% |
| 0.5% | +227.59% / +205.76% / +166.38% | +76.91% / +72.21% / +63.18% | +3.06% / +1.47% / −1.63% |
| 1.0% | +205.10% / +185.87% / +150.97% | +76.91% / +72.21% / +63.18% | +8.10% / +6.44% / +3.18% |
| 2.0% | +198.18% / +179.32% / +145.12% | +76.91% / +72.21% / +63.18% | +2.98% / +1.53% / −1.32% |

Discovery 的 0.5% 相比零阈值，平均 IC 高 0.49 个百分点、累计净收益高 18.03 个百分点、Sharpe 从 1.371 升至 1.463、换手低 6.08 个百分点，最大回撤略加深。1.0% 的 Discovery 换手最低、最大回撤最浅，累计净收益和 Sharpe 略低于零阈值。Validation 的三档净收益几乎持平，换手反而高约 0.42 个百分点。2025 年三档净收益和 Sharpe 都低于零阈值，最大回撤也更深。新分组账户均可估值，陈旧价格和残仓照常披露。[分组账户收益](../results/holding_ret_hysteresis_e010/study/group_returns.csv) · [月度合成多空](../results/holding_ret_hysteresis_e010/study/monthly_portfolio_returns.csv) · [绩效汇总](../results/holding_ret_hysteresis_e010/study/performance_summary.csv) · [费用与换手](../results/holding_ret_hysteresis_e010/study/cost_sensitivity.csv) · [未成交汇总](../results/holding_ret_hysteresis_e010/study/unfilled_summary_e010.csv) · [陈旧估值](../results/holding_ret_hysteresis_e010/study/stale_marks_e010.csv) · [期末残仓](../results/holding_ret_hysteresis_e010/study/residual_holdings_e010.csv)

**研究决定。** 0.5% 是 Discovery 内综合表现最强的滞回候选，优势未在 Validation 延续，也受到少量冻结篮子反置近似的影响。切换减少带来更长的状态持续期，跨分段换手与风险收益改善缺乏一致证据。保留 E010 作为敏感性对照，继续以零阈值为基准。已观察的 2025 年结果仅作描述。
