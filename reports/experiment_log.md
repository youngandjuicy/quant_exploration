# 实验日志

## 1. 研究概览

当前目标是用 BaoStock 沪深 A 股日线数据复现开源证券《筹码结构视角下的动量反转融合》。研究依次检验原始筹码收益的横截面预测能力、构建市场筹码收益代理、用市场状态调整个股因子方向。原始因子已有月频基准和一次框架迁移复核，零阈值调整因子已完成 Screen，回看窗口敏感性研究待开展。[研报作者公开稿](https://finance.sina.com.cn/roll/2025-04-18/doc-inetqqsq4776690.shtml)

**通用评价口径。** E001、E003、E005 使用月末最后一个市场交易日采样，标签从信号后的首个交易日开盘持有到下个月末信号后的首个交易日开盘。买卖端点要求正常交易及有效价格，组收益对有效标签等权。项目理论多空为因子最高组减最低组（G10 − G1），未计交易成本。IC 胜率为有效月份中 Rank IC 大于零的比例，月频 ICIR 用样本标准差并乘以 `sqrt(12)`。E002 是市场状态序列，单独记录。

**样本分段。** Discovery 为 2018-01-01 至 2022-12-31，Validation 为 2023-01-01 至 2024-12-31，Final Test 为 2025-01-01 至 2025-12-31。Screen 仅使用前两段，收益退出端点须在本段内。E005 的 Finalize 已使用 2025 年数据评价原始因子。已观察的期外结果须记入日志，后续选择参数时不得将相同区间当作全新的盲测样本。

## 2. 实验索引

| 实验编号 | 实验名称 | 研究问题 | 主要配置 | 状态 | 主要结论 |
| --- | --- | --- | --- | --- | --- |
| [E001](#e001) | `holding_ret_monthly_20261203` | 原始筹码收益能否预测下月横截面收益？ | `holding_ret`，250 日，月末采样，月度开盘到开盘 | 历史 Screen，原目录当前缺失 | Discovery 和 Validation 平均 Rank IC 均为负，现存 E005 Screen 可交叉核对 |
| [E002](#e002) | [mkt_holding_ret_20261203](../results/mkt_holding_ret_20261203/) | 如何从个股筹码收益估计市场状态？ | 250 日 `holding_ret`，流通市值代理加权，每日及月末观察 | 市场序列已发布 | 96 个有效月末中 38 个为正，占 39.58% |
| [E003](#e003) | [holding_ret_adj_monthly_20261204](../results/holding_ret_adj_monthly_20261204/) | 零阈值市场状态调整能否改善原始因子？ | 原始与调整因子，250 日，月末采样，月度开盘到开盘 | Screen 已发布，名单 `pending` | 合并 80 个月，平均 Rank IC 从 −4.69% 升至 +6.78% |
| [E004](#e004) | `holding_ret_lookback_sensitivity_v1`（拟用名） | 因子对筹码回看窗口有多敏感？ | 20、40、60、120、250、500 日，每个窗口独立估计市场状态 | Planned | 待运行 |
| [E005](#e005) | [holding_ret_monthly_v2_check](../results/holding_ret_monthly_v2_check/) | 框架解耦后能否复现原始基准？ | E001 研究口径，使用独立配置快照 | Screen、Lock、Finalize 已完成 | Screen 与 E001 记录一致，已发布原始因子的 2025 年评价 |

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

- **实验名称和日期**　拟用名 `holding_ret_lookback_sensitivity_v1`，执行日期待定。
- **研究动机和假设**　检验零阈值调整的改善能否在多个筹码成本回看窗口下成立，并观察 250 日基准是否处于一段表现相近的窗口区间。
- **实验设计**　`CHIP_LOOKBACK` 取 20、40、60、120、250、500 个市场交易日。每个窗口先独立计算 `holding_ret`，再用该窗口对应的股票因子值和 E002 权重口径独立聚合 `mkt_holding_ret`，最后按当日市场符号生成同窗口的 `holding_ret_adj`。六个窗口各有自己的市场状态序列。Target 取 `monthly_open_to_open_return`，Sampling 取 `monthly`，沿用 Discovery、Validation、十分组及最少 30 只有效股票的设置。
- **项目指标与前置条件**　分段记录有效月份、月频 IC、平均 IC、年化 ICIR、IC 胜率、T 值、十分组收益及理论多空。先确认 500 日窗口的预热覆盖。现有面板从 2016-12-23 起，2018 年初仅有约 250 个交易日历史缓冲。补足较早历史或报告共同可用月份的比较口径，待运行前明确。
- **结果、发现和状态**　Planned，尚未执行，当前无项目指标。拟输出至 `results/holding_ret_lookback_sensitivity_v1/`，发布后补实际目录及产物链接。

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

## 4. 后续研究计划

- **已确定的下一项**　按 E004 设计做六窗口 Screen。运行前核对预热覆盖、共同比较月份和各窗口的独立市场状态。仅使用 Discovery 和 Validation 评价候选窗口。
- **待讨论**　在共同样本期复核市场正值比例及权重覆盖，核对研报原始因子的胜率与多空腿。是否开展权重代理敏感性、阈值研究，或推进调整因子的 Lock、Finalize 与 Backtest，另行决定并记录。

## 5. 维护规则

1. 按 E 编号追加索引和详情，保留失败、中断和被否决的试验。补录或更正时注明日期、证据和变更的决策，历史记录继续保留。
2. 每条详情依次记录实验名和日期、研究动机与假设、Factor／Target／Sampling 与参数、样本分段、关键口径、结果与研报对照、发现、局限、下一步决定、状态和结果链接。
3. 把项目实测、外部参考和实现假设分开。未查证的信息写“待确认”。只记录关键指标，逐期明细和完整参数分别链接结果 CSV 和配置快照。
4. 已完成的运行填写与 `results/<experiment_name>/` 一致的目录名。找到结果后使用实际链接；缺失时记录原路径和可验证的证据；计划仅记拟用名与 Planned，运行后补齐实际产物。
5. Screen、Lock、Finalize、Backtest 按产物分别确认。记录已观察的期外范围。更换因子定义或参数时使用新实验名，保留原产物及当时的研究决策。
