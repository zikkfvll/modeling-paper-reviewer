# 数学建模审稿意见｜paper.pdf

**已完成模型深审**　Qwen3.5 4B · MLX 4-bit

论文共 3 个 PDF 物理页。采用通用文本核查。识别到 1 个图号、1 个表号和 0 个行末公式编号。

题面为 problem.pdf。

确定矛盾 0 · 条件结论 1 · 待核实 3 · 证据不足 0 · 复算相容 2

统计仅包含规则检查项。页码从 PDF 首页算起。未命中的内容仍可能有误。图像读数、模型解释和答辩追问都需回看原稿，不代表官方评审或获奖预测。

模型精读覆盖 3 页文字。识别到 2 个候选图表或扫描页，实际读图 2 页，视觉模型每页最多选一处。


## 优先修改

1. **按每日上限，计划期限内无法交足**（条件结论，第 2 页）　核实库存和备用通道。若期限不变，每日总能力至少需要 450 kits。总量约束只给出必要条件。
2. **测试集可能同时用于选参与最终评估**（待核实，第 3 页）　列出调参集与最终测试集的样本编号。冻结参数后，在未参与选择的数据上重算误差，并与现值对照。
3. **相对变化率有疑点**（待核实，第 1 页）　请核对是否使用了同一分母，区分相对变化与百分点。

## 主张与反例

下列意见基于模型选取的原句，命中可验证的推理问题时附程序反例。引文可定位，推论仍可能有误。

### 结论一致性的证据是否充分？（待核实）

仅就所引摘录而言，原文声称即使失去一个完整航行日期限仍成立，但未提供该极端情况下的具体数据或敏感性分析

建议　补充缺失一个完整航行日时的交付量计算或敏感性分析

> 论文第 3 页　7 Recommendation The clinic should adopt Bay. We expect the deadline to hold even if one full sailing day is lost. Our tests establish reliability in all weather.

> 论文第 2 页　4 Result Daily departures are constant. We conclude that no delivery deficit remains at the deadline, as shown in Figure 1.

## 题面逐问对照

题面分组和正文匹配可能不完整。检索不到不等于漏答。

### 1　确定最早完工时间和截止时缺少的套件数（条件结论）

> 题面第 1 页　1. Determine the earliest feasible finish and the number of kits still missing at the deadline.

本问的重点核验（论文第 2 页）　若无期初存量和其他渠道，按整日与整数件计，360 × 4 = 1,440 kits，目标 1,800 kits，差 360 kits。最短工期下界为 ⌈1,800 ÷ 360⌉ = 5 天。若停运一天，原期限内最多交付 1,080 kits。

建议　核实库存和备用通道。若期限不变，每日总能力至少需要 450 kits。总量约束只给出必要条件。

> 论文第 1 页　Summary We recommend plan Bay. All 1,800 kits will reach the clinic by the end of day four. The fleet is the only source of supplies. We assume every sailing is available.

> 论文第 2 页　4 Result Daily departures are constant. We conclude that no delivery deficit remains at the deadline, as shown in Figure 1.

### 2　比较计划成本与持续时间并测试丢失一天航行的情况（待核实）

> 题面第 1 页　2. Compare the plans on cost and duration. Test the decision under one lost sailing day.

本问的重点核验（论文第 3 页）　若两个目标都越小越好，且方案均可行，Cove 相对 Bay 的费用差 600 − 550 = 50 USD，工期差 4 − 4 = 0 days。至少一列的舍入区间有重叠，请核对未舍入值。

建议　核对服务水平、可靠性等其他目标，再判断是否应从有效前沿移除该方案。

> 论文第 3 页　Cove 550 4

> 论文第 3 页　All plans use the same fleet. The route names refer to the loading order. We report Bay as the unique least-cost option at the four-day deadline.

### 3　推荐计划并解释支持其可靠性的证据（需补证）

> 题面第 1 页　3. Recommend a plan to the clinic and explain what evidence supports its reliability.

能定位到相关表述。所选摘录不足以判断这项要求是否已完整回应。

建议　按题面逐个列出需要交付的决策、结果及其验证位置。

> 论文第 1 页　Summary We recommend plan Bay. All 1,800 kits will reach the clinic by the end of day four. The fleet is the only source of supplies. We assume every sailing is available.

> 论文第 3 页　7 Recommendation The clinic should adopt Bay. We expect the deadline to hold even if one full sailing day is lost. Our tests establish reliability in all weather.

## 逐项复核

### 条件结论 · 按每日上限，计划期限内无法交足

第 2 页

若无期初存量和其他渠道，按整日与整数件计，360 × 4 = 1,440 kits，目标 1,800 kits，差 360 kits。最短工期下界为 ⌈1,800 ÷ 360⌉ = 5 天。若停运一天，原期限内最多交付 1,080 kits。

> 读数与定位　Delivery target: 1,800 kits \| Daily capacity: 360 kits/day \| Planned duration: 4 days

核实库存和备用通道。若期限不变，每日总能力至少需要 450 kits。总量约束只给出必要条件。

### 待核实 · 测试集可能同时用于选参与最终评估

第 3 页

在同一批数据上挑出表现最好的参数，再用这批数据报告误差，会把选择过程带来的偶然优势计入成绩。

> 读数与定位　We selected the penalty parameter by minimizing error on the test set. We used the same test set to report an unbiased final forecast error

列出调参集与最终测试集的样本编号。冻结参数后，在未参与选择的数据上重算误差，并与现值对照。

### 待核实 · 相对变化率有疑点

第 1 页

由 800.00 到 600.00，用起点作分母，幅度约 25.00000%，文中为 30%。

