# 实验日志

## 1. 研究概览

当前目标是用 BaoStock 沪深 A 股日线数据复现开源证券《筹码结构视角下的动量反转融合》。研究依次检验原始筹码收益的横截面预测能力、构建市场筹码收益代理、用市场状态调整个股因子方向。原始因子已有月频基准和一次框架迁移复核，零阈值调整因子、六窗口敏感性与阈值切分敏感性均已完成 Screen。[研报作者公开稿](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)

**通用评价口径。** E001、E003、E005 使用月末最后一个市场交易日采样，标签从信号后的首个交易日开盘持有到下个月末信号后的首个交易日开盘。买卖端点要求正常交易及有效价格，组收益对有效标签等权。项目理论多空为因子最高组减最低组（G10 − G1），未计交易成本。IC 胜率为有效月份中 Rank IC 大于零的比例，月频 ICIR 用样本标准差并乘以 `sqrt(12)`。E002 是市场状态序列，单独记录。

**样本分段。** Discovery 为 2018-01-01 至 2022-12-31，Validation 为 2023-01-01 至 2024-12-31，Final Test 为 2025-01-01 至 2025-12-31。Screen 仅使用前两段，收益退出端点须在本段内。E005 的 Finalize 已使用 2025 年数据评价原始因子。已观察的期外结果须记入日志，后续选择参数时不得将相同区间当作全新的盲测样本。

## 2. 实验索引

