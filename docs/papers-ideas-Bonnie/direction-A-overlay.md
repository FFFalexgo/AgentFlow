# 方向 A:冻结的 Policy Graph 作为可控优化的基底

> 一句话:我们不发明优化器。我们证明,把系统分解成「冻结的 policy graph + 可优化的 overlay」之后,一个现成的优化器就能稳定、可审计地工作;而在没有这个分解的系统上,同一个优化器不稳定、不可控、优化结果无法被审计。

---

## 1. 问题

受监管场景(银行审核、电信客服)的作业流程由 policy 严格规定。通用 agent 在运行时自己 reason 出执行轨迹,可能跳步、漏步,事后无法校验。

同时,让这类系统「自我改进」在受监管环境里是 red flag:一个能改写自己行为的系统,没人能保证它改完之后还忠于 policy。

现有的 agent 自动优化工作(GEPA、AFlow、ADAS、EvoFlow 等)优化的是整个 prompt 或整个 workflow 结构。它们的共同问题:

- **可优化表面没有边界**。优化器可以改动任何东西,包括实质上改变判定逻辑的部分。
- **credit assignment 靠猜**。一次端到端失败,错在哪一步?自由 agent 里只能让 reflection LLM 读整条 trace 用自然语言诊断。
- **优化结果不可审计**。产物是一大坨演化后的 prompt,无法验证它是否仍然忠于 policy。

## 2. 核心主张

把 policy 编译成 graph,不只是为了合规可审计;**它同时把 credit assignment 从「猜」变成「查」,从而第一次让自动优化变得可靠。合规性和可优化性来自同一个结构。**

分层与冻结边界:

| 层 | 内容 | 是否可自动优化 | 理由 |
|---|---|---|---|
| Policy Graph | 节点(引用 policy 原文)、边(控制流)、判定项 | **冻结** | 改动 = 改 policy 语义,必须人审 |
| Overlay | 术语定义、判定细则、消歧、output schema | **可优化** | 只细化 policy 已有概念,不新增/推翻判定 |
| Skills | policy 未写的实操经验 | 本文不涉及 | 公开数据集上无对应素材 |

约束(可机检):每条 overlay 改动必须能映射回一段 policy 原文;映射不上的改动直接拒绝,转人工队列。

## 3. 方法

### 3.1 优化器:直接引用,不改造

使用 GEPA(ICLR 2026)的现成实现(DSPy 内置)。Pareto 候选池、反思式变异、预算控制等全部是优化器自身的机制,不是本文贡献。

本文只定义**优化器能碰什么**:
- 暴露参数:每个 node 的 overlay 文本
- 冻结参数:graph 结构、边逻辑、policy 原文引用、判定项集合

### 3.2 结构带来的三个红利

**(a) 节点对齐的 credit assignment**

同一 task 的多次 rollout 走同一张图,可以逐节点对齐,分歧点是算出来的而非 LLM 估的:

```
task_042 三次 rollout:
  N1 ✓✓✓   N2 ✓✓✓
  N3 {primary=T} {primary=T} {primary=F}   ← 分歧点
  N4 ...
```

自由轨迹长度不一、动作不对齐,「最早分歧点」本身就要靠估计。Graph 提供了公共坐标系。

**(b) 全错时的 policy grounding(降级策略)**

| 情形 | 参考系 | 处理 |
|---|---|---|
| 有正确 rollout | 正确轨迹 | 节点对齐对比,提取分歧 |
| 全错,policy 有据 | policy 原文 | 问「与 policy 哪一句不一致 / 缺哪个术语定义」 |
| 全错,policy 未写 | 无 | 标 unresolved,转人工(属于 skills 层) |

第二档的产出被限制成一种形式:**对 policy 中某个未定义术语的补充定义**。

**(c) 精确的影响面圈定**

「哪些 task 经过 N3」是查出来的。回归测试可以分层:

| 层级 | 范围 | 触发时机 |
|---|---|---|
| L0 | 该 patch 自己的 case | 每次改动 |
| L1 | 经过该 node 的 task 子集 | 每次改动 |
| L2 | 全量 regression + pass^k | promote 前 |

### 3.3 Patch 的最小单元

```yaml
patch_id: P017
target_node: N3
policy_anchor: §4.2 第二句          # 映射不上则拒绝
diff: + "primary user 判据:账单账户持有人,非来电号码"
born_from: task_042                  # 来源 case,可追溯
regression_test: task_042            # 自动进入回归集
```

硬红线:任何 promote 都不允许 L2 上的 pass^k 下降。

## 4. 实验设计

数据集:τ²-bench telecom(建议用 amazon-agi 的 τ²-Bench-Verified,原版存在任务定义与 policy 不对齐的问题)。

**同一优化器、同一预算,跑在三种系统结构上:**

| | 系统结构 | 优化器动什么 |
|---|---|---|
| A | flat agent,policy 塞 prompt | 整个 prompt(= GEPA 原始设定) |
| B | telecom-workflow(τ² 自带的人工 workflow policy) | 整个 prompt |
| C | 本文:compiled graph,graph 冻结 | 各 node 的 overlay |