> 读数与定位　fell from 800.00 to 600.00, a decrease of 30%

请核对是否使用了同一分母，区分相对变化与百分点。

### 待核实 · 按表中费用和工期，Cove 优于 Bay

第 3 页

若两个目标都越小越好，且方案均可行，Cove 相对 Bay 的费用差 600 − 550 = 50 USD，工期差 4 − 4 = 0 days。至少一列的舍入区间有重叠，请核对未舍入值。

> 读数与定位　Plan Cost (USD) Duration (days) \| Cove 550 4 \| Bay 600 4

核对服务水平、可靠性等其他目标，再判断是否应从有效前沿移除该方案。

### 复算相容 · 单行算式未排除舍入

第 2 页

中心值为 360.00，原式为 360.0。

> 读数与定位　120.0 \* 3.0 = 360.0

区间重叠只表示相容。

### 复算相容 · 计数占比相容

第 3 页

32 ÷ 40 × 100% = 80%，显示 80%。

> 读数与定位　32 of 40 crossings (80%)

核查分母是否为实际有效样本量。

## 原页图表复核

表格文字层复核使用印刷值直接比较。其他记录来自模型读图，数值和单位需与原页比对。

### 第 2 页　Figure 1: Cumulative deliveries under the recommended plan (kits)（图像线索）

柱状图显示4天累计交付量分别为360、720、1080、1440，目标1800未达成。

复核　为何4天累计仅1440，是否受天气限制？

### 第 3 页　Table 1: Operating plans before weather disruptions.（表格文字层复核）

按印刷值，费用最低为 Cape（510 USD），工期最短为 Bay、Cove（4 days）。各方案的费用与工期依次为 Bay（600 USD，4 days），Cove（550 USD，4 days），Cape（510 USD，6 days）。

复核　按表中费用和工期，Cove 优于 Bay。请检查两者是否存在表外的可行性或服务水平差异。

## 模拟评委与答辩

### 建模

原文将装卸视为瞬时且每船每日仅单程，这简化了现实中的排队与时间损耗，导致在高峰时段或拥堵场景下模型解可能严重低估总费用。

答辩追问　若装卸存在非零耗时且每日允许多轮往返，该模型在保持计算效率的同时，如何量化由此产生的额外成本？

建议　在保留单程假设以维持计算效率的前提下，增加一个‘有效时间窗口’参数，用于在解后阶段对装卸耗时进行线性修正。

> 论文第 1 页　1 Scope and assumptions The clinic starts with zero inventory. Each kit is indivisible. We treat loading and unloading as instantaneous. All three vessels make exactly one trip per day.

> 论文第 1 页　Each vessel carries at most 120 kits. The optimization minimizes the total fee, subject to a fixed fleet capacity and the clinic’s deadline.

### 创新

原文声称通过按成本排序替代固定航次顺序实现了成本降低，但需验证该排序规则在船舶动态调度或成本参数波动时的适用边界，以及该改进相对于随机航次顺序的增量收益。

答辩追问　决策者能否在成本参数存在不确定性或船舶数量增加时，直接照搬该固定排序规则而不引入动态调整机制？

建议　补充对比随机航次顺序的基线结果，并量化该排序规则在成本参数波动下的鲁棒性。

> 论文第 1 页　2 Baseline The baseline uses a fixed sailing order. The proposed rule sorts vessels by cost.

> 论文第 1 页　Both methods use the same three vessels. We report a reduction in cost.

### 论证

原文声称通过最小化测试集误差选择惩罚参数并复用该测试集报告无偏预报误差，但测试集复用会导致评估偏差，且仅用平静天气数据可能无法代表实际复杂工况。

答辩追问　若将测试集用于模型选择与性能评估，如何证明该策略未因过拟合测试集分布而高估模型泛化能力？

建议　建议将测试集仅用于最终误差报告，而使用独立验证集或交叉验证来评估惩罚参数的选择稳定性。

> 论文第 3 页　6 Validation We selected the penalty parameter by minimizing error on the test set. We used the same test set to report an unbiased final forecast error.

> 论文第 3 页　Across 40 trials, 32 of 40 crossings (80%) were on time. All calibration records are from calm days.

### 表达

仅就所引摘录而言，原文声称通过优化装载规则减少行程次数，建议风暴期间仍采用该时刻表，但仅基于“减少行程”这一单一指标，未说明该规则在极端天气下对响应时间、车辆可用性或供应链中断的鲁棒性影响。

答辩追问　若风暴导致部分航线不可用或装载效率下降，该优化规则是否仍能确保 1,800 套物资在第四天末送达，还是仅适用于理想航行条件？

建议　补充说明该装载规则在风暴场景下的具体约束条件（如航线中断概率、车辆滞留时间）及对应的最坏情况保障机制。

> 论文第 1 页　Summary We recommend plan Bay. All 1,800 kits will reach the clinic by the end of day four. The fleet is the only source of supplies. We assume every sailing is available.

> 论文第 1 页　Our optimized loading rule reduces trips compared with the baseline. We therefore recommend this timetable even during a storm.

## 逐页索引

| PDF 页 | 可读字符 | 标题或主题线索 | 图号 | 表号 | 公式编号 |
|---:|---:|---|---|---|---|
| 1 | 842 | Summary | — | — | — |
| 2 | 451 | 约束、对照、建议 | 1 | — | — |
| 3 | 715 | 验证、建议 | — | 1 | — |

## 版本核对

论文 SHA-256　32b8dd37ed96265b3ed8488db1bb615c85e5340ea0ad05dd44bca90c335f937c

题面 SHA-256　206a9ee345a5365d23101cf7041e9a12234a20742ced0f28f0b9aff18712a4b7