| 实验编号 | 实验名称 | 研究问题 | 主要配置 | 状态 | 主要结论 |
| --- | --- | --- | --- | --- | --- |
| [E001](#e001) | `holding_ret_monthly_20261203` | 原始筹码收益能否预测下月横截面收益？ | `holding_ret`，250 日，月末采样，月度开盘到开盘 | 历史 Screen，原目录当前缺失 | Discovery 和 Validation 平均 Rank IC 均为负，现存 E005 Screen 可交叉核对 |
| [E002](#e002) | [mkt_holding_ret_20261203](../results/mkt_holding_ret_20261203/) | 如何从个股筹码收益估计市场状态？ | 250 日 `holding_ret`，流通市值代理加权，每日及月末观察 | 市场序列已发布 | 96 个有效月末中 38 个为正，占 39.58% |
| [E003](#e003) | [holding_ret_adj_monthly_20261204](../results/holding_ret_adj_monthly_20261204/) | 零阈值市场状态调整能否改善原始因子？ | 原始与调整因子，250 日，月末采样，月度开盘到开盘 | Screen 已发布，名单 `pending` | 合并 80 个月，平均 Rank IC 从 −4.69% 升至 +6.78% |
| [E004](#e004) | [holding_ret_lookback_sensitivity_v1](../results/holding_ret_lookback_sensitivity_v1/screen/) | 因子对筹码回看窗口有多敏感？ | 20、40、60、120、250、500 日，每个窗口独立估计市场状态 | Screen 已发布，名单 pending | 120、250、500 日调整因子两段均为正 IC，短窗口跨段波动较大 |
| [E005](#e005) | [holding_ret_monthly_v2_check](../results/holding_ret_monthly_v2_check/) | 框架解耦后能否复现原始基准？ | E001 研究口径，使用独立配置快照 | Screen、Lock、Finalize 已完成 | Screen 与 E001 记录一致，已发布原始因子的 2025 年评价 |
| [E006](#e006) | [holding_ret_threshold_sensitivity_v1](../results/holding_ret_threshold_sensitivity_v1/screen/) | 切分阈值和阈值附近剔除是否改善预测？ | 250 日，阈值 −6% 至 +2%，以 −2% 为中心剔除 0 至 10 个百分点 | Screen 已发布，名单 pending | −2% 弱于零阈值。扩大半宽后合并指标总体上升，Validation 支持有限 |
| [E007](#e007) | [holding_ret_adj_oos_2025_v1](../results/holding_ret_adj_oos_2025_v1/screen/) | 零阈值调整在 2025 年是否仍具有预测能力？ | 250 日、零阈值，保留原始因子作同期对照 | Screen、Lock、Finalize 已发布 | 2025 年调整后平均 IC 接近零，月均理论多空提高 |
| [E008](#e008) | [holding_ret_backtest_monthly_v1](../results/holding_ret_backtest_monthly_v1/backtest/) | 筹码收益能否转化为组合收益？ | 锁定两个因子，月频等权，5／10／20 bp | 严格基准已发布，完整绩效不可得 | 缺失端点使分组净值中断 |
| [E009](#e009) | [holding_ret_backtest_monthly_e009](../results/holding_ret_backtest_monthly_e009/backtest/) | 停牌结转后两个固定方向的组合表现如何？ | E008 冻结目标，独立账户，5／10／20 bp | 已完成 | 三个分段完整核算，单列陈旧估值和残仓 |

索引纳入当前可核对的研究结果和已指定的历史、计划实验。行情完整性审计单独存放。[数据审计目录](../results/data_audit/)

## 3. 实验详细记录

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

<a id="e003"></a>

### E003 · 零阈值筹码收益调整

- **实验名称和日期**　`holding_ret_adj_monthly_20261204`，2026-12-04。
- **研究动机和假设**　用同日市场赚钱效应判断原始筹码收益应做动量还是反转。在相同月份、样本和收益标签下，检验调整能否改善横截面排序和理论分组收益。
- **实验设计**　在同一 Screen 评价 `holding_ret` 与 `holding_ret_adj`，窗口均为 250 日。Target 为 `monthly_open_to_open_return`，Sampling 为 `monthly`，十分组，Rank IC 最少 30 只有效股票。Discovery 58 个月和 Validation 22 个月，共 80 个有效月份。[配置快照](../results/holding_ret_adj_monthly_20261204/screen/experiment_config.json)
- **关键口径**　`holding_ret_adj = holding_ret * sign(mkt_holding_ret)`。复用 E002 权重方法，从同一面板计算信号日市场状态。正值保留、负值反号、零值令有效原始因子变为零，缺失状态输出缺失。阈值固定为零。

**项目 Screen 结果与外部参考。** 项目列从已发布的逐月序列合并计算，ICIR 和 T 值使用完整 80 个月的样本标准差。研报列单独保留表 1 数值，区间为 2016-01 至 2025-03。[逐月 Rank IC](../results/holding_ret_adj_monthly_20261204/screen/monthly_rank_ic.csv) · [逐月理论多空](../results/holding_ret_adj_monthly_20261204/screen/monthly_long_short_returns.csv) · [研报表 1](https://n.sinaimg.cn/spider20250418/452/w1080h172/20250418/cbd6-d3578774a64ec43163b8d01abe7d3480.png)

| 指标 | 项目 `holding_ret` | 项目 `holding_ret_adj` | 研报 `holding_ret` | 研报 `holding_ret_adj` |
| --- | ---: | ---: | ---: | ---: |
| 平均 Rank IC | −4.69% | +6.78% | −4.55% | +6.67% |
| 年化 ICIR | −1.113 | +1.707 | −1.011 | +1.562 |
| IC 胜率 | 43.75% | 63.75% | 61.82% | 66.36% |
| IC T 值 | −2.873 | +4.407 | −3.062 | +4.729 |
| 月均多空（项目为 G10 − G1） | −0.91% | +2.46% | +1.02% | +2.25% |

- **主要发现**　平均 Rank IC、ICIR 和月均理论多空在两个分段均改善。80 个信号月中，52 个市场状态为负，调整后的 Rank IC 等于原值反号；28 个状态为正，Rank IC 保持原值。两因子各月有效股票数一致。[逐月 Rank IC](../results/holding_ret_adj_monthly_20261204/screen/monthly_rank_ic.csv) · [月末市场状态](../results/mkt_holding_ret_20261203/market_state/mkt_holding_ret_monthly.csv) · [十分组收益](../results/holding_ret_adj_monthly_20261204/screen/monthly_group_returns.csv)
- **局限**　项目市场正值比例与研报有差异（见 E002），具体归因待确认。两边的统计区间、股票覆盖与市场权重口径不能直接等同，研报的原始因子胜率和多空腿定义仍待核对。理论价差未纳入交易成本及卖空约束。
- **后续决策**　保留零阈值版作为比较基准，下一步只改变筹码回看窗口。阈值优化、策略回测和推进已发布 Screen 的阶段均未安排在 E004。
- **状态和结果路径**　仅 Screen 已发布，名单为 `pending`。尚未 Lock、Finalize 或 Backtest。[Screen 目录](../results/holding_ret_adj_monthly_20261204/screen/) · [名单状态](../results/holding_ret_adj_monthly_20261204/screen/selected_factors.json) · [分段评价汇总](../results/holding_ret_adj_monthly_20261204/screen/factor_evaluation.csv)

<a id="e004"></a>

### E004 · 筹码回看窗口敏感性

- **实验名称和日期**　[holding_ret_lookback_sensitivity_v1](../results/holding_ret_lookback_sensitivity_v1/screen/)，2026-12-05。仅 Screen 已发布，名单为 pending。
- **研究动机和假设**　检验零阈值调整的改善能否在多个筹码成本回看窗口下成立，并观察 250 日基准是否处于一段表现相近的窗口区间。
- **数据与分段**　扩展后的 Daily Panel 覆盖 2015-12-16 至 2026-01-12。本次读取 2015-12-16 至 2024-12-31，首个信号 2018-01-31 的含当日 500 日窗口始于 2016-01-18。Discovery 为 2018-01-01 至 2022-12-31（58 个有效月），Validation 为 2023-01-01 至 2024-12-31（22 个有效月）。各分段排除两个退出端点越界的月末。12 个候选因子使用共同的 80 个信号月及收益端点。Final Test 2025 年数据未进入本次评价。
- **实验配置**　各回看窗口包含信号当日。复用 250 日原名和原回调，其余窗口在 E004 运行入口中复制因子配置并单独设置回看。Target 为 monthly_open_to_open_return，Sampling 为 monthly，十等分组，横截面最少 30 只有效股票。[配置快照](../results/holding_ret_lookback_sensitivity_v1/screen/experiment_config.json) · [共同月频日程](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_schedule.csv)

| 回看（交易日） | 原始因子 | 调整因子 |
| ---: | --- | --- |
| 20 | holding_ret_20 | holding_ret_adj_20 |
| 40 | holding_ret_40 | holding_ret_adj_40 |
| 60 | holding_ret_60 | holding_ret_adj_60 |
| 120 | holding_ret_120 | holding_ret_adj_120 |
| 250 | holding_ret | holding_ret_adj |
| 500 | holding_ret_500 | holding_ret_adj_500 |

- **实现与评价口径**　对每个窗口的原始因子独立按 E002 流通市值代理加权，调整因子乘以同日市场状态的符号，阈值固定为零。Rank IC 为 Spearman，ICIR 用样本标准差和 √12 年化，IC 胜率为 IC 大于零的比例。分组收益是开盘到开盘的等权原始收益，理论多空为 G10 − G1，未扣交易成本。合并汇总直接使用全部 80 个逐月观测。

**项目实测 · 原始 → 调整。** 下表为主要指标，各分段和合并后的胜率、T 值、G1/G10 收益与配对变化均可查表。有效股票数为同时有有效因子和收益标签的股票数，同一窗口的两个因子逐月一致。[分段指标](../results/holding_ret_lookback_sensitivity_v1/screen/factor_evaluation.csv) · [合并指标](../results/holding_ret_lookback_sensitivity_v1/screen/combined_factor_evaluation.csv) · [分段及合并配对变化](../results/holding_ret_lookback_sensitivity_v1/screen/paired_window_comparison.csv) · [逐月 IC 及有效股票数](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_rank_ic.csv) · [逐月十分组](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_group_returns.csv)

| 回看 | Discovery 平均 IC | Validation 平均 IC | 合并平均 IC | 合并年化 ICIR | 合并 IC 胜率 | 合并月均多空 | 每月有效股票数范围 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | −2.04% → +1.63% | −2.71% → −1.55% | −2.22% → +0.75% | −0.640 → +0.214 | 38.75% → 57.50% | −0.98% → +0.77% | 3,075–4,984 |
| 40 | −4.15% → +2.41% | −2.37% → −1.29% | −3.66% → +1.39% | −0.940 → +0.346 | 45.00% → 52.50% | −1.12% → +0.71% | 3,056–4,977 |
| 60 | −4.58% → +5.41% | −2.24% → +0.09% | −3.93% → +3.94% | −0.986 → +0.989 | 45.00% → 61.25% | −1.06% → +1.49% | 3,025–4,967 |
| 120 | −5.41% → +5.14% | −2.39% → +6.39% | −4.58% → +5.49% | −1.090 → +1.336 | 41.25% → 61.25% | −1.05% → +2.04% | 2,931–4,934 |
| 250 | −5.41% → +6.57% | −2.81% → +7.34% | −4.69% → +6.78% | −1.113 → +1.707 | 43.75% → 63.75% | −0.91% → +2.46% | 2,702–4,872 |
| 500 | −5.82% → +5.01% | −2.69% → +6.02% | −4.96% → +5.29% | −1.183 → +1.272 | 40.00% → 61.25% | −0.98% → +1.71% | 2,443–4,592 |

**市场状态。** 比例以实际评价月份为分母，均值与中位数基于有效市场状态。六个窗口均无零值或缺失月份。[分段及合并市场状态汇总](../results/holding_ret_lookback_sensitivity_v1/screen/market_state_summary.csv) · [逐月市场状态及加权样本数](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_market_state.csv)

| 回看 | Discovery 正值月 | Validation 正值月 | 合并正值月 | 合并负值月 | 合并均值 | 合并中位数 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 18/58 | 7/22 | 25（31.25%） | 55（68.75%） | −0.59% | −0.73% |
| 40 | 22/58 | 8/22 | 30（37.50%） | 50（62.50%） | −0.92% | −1.23% |
| 60 | 17/58 | 8/22 | 25（31.25%） | 55（68.75%） | −1.21% | −1.65% |
| 120 | 19/58 | 9/22 | 28（35.00%） | 52（65.00%） | −1.72% | −2.21% |
| 250 | 21/58 | 7/22 | 28（35.00%） | 52（65.00%） | −2.17% | −1.76% |
| 500 | 21/58 | 4/22 | 25（31.25%） | 55（68.75%） | −2.18% | −1.53% |

- **配对与基准校验**　480 个窗口与月份配对均满足 IC_adj = sign(mkt_holding_ret) × IC_raw，最大绝对误差为 0。250 日原始和调整因子的月度 IC、有效股票数、十分组收益、理论多空、信号日程和覆盖汇总与 E003 精确一致。250 日原始因子也与 E005 的 Screen 精确一致。[逐月符号检查](../results/holding_ret_lookback_sensitivity_v1/screen/monthly_ic_pair_check.csv)
- **主要发现**　六个窗口的合并平均 IC、ICIR、胜率和理论多空均改善。120、250、500 日调整版在两段均保持正平均 IC 和超过 1 的 ICIR。250 日在这一区间内为局部峰值，两侧窗口的合并平均 IC 分别低 1.29 和 1.49 个百分点，仍保持同方向预测能力。20、40 日的调整 IC 在 Validation 仍为负，40 日在该段的胜率下降（54.55% → 36.36%），月均多空为 −0.14%。60 日调整 IC 从 Discovery 的 +5.41% 降至 Validation 的 +0.09%。市场状态合并正值率在 31.25% 至 37.50% 之间，逐月符号有差异，例如 120 日和 250 日虽同为 28 个正值月，仍有 8 个月符号不同。
- **局限与决定**　随窗口加长，月均有效股票数从 20 日的 4,098 下降到 500 日的 3,499，窗口比较同时包含样本构成变化。市场权重沿用代理，E002 记录的与研报口径差异仍待解释。保留 250 日为历史对照，未根据最高 ICIR 选择窗口。E004 仅为敏感性 Screen，保持 pending，尚未 Lock、Finalize 或 Backtest。
- **复现**　从仓库根目录运行 E004 专用入口，重新运行时指定未使用的实验名称。已发布产物不覆盖。[Screen 目录](../results/holding_ret_lookback_sensitivity_v1/screen/) · [配置快照](../results/holding_ret_lookback_sensitivity_v1/screen/experiment_config.json) · [名单状态](../results/holding_ret_lookback_sensitivity_v1/screen/selected_factors.json)

```powershell
python scripts/run_holding_ret_sensitivity.py --experiment holding_ret_lookback_sensitivity_v1
```

**外部参考 · 研报表 3。** 下表是研报 2016-01 至 2025-03 的调整因子结果。表内 250 日在平均 IC、年化 ICIR 和月均多空上居首，500 日较 250 日减弱。[研报正文 §2.3](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml) · [研报表 3](https://n.sinaimg.cn/spider20250418/570/w1080h290/20250418/c459-234994cf47e227e32893b397ccfd9356.png)

| 回看窗口（交易日） | 平均 IC | 年化 ICIR | IC 胜率 | IC T 值 | 月均多头超额 | 月均空头超额 | 月均多空 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 1.51% | 0.390 | 57.27% | 1.181 | −0.19% | −1.06% | 0.86% |
| 40 | 3.54% | 0.817 | 55.45% | 2.473 | 0.44% | −1.29% | 1.74% |
| 60 | 4.14% | 0.949 | 60.91% | 2.872 | 0.50% | −1.19% | 1.69% |
| 120 | 6.16% | 1.423 | 63.64% | 4.307 | 0.81% | −1.18% | 1.99% |
| 250 | 6.67% | 1.562 | 66.36% | 4.729 | 1.04% | −1.21% | 2.25% |
| 500 | 4.99% | 1.147 | 60.00% | 3.472 | 0.89% | −0.89% | 1.78% |

<a id="e005"></a>

### E005 · 框架解耦后的原始因子复核

- **实验名称和日期**　`holding_ret_monthly_v2_check`，现存 Screen、Finalize 快照的文件修改日期均为 2026-12-03，具体执行时间未写入快照。
- **研究动机和假设**　Factor、Target、Sampling 解耦后，保留 E001 的研究口径应能重现基准指标。
- **实验设计和口径**　Factor 为 `holding_ret`，窗口 250 个市场交易日，Target 为 `monthly_open_to_open_return`，Sampling 为 `monthly`，十分组，Rank IC 最少 30 只有效股票。Screen 使用原 Discovery、Validation 分段。独立锁定原始因子后发布 Finalize，2025 年区间按其快照允许期后缓冲。
- **项目结果和发现**　Screen 的 58/22 个月及主要统计量与 E001 历史记录一致。Finalize 的 Final Test 有 11 个月，平均 Rank IC −5.20%，年化 ICIR −1.855，月均理论多空 +0.25%。研报对照沿用 E001 的样本及方向限制。[Screen 汇总](../results/holding_ret_monthly_v2_check/screen/factor_evaluation.csv) · [Finalize 汇总](../results/holding_ret_monthly_v2_check/finalize/factor_evaluation.csv)
- **局限和决策**　该结果可以核对原始基准并确认 2025 年原始因子表现已被观察。E003 的调整因子阶段另记，后续窗口选择使用 Discovery 和 Validation。
- **状态和结果路径**　Screen 已发布，名单锁定 `holding_ret`，Finalize 已发布，未发现 Backtest 产物。[Screen 配置快照](../results/holding_ret_monthly_v2_check/screen/experiment_config.json) · [锁定名单](../results/holding_ret_monthly_v2_check/screen/selected_factors.json) · [Finalize 目录](../results/holding_ret_monthly_v2_check/finalize/)

<a id="e006"></a>

### E006 · 市场赚钱效应的切分阈值

- **实验名称和日期**　[holding_ret_threshold_sensitivity_v1](../results/holding_ret_threshold_sensitivity_v1/screen/)，2026-12-05。仅 Screen 已发布，名单为 `pending`。
- **研究问题**　固定 E003、E004 的 250 日筹码收益，检验 −2% 附近切分能否优于零阈值，以及排除阈值附近月份能否改善排序表现、结果是否跨分段一致。
- **共同样本与实现**　一次计算 250 日原始因子及信号日市场状态，权重沿用 E002。共用月末采样及 `monthly_open_to_open_return` 标签，十分组，IC 最少 30 只有效股票。行情读取 2016-12-23 至 2024-12-31。Discovery（2018–2022）有 58 个信号月，Validation（2023–2024）有 22 个信号月。Screen 未使用 2025 年 Final Test。IC 为 Spearman，年化 ICIR 为平均 IC 除以样本标准差再乘 √12，月度理论多空为 G10 − G1，未扣交易成本。[快照](../results/holding_ret_threshold_sensitivity_v1/screen/experiment_config.json) · [共同日程](../results/holding_ret_threshold_sensitivity_v1/screen/monthly_schedule.csv)

**实验一 · 阈值切分。** `F = H × sign(M − c)`。`M > c` 为动量，`M < c` 为反转，恰等于阈值时有限原值取零，缺失输入保留为 NaN。按研报表 7 使用 −6% 到 +2%，每次变化 1 个百分点。所有阈值均保留 58/22/80 个有效月。表中 ICIR 均为年化值，合并统计从逐月结果重新计算。[阈值完整指标](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_summary.csv) · [逐月 IC](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_monthly_ic.csv) · [市场状态](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_market_state.csv) · [研报表 7](https://n.sinaimg.cn/spider20250418/669/w1080h389/20250418/e504-3013e50a17b050313c32b54888f726a7.png)

| 阈值 | 合并动量/反转月（动量占比） | Discovery IC / ICIR | Validation IC / ICIR | 合并 IC / ICIR | 合并月均多空 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| −6% | 60/20（75.00%） | 2.11% / 0.467 | 0.20% / 0.047 | 1.58% / 0.359 | 1.00% |
| −5% | 58/22（72.50%） | 1.94% / 0.429 | −0.05% / −0.011 | 1.39% / 0.315 | 0.97% |
| −4% | 54/26（67.50%） | 1.53% / 0.337 | 0.81% / 0.195 | 1.33% / 0.301 | 1.08% |
| −3% | 46/34（57.50%） | 2.82% / 0.629 | 4.61% / 1.163 | 3.31% / 0.765 | 1.61% |
| −2% | 41/39（51.25%） | 3.43% / 0.773 | 6.77% / 1.839 | 4.35% / 1.024 | 1.89% |
| −1% | 37/43（46.25%） | 5.33% / 1.245 | 6.77% / 1.839 | 5.73% / 1.394 | 2.27% |
| 0% | 28/52（35.00%） | 6.57% / 1.588 | 7.34% / 2.046 | 6.78% / 1.707 | 2.46% |
| 1% | 25/55（31.25%） | 6.61% / 1.599 | 7.34% / 2.046 | 6.81% / 1.716 | 2.41% |
| 2% | 18/62（22.50%） | 5.10% / 1.183 | 2.63% / 0.638 | 4.42% / 1.041 | 1.28% |

**实验二 · 剔除区间。** 固定 `c = −2%`，按研报表 8 的网格取半宽 0 至 10 个百分点。`M > c + δ` 时用 `H`，`M < c − δ` 时用 `−H`，闭区间内的月份完全退出 IC、分组、理论多空汇总。研报零宽行保留全样本，本项目按闭区间规则处理恰等于中心的月份，此次没有这样的观测。分段和合并的胜率、T 值、G1/G10 均在 CSV 中。表中动量占比以保留月份为分母。[剔除完整指标](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_summary.csv) · [保留月 IC](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_monthly_ic.csv) · [逐月剔除原因](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_market_state.csv) · [研报表 8](https://n.sinaimg.cn/spider20250418/770/w1080h490/20250418/6e9a-194e8055d21bf067d8aeb61797d1b6be.png)

| 半宽（百分点） | 合并剔除月 | 有效月 D/V/合并 | 保留动量占比 | Discovery IC / ICIR | Validation IC / ICIR | 合并 IC / ICIR | 合并月均多空 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0（0.00%） | 58 / 22 / 80 | 51.25% | 3.43% / 0.773 | 6.77% / 1.839 | 4.35% / 1.024 | 1.89% |
| 1 | 9（11.25%） | 51 / 20 / 71 | 52.11% | 4.63% / 1.082 | 6.26% / 1.649 | 5.09% / 1.233 | 2.19% |
| 2 | 26（32.50%） | 40 / 14 / 54 | 51.85% | 5.87% / 1.388 | 6.41% / 1.591 | 6.01% / 1.451 | 2.62% |
| 3 | 33（41.25%） | 36 / 11 / 47 | 53.19% | 6.88% / 1.593 | 7.29% / 1.705 | 6.98% / 1.637 | 2.89% |
| 4 | 42（52.50%） | 31 / 7 / 38 | 47.37% | 6.74% / 1.529 | 4.44% / 0.991 | 6.32% / 1.446 | 2.41% |
| 5 | 50（62.50%） | 27 / 3 / 30 | 46.67% | 7.47% / 1.612 | 4.20% / 0.671 | 7.14% / 1.522 | 2.57% |
| 6 | 58（72.50%） | 19 / 3 / 22 | 40.91% | 10.54% / 2.194 | 4.20% / 0.671 | 9.68% / 1.979 | 3.38% |
| 7 | 60（75.00%） | 17 / 3 / 20 | 45.00% | 9.45% / 2.048 | 4.20% / 0.671 | 8.66% / 1.832 | 3.14% |
| 8 | 63（78.75%） | 14 / 3 / 17 | 47.06% | 9.42% / 1.912 | 4.20% / 0.671 | 8.50% / 1.701 | 2.95% |
| 9 | 67（83.75%） | 11 / 2 / 13 | 38.46% | 13.64% / 3.068 | −5.12% / −0.869 | 10.76% / 2.218 | 3.95% |
| 10 | 71（88.75%） | 8 / 1 / 9 | 33.33% | 12.39% / 2.888 | 9.33% / — | 12.05% / 2.995 | 4.20% |

- **阈值发现**　−2% 仍为正 IC，合并 IC 4.35%、ICIR 1.024、月均多空 1.89%，均低于零阈值的 6.78%、1.707 和 2.46%。两段的 IC 与 ICIR 都是零阈值较高。0% 与 +1% 两个相邻网格点的合并 IC 接近，Validation 的方向和统计完全相同。合并动量状态从 −6% 的 60/80 降至 +2% 的 18/80。研报在 −2% 报告 37.5% 动量占比、7.55% IC、1.821 ICIR、2.71% 月均多空。项目对应的动量占比为 51.25%，样本期和市场口径不同。本次没有支持 −2% 附近优于零阈值的证据。
- **剔除发现**　合并 IC、ICIR 大体随半宽增加，但 3→4 和 6→8 个百分点出现回落。研报表 8 也有局部回落，例如 2→3 个百分点，整体方向向上。项目在半宽 1 个百分点时移除的 9 个月按原 −2% 方向的平均 IC 为 −1.49%，保留 71 个月为 5.09%。同一保留月的因子方向、IC、十分组与多空逐行等于无带宽的 −2% 版本。合并变化反映月份构成，不能据此推断逐月方向本身变得更准。
- **分段差异和局限**　Discovery 从零半宽的 3.43% / 0.773 大体抬升。Validation 的 ICIR 在半宽 1、2、3 分别为 1.649、1.591、1.705，均低于零半宽 1.839。半宽 5–8 的 Validation 各仅 3 个月，半宽 9 剩 2 个月且平均 IC 为 −5.12%，半宽 10 仅 1 个月且无法估计 ICIR 与 T 值。半宽 10 的合并样本也只有 9 个月。因此本次对「远离阈值的月份合并表现较好」提供描述性支持，跨分段稳定性仍缺乏证据。
- **基准与正确性**　零阈值逐月 IC、分组、多空、日程和覆盖与 E003 和 E004 的 250 日调整因子精确一致。两组共 1,121 条保留月 IC 符号检查误差为 0。所有剔除月份均不在对应候选的收益与 IC 输出中。[阈值分组](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_group_returns.csv) · [阈值多空](../results/holding_ret_threshold_sensitivity_v1/screen/threshold_long_short_returns.csv) · [剔除分组](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_group_returns.csv) · [剔除多空](../results/holding_ret_threshold_sensitivity_v1/screen/exclusion_band_long_short_returns.csv)
- **决策**　保留零阈值作历史对照。E006 仅作敏感性筛查，未根据 ICIR 选参数，也未 Lock、Finalize 或 Backtest。[名单状态](../results/holding_ret_threshold_sensitivity_v1/screen/selected_factors.json)

<a id="e007"></a>

### E007 · 零阈值筹码收益调整因子的 2025 年期外验证

- **实验名称和日期**　[holding_ret_adj_oos_2025_v1](../results/holding_ret_adj_oos_2025_v1/screen/)，2026-12-05 发布 Screen，2026-12-06 执行 Lock 与 Finalize。
- **研究问题**　检验 2018–2024 年观察到的市场状态调整规律能否在 2025 年继续表现出横截面预测能力。`holding_ret_adj` 为主要研究对象，`holding_ret` 为同期对照。E005 已经观察 2025 年原始因子的表现，因此本次检验调整因子的期外表现。该区间已经用于本项目的原始因子评价。
- **固定配置**　250 个市场交易日、零阈值、沿用 E002 的流通市值代理权重和现有停牌规则。两个因子共用月末采样、`monthly_open_to_open_return` 标签、十分组和最少 30 只有效股票。理论多空为 G10 − G1，未扣交易成本。[Screen 配置快照](../results/holding_ret_adj_oos_2025_v1/screen/experiment_config.json)
- **样本分段**　Discovery 为 2018-01-01 至 2022-12-31，Validation 为 2023-01-01 至 2024-12-31，Final Test 为 2025-01-01 至 2025-12-31。Screen 行情读取为 2016-12-23 至 2024-12-31。两个分段各有两个信号因退出端点跨段而排除，分别保留 58 和 22 个信号月。最后一个 Screen 标签的退出日为 2024-12-02。2025 年收益未进入本轮 Screen。[全信号与排除原因](../results/holding_ret_adj_oos_2025_v1/screen/signals.csv) · [月末执行日程](../results/holding_ret_adj_oos_2025_v1/screen/monthly_schedule.csv)

**Screen 结果**

| 分段 | 因子 | 有效月数 | 平均 Rank IC | 年化 ICIR | IC 胜率 | IC T 值 | G1 月均 | G10 月均 | 月均多空 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Discovery | holding_ret | 58 | −5.41% | −1.265 | 43.10% | −2.781 | +1.13% | +0.18% | −0.95% |
| Discovery | holding_ret_adj | 58 | +6.57% | +1.588 | 62.07% | +3.490 | −0.50% | +1.80% | +2.30% |
| Validation | holding_ret | 22 | −2.81% | −0.685 | 45.45% | −0.927 | +0.61% | −0.22% | −0.83% |
| Validation | holding_ret_adj | 22 | +7.34% | +2.046 | 68.18% | +2.771 | −1.24% | +1.64% | +2.88% |

- **历史基准核对**　两个因子的 160 条逐月 IC 与有效股票数、1,600 条十分组收益、160 条多空收益和全部分段汇总均与 E003、E004 的 250 日结果精确一致。原始因子与 E005 Screen 一致，调整因子与 E006 零阈值一致。两个分段的信号日、收益端点、标签配置及有效性覆盖同样一致。历史结果没有逐股标签明细，本轮核对的是标签定义、日程与覆盖汇总。[分段结果](../results/holding_ret_adj_oos_2025_v1/screen/factor_evaluation.csv) · [逐月 IC](../results/holding_ret_adj_oos_2025_v1/screen/monthly_rank_ic.csv) · [标签覆盖](../results/holding_ret_adj_oos_2025_v1/screen/target_coverage.csv)
- **逐月配对**　80 个月使用相同的有效股票数，Rank IC 与市场符号的乘积关系最大绝对误差为 0。市场状态取自数据身份、因子、标签和源码均匹配的 E004 250 日运行，另与 E006 零阈值逐月核对。E004 已校验信号日的逐股键和调整因子缺失掩码，E007 保留同一输入和评价规则。合并有 28 个市场正值月、52 个负值月，调整后 IC 严格高于原值的有 34 个月（42.50%），另有 28 个月持平。合并平均 IC 增加 11.47 个百分点，月均理论多空增加 3.37 个百分点。这些是 Screen 的描述性比较。[逐月配对](../results/holding_ret_adj_oos_2025_v1/screen/paired_comparison/paired_monthly.csv) · [分段与市场状态汇总](../results/holding_ret_adj_oos_2025_v1/screen/paired_comparison/paired_summary.csv) · [相邻月份状态切换](../results/holding_ret_adj_oos_2025_v1/screen/paired_comparison/market_switch_summary.csv) · [来源与校验记录](../results/holding_ret_adj_oos_2025_v1/screen/paired_comparison/provenance.json)
- **Screen 发布时的决策**　先确认同一配置下的 Screen 与历史基准一致，再锁定两个因子。原始因子保留为同期对照。

**Finalize · 2025 年期外检验**

- **2026-12-06**　经确认后，使用 E007 的 Screen 配置与摘要锁定两个因子，随后发布 Finalize。2025 年的原始因子已在 E005 被观察，E007 对调整因子进行期外检验，并用原始因子作同期对照。Backtest 未执行。[锁定名单](../results/holding_ret_adj_oos_2025_v1/finalize/selected_factors.json) · [Finalize 配置快照](../results/holding_ret_adj_oos_2025_v1/finalize/experiment_config.json)
- **日程**　2025 年 12 个候选月中，1 至 11 月有效。11 月信号的退出日为 2026-01-05，使用既定期后行情缓冲。12 月信号为 2025-12-31，入场日为 2026-01-05，下一次月末信号为 2026-01-30。现有日历无法定位其后的首个交易日，且面板止于 2026-01-12。该月标记为 `calendar_tail`，整月排除。[信号及排除原因](../results/holding_ret_adj_oos_2025_v1/finalize/signals.csv) · [有效月度日程](../results/holding_ret_adj_oos_2025_v1/finalize/monthly_schedule.csv)

| 因子 | 有效月数 | 月均有效股票数 | 平均 Rank IC | 年化 ICIR | IC 胜率 | IC T 值 | G1 月均 | G10 月均 | 月均理论多空 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| holding_ret | 11 | 4,872.55 | −5.20% | −1.855 | 27.27% | −1.776 | +3.10% | +3.35% | +0.25% |
| holding_ret_adj | 11 | 4,872.55 | −0.10% | −0.032 | 27.27% | −0.031 | +2.54% | +3.90% | +1.36% |

- **配对核对**　两个因子的 53,598 个有效股票–信号日键完全一致。用锁定面板重算同日市场状态和两个因子，并沿用标准标签核对逐月 IC。11 个月满足 `IC_adj = sign(M_t) × IC_raw`，最大绝对误差为 0。市场正值 7 个月、负值 4 个月，零值和缺失均为 0。调整后 IC 高于原始因子的有 2 个月（18.18%），持平 7 个月、低于 2 个月。[逐月配对](../results/holding_ret_adj_oos_2025_v1/finalize/paired_comparison/paired_monthly.csv) · [校验来源](../results/holding_ret_adj_oos_2025_v1/finalize/paired_comparison/provenance.json)

| 当月市场状态 | 月数 | 原始平均 IC | 调整平均 IC | 原始月均理论多空 | 调整月均理论多空 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 正值 | 7 | −4.17% | −4.17% | +1.27% | +1.27% |
| 负值 | 4 | −7.00% | +7.00% | −1.53% | +1.52% |

- **状态切换**　相邻有效月中，负转正 2 次，正转负 1 次。负转正的两次切换中，调整因子的平均 IC 从切换前的 +16.52% 降至 −4.46%，切换后与原始因子一致。唯一一次正转负发生在 3 月，原始 IC 为 +4.86%，调整后为 −4.86%。[分状态汇总](../results/holding_ret_adj_oos_2025_v1/finalize/paired_comparison/paired_summary.csv) · [相邻月份切换](../results/holding_ret_adj_oos_2025_v1/finalize/paired_comparison/market_switch_summary.csv)
- **历史基准复核**　Finalize 的 Discovery 和 Validation 在 11 份共同结果表中与 E007 Screen 精确一致。2025 年原始因子在同样的 11 份表中与 E005 Finalize 精确一致，涵盖信号与收益日程、IC 和有效股票数、十分组、多空及标签覆盖。[Finalize 评价汇总](../results/holding_ret_adj_oos_2025_v1/finalize/factor_evaluation.csv) · [E005 同期对照](../results/holding_ret_monthly_v2_check/finalize/factor_evaluation.csv)
- **研究结论**　相较同期原始因子，调整后的平均 IC 提高 +5.09 个百分点，月均理论多空提高 +1.11 个百分点。调整后平均 IC 仍接近零且略负，正 IC 比例与对照相同。2025 年复现了市场状态对横截面排序的翻转机制，Screen 中的正平均 IC 未延续。11 个月的 ICIR、T 值及分状态均值仅作描述性比较；理论多空未扣交易成本。2025 年现已用于调整因子评价，后续若改变因子或参数，应将该区间视为已观察样本。

**补充检验 · +1% 切分阈值（2026-12-07）**

E007 Finalize 已观察后，在同一批 11 个 2025 年有效月上复用 E006 的阈值公式 `H × sign(M − 0.01)`。逐股重算原始筹码收益、同日市场状态和月度标签。原始与零阈值的 8 份评价表均精确复现 E007，53,598 个有效股票–信号日键与 +1% 版本一致。

| 切分阈值 | 有效月数 | 平均 Rank IC | 年化 ICIR | IC 胜率 | IC T 值 | 月均理论多空 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | 11 | −0.10% | −0.032 | 27.27% | −0.031 | +1.36% |
| +1% | 11 | +1.37% | +0.429 | 36.36% | +0.410 | +1.19% |

+1% 的动量月从 7 个降为 6 个。唯一改变方向的信号日是 2025-11-28，当日市场筹码收益为 +0.826%，因子从动量切换为反转。该月 Rank IC 从 −8.09% 变为 +8.09%，理论多空从 +0.94% 变为 −0.95%。总体平均 IC 提高 1.47 个百分点，月均理论多空下降 0.17 个百分点。全部差异来自这一个月。此结果只用于已观察样本上的阈值敏感性对照，零阈值仍保留为 E007 的锁定基准。[评价汇总](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/factor_evaluation.csv) · [逐月配对](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/paired_monthly.csv) · [十分组收益](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/monthly_group_returns.csv) · [来源与配置](../results/holding_ret_adj_plus_1pct_2025_v1/posthoc/provenance.json)

<a id="e008"></a>

### E008 · 筹码收益因子的月频组合基准

- **运行与范围**　2026-12-09，使用 E007 锁定的 250 日 `holding_ret` 和零阈值 `holding_ret_adj`。对照沿用月末信号和开盘到开盘端点，Discovery、Validation、Final Test 分别运行 58、22、11 个月。2025 年为已观察样本，12 月信号因缺完整退出日排除。
- **组合、成本与数据**　按信号日分成 G1–G10，各组等权独立核算。原始因子多 G1、空 G10，调整因子多 G10、空 G1。多空沿用两腿各 100% 名义的理论价差和估算成本。测试单边 5、10、20 bp，10 bp 为基准，年无风险利率为零。先在完整市场算因子，组合层排除 `sz.302132`。两个报价端点均须是 `adjustflag=1`、正常交易和有限正开盘价。缺失持仓保留原目标权重，沿用旧模型传播缺失，不填充收益。
- **有效性**　每个因子均有 360,858 个目标股票月，其中 1,371 个缺失收益，1,145 个退出端点无效，306 个入场端点无效，80 个两端均无效。Discovery 首月所有分组净值即中断。例如原始因子 G1 的 `sh.600241` 在 2018-02-01 入场报价有效，2018-03-01 退出不可交易。

| 分段 | 每因子缺失持仓 / 退出端点 | 原始 / 调整有效分组净收益月 | 每因子有效理论多空毛／净收益月 |
| --- | --- | --- | --- |
| Discovery | 1,011 / 855 | 104 / 97（各应有 580） | 6 / 1（应有 58） |
| Validation | 206 / 159 | 87 / 85（各应有 220） | 6 / 2（应有 22） |
| Final Test | 154 / 131 | 12 / 13（各应有 110） | 1 / 1（应有 11） |

- **价格连续性**　目标持仓期间关联到 23,398 个去重的相邻正常交易报价差异，复权标记均为 1。前收盘相对上日收盘差异绝对值至少 1% 的有 21 个，至少 20% 的有 2 个，都在 Discovery。这些是复核候选，基准收益未按跳幅删改。
- **状态与结论**　严格基准已发布。三个费率、两个因子、全部分段的分组及理论多空序列均存在缺失期，完整绩效保留为空。仅有收益的月份不代表全样本表现。后续若要核算可执行净值，需要先为买入失败和退出失败固定明确的持仓和资金处理规则。

[实验快照](../results/holding_ret_backtest_monthly_v1/backtest/experiment_config.json) · [月度分组](../results/holding_ret_backtest_monthly_v1/backtest/group_returns.csv) · [理论多空](../results/holding_ret_backtest_monthly_v1/backtest/monthly_portfolio_returns.csv) · [绩效表](../results/holding_ret_backtest_monthly_v1/backtest/performance_summary.csv) · [缺失明细](../results/holding_ret_backtest_monthly_v1/backtest/invalid_holdings.csv) · [价格衔接诊断](../results/holding_ret_backtest_monthly_v1/backtest/price_continuity.csv)

<a id="e009"></a>

### E009 · 月频账户结转与最终回测

- **冻结的研究设计**　按 E007 锁定口径直接复用 E008 已发布的股票、组号、等权目标和 58／22／11 个独立月度持有期。保留 E008 对 `sz.302132` 的既有排除。2025 年为已观察样本，无风险利率为零。使用原面板的开盘价和收盘价，复权标记不参与报价过滤。报价质量仍是结果局限。
- **成交与估值**　每组独立记录现金和实际研究单位。未成交新增买入资金留在现金，先执行可卖的减仓，资金不足时按比例缩减可执行买单，费用只按实际买卖金额收取。停牌、缺行和开盘价无效分别记录。已有仓位在执行日无法卖出时继续持有，以当次开盘前最近正常交易的有效收盘价估值并记录日期。期末能卖的仓位实际清仓并计费，剩余仓位计入期末估值。
- **收益口径**　分组净收益由账户权益实际变化计算，毛收益在相同成交路径上加回当期费用。合成多空按多头组毛收益减空头组毛收益，再扣两组各自的费用率；原始因子多 G1、空 G10，调整因子多 G10、空 G1。合成复利仅为研究序列，无融券、保证金或真实卖空账户。

**10 bp 合成多空净结果**

| 因子 | 样本段 | 月数 | 累计收益 | 年化收益 | 年化波动 | Sharpe | 最大回撤 | 月胜率 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| holding_ret | Discovery | 58 | +35.41% | +6.47% | 18.23% | 0.433 | -45.12% | 50.00% |
| holding_ret | Validation | 22 | +6.59% | +3.54% | 17.39% | 0.284 | -15.20% | 59.09% |
| holding_ret | Final_Test | 11 | -8.33% | -9.05% | 13.19% | -0.656 | -14.94% | 36.36% |
| holding_ret_adj | Discovery | 58 | +187.73% | +24.44% | 17.12% | 1.371 | -15.08% | 62.07% |
| holding_ret_adj | Validation | 22 | +72.22% | +34.52% | 14.94% | 2.080 | -9.25% | 77.27% |
| holding_ret_adj | Final_Test | 11 | +14.23% | +15.62% | 12.06% | 1.265 | -5.30% | 63.64% |

**年化收益对单边成本的敏感性**

| 因子 | 样本段 | 5 / 10 / 20 bp |
| --- | --- | ---: |
| holding_ret | Discovery | +7.79% / +6.47% / +3.89% |
| holding_ret | Validation | +4.87% / +3.54% / +0.94% |
| holding_ret | Final_Test | -7.62% / -9.05% / -11.85% |
| holding_ret_adj | Discovery | +26.32% / +24.44% / +20.76% |
| holding_ret_adj | Validation | +36.50% / +34.52% / +30.64% |
| holding_ret_adj | Final_Test | +17.66% / +15.62% / +11.64% |

- **账户覆盖与剩余风险**　10 bp 的 1,820 个组月均可核算权益。月末陈旧估值占单组权益的最高比例为 11.80%，记录的最长陈旧天数为 1,604 个自然日。期末无法清仓的持仓行数为 Discovery 144、Validation 80、Final_Test 48，最高单账户残仓占权益 11.33%。这部分权益依赖已披露日期的历史报价。
- **状态**　E009 完整结果已发布，E001–E008 历史结果保留。样本、信号和两条腿在执行前已固定，观察 2025 年结果后未做参数调整。

[配置快照](../results/holding_ret_backtest_monthly_e009/backtest/experiment_config.json) · [分组收益和净值](../results/holding_ret_backtest_monthly_e009/backtest/group_returns.csv) · [合成多空](../results/holding_ret_backtest_monthly_e009/backtest/monthly_portfolio_returns.csv) · [绩效表](../results/holding_ret_backtest_monthly_e009/backtest/performance_summary.csv) · [未成交](../results/holding_ret_backtest_monthly_e009/backtest/unfilled_orders.csv) · [陈旧估值](../results/holding_ret_backtest_monthly_e009/backtest/stale_marks.csv) · [期末残仓](../results/holding_ret_backtest_monthly_e009/backtest/residual_holdings.csv)

## 4. 后续研究计划

- **已完成**　E004 六窗口 Screen 已覆盖共同的 80 个评价月。各窗口使用独立市场状态，250 日继续作为对照基准。当前没有基于 E004 锁定窗口的决定。
- **待讨论**　在共同样本期复核市场正值比例及权重覆盖，核对研报原始因子的胜率与多空腿。是否进一步验证阈值、开展权重代理敏感性或推进调整因子的 Backtest，另行决定并记录。

## 5. 维护规则

1. 按 E 编号追加索引和详情，保留失败、中断和被否决的试验。补录或更正时注明日期、证据和变更的决策，历史记录继续保留。
2. 每条详情依次记录实验名和日期、研究动机与假设、Factor／Target／Sampling 与参数、样本分段、关键口径、结果与研报对照、发现、局限、下一步决定、状态和结果链接。
3. 把项目实测、外部参考和实现假设分开。未查证的信息写“待确认”。只记录关键指标，逐期明细和完整参数分别链接结果 CSV 和配置快照。
4. 已完成的运行填写与 `results/<experiment_name>/` 一致的目录名。找到结果后使用实际链接；缺失时记录原路径和可验证的证据；计划仅记拟用名与 Planned，运行后补齐实际产物。
5. Screen、Lock、Finalize、Backtest 按产物分别确认。记录已观察的期外范围。更换因子定义或参数时使用新实验名，保留原产物及当时的研究决策。