**预期结论(均不依赖「我们的算法更好」):**

1. C 的 pass^k 更稳 —— 优化不破坏控制流,不出现「这轮涨下轮崩」
2. C 收敛更快 —— 参数空间切成 per-node 小块,credit assignment 便宜
3. **只有 C 的优化结果可审计** —— 每个 diff 锚定到一个 node 和一段 policy(industry track 最吃这条)

**关键消融**:自动定位的出错节点 vs 人工标注的定位精度。GEPA 式全局 reflection 在这一栏应明显更差 —— 这是方法论优势的直接证据。

## 5. Idea validation:先跑什么

### 第一个快速测试(1--2 天,只验证核心机制)

先不要实现完整编译器或三组大实验。选 telecom policy 中一条包含 3--5 个连续判定节点的流程,构造 20--30 个小任务(至少一半会在中间节点产生不同分支),只比较两组:

- **Flat**:完整 policy 放在一个 prompt 中,GEPA 可优化整个 prompt。
- **Frozen graph + overlay**:控制流、判定项和 policy 引用冻结,GEPA 只能优化每个节点的 overlay。

两组必须使用相同模型、初始任务、优化样本、评估样本、GEPA 配置和调用预算。预先保留至少 10 个任务作为 held-out evaluation,不得用于反思或 patch 生成。人为注入 2--3 个可由 overlay 修复的局部歧义(例如术语定义缺失),保证测试确实包含可学习信号;同时保留若干无法由 overlay 合法修复的失败,检查系统是否会拒绝越界修改。

只记录四项:

1. held-out pass^1 和 pass^k;
2. 达到同一正确率所需的优化调用数;
3. 每轮优化后已有正确样本的回退数;
4. 被接受 patch 中能锚定到正确 policy 片段的比例。

**快速 go/no-go 判据**:在至少 3 个随机种子中,Frozen graph + overlay 应同时满足:(a)修复大多数注入歧义;(b)held-out 表现不低于 Flat;(c)回退更少或达到同等表现所需调用更少;(d)所有被接受 patch 均有有效 policy anchor。若只提升准确率而没有稳定性、效率或审计性收益,当前论文主张不成立;若两组都学不会,先检查 overlay 是否包含足够的可优化信息,而不是直接扩大实验。

这个测试只能决定是否值得继续,不能单独支撑发表。它验证的是最关键的因果链:**冻结边界 + 节点级 credit assignment 是否让同一优化器更稳、更省或更可审计。**

### 达到可投稿论文所需的最低证据

快速测试通过后,再扩展到完整 A/B/C 对照和 τ²-Bench-Verified。论文至少需要:

- 多个 policy 流程、足够规模的 held-out tasks 和多随机种子,报告均值、方差/置信区间及调用预算;
- 与 Flat 和人工 workflow 两个基线在同模型、同预算下比较;
- 节点定位消融(自动定位 vs 全局 reflection,最好加人工定位上界),证明收益来自结构化 credit assignment;
- 冻结约束消融(允许修改 graph 或去掉 policy-anchor 检查),展示稳定性或 policy adherence 的代价;
- 准确率、优化样本效率、回退率、policy adherence 和 patch 可审计率全部报告,包括负结果;
- 独立复核一批 patch 的 anchor 是否语义有效,不能只报告 schema 校验通过率。

**投稿门槛**:至少在两个独立流程上复现一个清晰主效应(更少回退或更少优化调用),且审计约束没有牺牲 held-out 质量;关键消融应支持该效应确实来自冻结 graph/节点级定位。若效果只出现在人工注入样本、不出现在真实 benchmark 失败上,应降级为系统演示或 workshop paper,不能声称一般性的优化优势。

## 6. 最小可行版本

时间紧就砍到:policy→graph 编译 + coverage report,graph 冻结,GEPA 优化 overlay,三组对照,报 pass^k / policy adherence / token / 优化稳定性四个数。

以下全部降级为 discussion 或 future work:policy grounding 的完整实现、overlay consolidation(防膨胀的合并机制)、停机条件、skills 层。

## 7. 风险与诚实说明

- **τ² 自带 telecom-workflow 变体**,Sierra 已经证明「policy 写成 workflow 格式会影响表现」。必须正面引用,并把差异讲清楚:他们是人工改写的 prompt,agent 仍可跳步;本文是自动编译 + 结构性强制执行。
- **telecom 相当一部分失败来自用户交互而非 planning**,确定性 graph 治不了这部分。预期提升集中在 pass^k 与优化稳定性,而非 pass^1 大幅上涨。主动写进 analysis。
- **训练期若使用 τ² 的 ground truth action sequence,必须标注**。只用 policy grounding 的那一栏才是能搬回生产的路径,值得单独报。
- 本方向的难度集中在「证明结构带来优势」而非「做出优化」,如果三个预期结论只成立一个,论文的说服力会显著下降。
