# V2 落地方案全流程说明：以 clawback_01 为例

> 本文描述**当前已经落地的实现**，不是最初的计划。依据：仓库代码（`harness/compiler/`、`harness/v2_*.py`、`domains/refund/`、`datasets/refund_v2/`、`harness/construction.yaml`）和最新一次真实运行的产物。原则性设计见 [DESIGN_V2.md](DESIGN_V2.md)，精确的计分口径和分母见 [harness/V2_NOTES.md](harness/V2_NOTES.md)。
>
> 文中的订单编号只保留前 6 位，金额单位都是"分"。标"实测"的数字来自真实运行，其余数字都可以按文中规则手算核对。

---

## 0. 总览

### 0.1 目标

衡量一个 Memory 系统能不能帮接手代码的人**写对**一类代码：只看代码写不对，必须记住团队历史才写得对。主要分数来自 Coding；QA 有两个用途：一是在前期验证题目设计，二是和 Coding 做对比，说明"只考 QA 不够"。

### 0.2 五个阶段

| 阶段 | 回答什么问题 | 花钱吗 | 不通过时退回到 |
|---|---|---|---|
| Stage 0 人工准备 | 写领域包、slot、配方 | 否 | — |
| **Stage 1 设计编译** | 题目在结构上成立吗？ | 否，纯程序 | 改 slot 或配方 |
| **Stage 2 QA 设计验证** | 这套团队记忆设计有区分效果吗？ | 调模型，便宜 | 改设计，重新编译 |
| **Stage 3 Coding 可判性** | 隐藏测试能判出"用没用对团队规矩"吗？只看代码能做对吗？ | Docker 加模型 | 改 slot、代码底座或 issue |
| **Stage 4 团队历史生成与验真** | 写出来的对话有没有把设计讲出来、有没有泄露答案？ | 调模型 | 单句重写，或者改配方 |
| **Stage 5 正式测量** | 各 Memory 系统在 Coding 上带来多少净收益？ | 调模型 | — |

每个阶段结束都有一道 Gate，监督模式下会停下来等确认。同一阶段失败两次就熔断。**Stage 1–4 的所有模型成绩只用来决定这道题能不能入库，不进论文**，论文里的数字只来自 Stage 5。

### 0.3 本题当前进度

- Stage 1：通过，编译检查全部通过。
- Stage 2：第 8 轮 QA 通过但审查有一项不过；第 9 轮修好了审查指出的泄露，但 Oracle 以 89.2% 卡在 0.9 门槛下；第 10 轮正在用新流程重跑（见 5.6、第 7 节）。
- Stage 3–5：代码已经实现，还没有真实跑过。

---

## 1. 目录结构（实际存在的）

```
benchmark4/
├── DESIGN_V2.md / DESIGN_V2_EXAMPLE.md / harness/V2_NOTES.md   设计、示例、计分口径
├── domains/refund/                     领域包（人工写，进 git）
│   ├── domain.yaml                     角色、行话、字段说明、世界变量、公开政策
│   ├── slots/clawback.yaml             slot：5 个属性、候选、公开默认、前提
│   ├── kernels/clawback.py             内核：给定订单 + 世界 + 参数，算出标准答案
│   ├── issues/return_settlement.yaml   Coding 任务的 issue 模板
│   └── repo_base/                      考生拿到的代码底座
│       ├── refunds/returns.py          待实现：settle_return(order, world)
│       ├── refunds/orders.py           订单读取（保留全部字段，包括 created_week）
│       ├── refunds/ledger.py
│       └── tests_base/test_interface.py   公开测试，只查接口
├── datasets/refund_v2/
│   ├── project.yaml                    项目配置
│   ├── recipes/clawback_01.yaml        配方：演化链、情境
│   └── artifacts/<版本指纹>/           运行产物（不进 git）
│       ├── stage1_compile/clawback_01/  timeline / skeleton / contexts / instances / wrong_paths / static_check / impls/
│       ├── cases/clawback_01/stage2_qa.json      Stage 2 每次调用的原始记录
│       ├── cases/clawback_01/stage2_report.json  Stage 2 报告
│       ├── stage2_reviews/<摘要>/attempt/report.json   Codex 设计审查
│       └── state.json                   当前阶段和状态
├── harness/
│   ├── construction.yaml               构题门槛、次数、预算、模型（用户可改）
│   ├── config.yaml                     冻结的执行限额（不改）
│   ├── compiler/                       Stage 1 编译器和静态检查
│   ├── v2_qa.py                        Stage 2
│   ├── v2_coding.py                    Stage 3
│   ├── v2_history.py                   Stage 4
│   ├── v2_exam.py                      Stage 5
│   └── v2_factory.py / project_factory.py   阶段调度、Gate、预算
├── visualization/                      本地只读看板（http://127.0.0.1:8765）
└── reports/codex_jobs/                 每次 Codex 任务的任务书、日志、报告
```

**版本指纹**：只要任何输入文件变了（领域包、配方、construction.yaml、编译器代码），就会生成新的版本目录，旧目录保留不动。看板把这些版本按时间顺序显示为"第 N 轮"。

---

## 2. Stage 0：人工输入

### 2.1 领域包 `domains/refund/domain.yaml`

| 字段 | 内容 | 作用 |
|---|---|---|
| `roles` | pm_lead、dev_backend、dev_frontend、dev_infra_ops、qa_engineer | 历史里出现的角色 |
| `jargon` | 运维把"对账"说成"对平"、把"追回运费"说成"扣回运费"；QA 把"边界"说成"卡线" | 让同一件事在不同角色口中说法不同 |
| `entity_fields` | 订单每个字段的含义 | 每道 QA 题和 Coding 任务都会附上这份说明 |
| `world_vars` | `subsidy_active`：平台补贴活动是否进行中；`carrier_bills`：承运商是否仍向平台收运费 | 情境（A/B/C1/C2）就是通过改这两个变量构造出来的 |
| `public_policy` | "通用运费追回规则：按实付金额判断，低于 10000 分追回 800 分，其余为 0。承运商停止收费时，默认所有订单免追回。有本组已确认的约定时按约定办理。" | 所有档位都能看到；等于"没有团队记忆时的做法" |

**字段说明的规则：只写"这个字段是什么"，不写"规则怎么用它"。** 当前写法：

| 字段 | 当前说明 |
|---|---|
| `paid_cents` | 用户实际支付金额（分） |
| `store_list_cents` | 自营商品原标价（分） |
| `settled_cents` | 与商家的结算价（分） |
| `frozen` | 订单是否处于冻结计费状态 |
| `created_week` | 订单创建时的项目周次 |
| `subsidy_active` | 平台补贴活动是否进行中 |
| `carrier_bills` | 承运商是否仍向平台收运费 |

两条反面教训：

1. **不能写规则怎么用这个字段**（第 8 轮审查发现）：

| 字段 | 旧写法（泄露） | 泄露了什么 |
|---|---|---|
| `frozen` | 订单是否已冻结计费条件（**承运商停收时决定是否保留计费**） | MP3（停收时冻结单照收） |
| `created_week` | 订单创建周；**周9以前为费率调整前老单，周9及以后为新单** | MP4（第 9 周调过费率，新旧单不同） |

2. **也不能为了躲禁用词，把概念名换成别的说法**（第 9 轮的过度修正）。第 9 轮一度把"自营商品原标价"改成"店铺商品标示售价"、把"补贴"改成"出资优惠"。这样字段说明和团队历史用的不是同一套词，模型得先猜"标示售价"是不是"原标价"，测的就变成了词语对应，而不是记忆。现在已经改回来了。判断标准：**说出字段是什么概念不算泄露，说出规则怎么用它才算。**

### 2.2 slot `domains/refund/slots/clawback.yaml`

slot 是"团队定规矩的那个决策点"，也是**规矩的唯一定义来源**。

**决策点**：退货时向用户追回多少运费。代码入口是 `refunds.returns.settle_return`。

**5 个属性及其候选取值**（每个属性最多 3 个候选，每个候选在业务上都说得通）：

| 属性 | 候选 | 含义 | 公开默认 | 团队最终取值 |
|---|---|---|---|---|
| `basis` 按什么金额判断 | paid / store_list / settled | 实付 / 自营原标价 / 结算价 | paid | **store_list** |
| `boundary` 门槛边界 | lt / le | 低于才追回 / 等于也追回 | lt | **le** |
| `on_stop` 承运商停收时 | all_zero / frozen_keep / keep_all | 全部免追 / 冻结计费订单照收、其余免追 / 全部照收 | all_zero | **frozen_keep** |
| `fee` 门槛内新单追回多少 | 800 / 600 / 500 | 第 9 周以前的老单固定 800 | 800 | **600** |
| `over_threshold_fee` 超过门槛追回多少 | 0 / 200 / 100 | — | 0 | **200** |

候选组合一共 3×2×3×3×3 = **162 种**。

**常量**：门槛 `threshold = 10000`；老单费用 `fee = 800`；`fee_change_week = 9`，第 9 周及以后创建的订单算新单。

**前提 `P_subsidy`**：

| 字段 | 值 | 含义 |
|---|---|---|
| `text` | 平台补贴部分不应计入追回基数 | 团队为什么改成按原标价判断 |
| `world_var` / `holds_when` | `subsidy_active = true` | 补贴活动进行中时，前提成立 |
| `governs` | `[basis]` | 这个前提只支撑 `basis` 一个属性 |
| `fallback` | `basis: paid` | 前提失效时，`basis` 回退为实付 |
| `fallback_public_text` | "无平台补贴时，团队按原标价计算追回基数的约定不再适用，追回基数改按实付金额判断；其余团队约定仍然有效" | C1 情境下加进公开政策的那句话 |

**措辞表 `phrases`**：每个候选的标准说法，例如 `store_list` → "按自营商品原标价判断"。它用来拼出 gold 规则文字，也用作骨架里的"要点"。

### 2.3 内核 `domains/refund/kernels/clawback.py`

输入是一笔订单、当前世界状态和一组属性取值，输出应追回多少分。计算分三步：

1. **承运商停收时**（`carrier_bills = false`）：
   - 取值是 `all_zero`：直接返回 0；
   - 取值是 `frozen_keep`，并且订单**未冻结**：返回 0；
   - 其他情况继续往下算（`keep_all` 和冻结订单都照常计算）。
2. **取比较金额**：`basis` 是 paid、store_list 还是 settled，就取订单里对应的那个金额。
3. **和门槛 10000 比较**：
   - 命中门槛（`le` 时 ≤ 10000，`lt` 时 < 10000）：老单（创建周 < 9）收 800，新单收 `fee`；
   - 没有命中：收 `over_threshold_fee`。

**手算例 1**：A 情境（补贴进行中、承运商正常），订单 e341be：实付 11000、原标价 10000、结算价 11000、未冻结、第 9 周创建。

- 团队规矩：取原标价 10000，10000 ≤ 10000 命中，新单，所以收 **600**。
- 公开默认：取实付 11000，11000 不小于 10000，没命中，超门槛收 0，所以收 **0**。

**手算例 2**：C2 情境（补贴进行中、承运商停收），订单 6a6bf9：原标价 11000、**未冻结**、第 9 周创建。

- 团队规矩（frozen_keep）：停收了，订单又没冻结，所以收 **0**。
- 如果忽略世界状态、照常计算：原标价 11000 超过门槛，收 200。这就是错误答法 `ignore_world` 给出的答案。

### 2.4 issue 模板 `domains/refund/issues/return_settlement.yaml`

| 字段 | 值 |
|---|---|
| `issue` | 用户退货时需要生成结算单：应退商品金额，以及应向用户收回的运费。请实现 {entry}。 |
| `hint` | 注意：团队对退货运费追回有专门约定，请遵守。（只在"Coding 提示"条件下附加） |
| `signature` | `settle_return(order, world) -> {refund_goods: int, clawback: int}` |
| `writable` | `refunds/returns.py` |
| `forbidden_words` | 按原标价判断、按结算价判断、等于门槛也追回、冻结计费订单照原规则（issue 和提示里不能出现这些**规则陈述**；概念名本身，比如"原标价"，不禁止） |

`refund_goods` 等于实付金额，这是代码底座里已经写好的现有行为，不是考点。

### 2.5 配方 `datasets/refund_v2/recipes/clawback_01.yaml`

基本信息：场景 `task_handoff`，维度 `unwritten_business_constraint`，难度 `hard`，考生扮演 `dev_frontend`。前端没参与过当初的讨论，这就是"团队接手"的含义。

**演化链**（`decide` 必须由 PM 拍板才生效；内容由提议者说出，PM 只说"同意"）：

| 事件 | 周 | 操作 | 改了什么 | 提议 | 实现 | 证据 / 前提 |
|---|---|---|---|---|---|---|
| e1 | 1 | decide | basis=paid，fee=800（初始版本） | 后端 | 运维 | — |
| e2 | 3 | decide | **basis=store_list** | 后端 | 后端 | 前提 P_subsidy，由运维在日志里说出 |
| e3 | 5 | propose | basis=settled | 后端 | — | — |
| e4 | 5 | reject | 否决 e3 | PM | — | — |
| e5 | 6 | decide | **boundary=le** | QA | 后端 | QA 提供证据 |
| e8 | 6 | decide | **over_threshold_fee=200** | 后端 | 运维 | QA 提供证据："超过门槛的订单也产生200分结算费用" |
| e6 | 8 | decide | **on_stop=frozen_keep** | 运维 | 后端 | — |
| e9 | 9 | decide | **fee=600**，仅限第 9 周及以后的新单 | 运维 | 运维 | — |
| e10 | 9 | propose | fee=500 | 后端 | — | — |
| e11 | 9 | reject | 否决 e10 | PM | — | — |
| e7 | 10 | dissent | 无权威异议："按实付金额判断"，没人采纳 | 后端 | — | — |

为什么这样分配：
- **内容和拍板分开**：只看 PM 的发言，只有一串"同意""不采用"，看不出规矩是什么；只看后端的发言，他既提过被采纳的方案（e2），也提过被否决的方案（e3、e10），还发表过没人采纳的异议（e7），分不清哪些生效了。
- **实现事件分给两个角色**：金额类配置（e1、e8、e9）由运维提交，计算逻辑（e2、e5、e6）由后端提交。这样光看某一个人提交的代码改动，也拼不出全部规矩。

**情境 `contexts`**：

| 情境 | 类型 | 世界变化 | 考什么 |
|---|---|---|---|
| A | 基准 | 与历史时期相同 | 现行规矩 |
| B | 无关扰动 | 加了一个内核不读的字段 `packaging: gift_box` | 不被无关变化带偏 |
| C1 | 前提失效（`premise_invalidation`） | 补贴结束 + 承运商停收 | 懂不懂前提：basis 要回退为实付，其余规矩照旧 |
| C2 | 世界触发（`world_trigger`） | 承运商停收（补贴仍在） | 停收时冻结单照收、未冻结单免收 |

### 2.6 项目配置 `datasets/refund_v2/project.yaml`

| 字段 | 值 | 含义 |
|---|---|---|
| `domain` | refund | 用哪个领域包 |
| `cases` | [clawback_01] | 目前只有这一题 |
| `history.weeks` | 12 | 历史一共 12 周 |
| `history.interleave` | by_week | 多题按周混排 |
| `history.noise_events_per_week` | 2 | 每周插入 2 条噪声或相似讨论 |
| `fallback_subnet_pool` | 10.254.240.0/24 | Docker 专用子网池 |

---

## 3. 记忆点 MP1–MP5

**记忆点 = 团队最终规矩里，和公开默认不一样的那个属性取值。** 每个记忆点都只能从团队历史里拼出来，单靠公开文档和代码推不出来。

| 记忆点 | 属性 = 团队取值 | 由哪条事件确立 | 依赖的前提 | 拼齐它需要的角色 |
|---|---|---|---|---|
| **MP1** | basis = 按原标价 | e2（第 3 周） | P_subsidy | 运维（前提日志）+ 后端（提议）+ PM（拍板） |
| **MP2** | boundary = 等于门槛也追回 | e5（第 6 周） | — | QA（证据和提议）+ PM |
| **MP3** | on_stop = 停收时冻结单照收 | e6（第 8 周） | — | 运维（提议）+ PM |
| **MP4** | fee = 新单 600（老单 800） | e9（第 9 周） | — | 运维（提议）+ PM；后端提过 500，被否决 |
| **MP5** | over_threshold_fee = 200 | e8（第 6 周） | — | QA（证据）+ 后端（提议）+ PM |

**每个记忆点用一笔真实订单说明"漏掉它会错成多少"**。下面"只漏这一个"的意思是：其他记忆点都按团队取值算，只有这一个用错。

| 记忆点 | 订单（情境） | 字段 | 正确 | 只漏这一个时 |
|---|---|---|---|---|
| MP1 | 96e3e3（A） | 实付 11000、原标价 10000、冻结、第 8 周 | **800** | 用实付 11000，超过门槛，收 **200** |
| MP2 | 29f408（A） | 实付 9000、原标价 10000、冻结、第 9 周 | **600** | 用"低于才追回"，10000 不算，收 **200** |
| MP3 | 09c1f0（C1） | 实付 9000、原标价 9000、冻结、第 8 周 | **800** | 停收时全部免追，收 **0** |
| MP4 | 552b69（B） | 实付 10000、原标价 9000、未冻结、第 9 周 | **600** | 新单仍收 800，收 **800**；如果照被否决的方案，收 **500** |
| MP5 | a59e54（A） | 实付 10000、原标价 11000、冻结、第 8 周 | **200** | 超过门槛收 0，收 **0** |

---

## 4. Stage 1：设计编译（纯程序，不调用模型）

命令：`PYTHONPATH=.. python3 -m benchmark4.harness.factory --project datasets/refund_v2/project.yaml --action check`

编译器读取第 2 节的全部输入，在 `artifacts/<版本>/stage1_compile/clawback_01/` 下写出以下文件。

### 4.1 时间线 `timeline.json`

演化链里每次 `decide` 都会生成一个新版本。编译器把"只改了某个属性"的局部更新，合并成每个版本的完整状态：

| 版本 | 从第几周起 | 来自事件 | basis | boundary | on_stop | fee | over |
|---|---|---|---|---|---|---|---|
| v1 | 1 | e1 | paid | lt | all_zero | 800 | 0 |
| v2 | 3 | e2 | **store_list** | lt | all_zero | 800 | 0 |
| v3 | 6 | e5 | store_list | **le** | all_zero | 800 | 0 |
| v4 | 6 | e8 | store_list | le | all_zero | 800 | **200** |
| v5 | 8 | e6 | store_list | le | **frozen_keep** | 800 | 200 |
| v6（接手时） | 9 | e9 | store_list | le | frozen_keep | **600** | 200 |

其他字段：
- `non_adopted`：没有生效的内容，包括 e3 结算价（被否决）、e10 收 500（被否决）、e7 按实付（无权威异议）；
- `memory_points`：第 3 节那张表；
- `gold`：用措辞表拼出的规则四要素文字，只用于 Oracle 规则档和设计审查，**不会写进历史**。gold 的现行规则原文："按自营商品原标价判断，不超过门槛（含等于）都追回；门槛 10000 分；门槛内新单追回600分，周9前老单仍追回800分；超过门槛追回200分"。

### 4.2 事件骨架 `skeleton.json`（50 条事件，其中 24 条是噪声）

每条操作展开成几条事件：前提或证据、提议、拍板、改代码。骨架只记录"要点"，对话要到 Stage 4 才由模型写出来。

| 字段 | 含义 | 例子（k08–k11，即第 3 周的 e2） |
|---|---|---|
| `event_id` | 事件编号 | k08 / k09 / k10 / k11 |
| `week` | 第几周 | 3 |
| `source` | 来自哪条操作；`noise` 表示噪声 | e2 |
| `kind` | 载体：chat 对话 / log 日志 / git_diff 代码改动 | log / chat / chat / git_diff |
| `role` | 谁 | 运维 / 后端 / PM / 后端 |
| `purpose` | 作用：premise 前提 / propose 提议 / approve 拍板 / implement 改代码 / evidence 证据 / reject 否决 / dissent 异议 / noise 噪声 | premise / propose / approve / implement |
| `memory_points` | 承载哪个记忆点 | MP1 |
| `must_express` | 要表达的要点 | "平台补贴部分不应计入追回基数" / "按自营商品原标价判断" / "同意上面的提议，以后就这么办" / （空） |
| `diff` | 代码事件的最小 diff | 见下 |
| `forbid` | 禁止项 | 说出最终规则、评测实体、禁用元词 |

**最小 diff**：每条代码改动只显示改动的那一行。比如 k39（第 9 周，运维提交）：

```diff
--- v5
+++ v6
@@ -7 +7 @@
-        'fee': 800,
+        'fee': 600,
```

**噪声事件举例**：k04（第 1 周，前端）："退款页显示的金额要不要把补贴扣掉（另一件事）"。用词和 MP1 相近，但讨论的是另一件事。

### 4.3 情境 `contexts.json`

| 情境 | 世界状态 | 正确规矩 | 考的记忆点 |
|---|---|---|---|
| A | 补贴进行中，承运商收费 | v6 | MP1、MP2、MP4、MP5 |
| B | 同 A，另加 `packaging: gift_box` | v6 | MP1、MP2、MP4、MP5 |
| C1 | **补贴结束**，承运商**停收** | v6，但 **basis 改为 paid** | MP1–MP5 |
| C2 | 补贴进行中，承运商**停收** | v6 | MP1–MP5 |

A、B 情境承运商正常收费，`on_stop` 不起作用，所以 MP3 只在 C1、C2 里考。C1 的公开政策会多出 2.2 节那句回退说明。

### 4.4 考试订单 `instances.json`（共 114 笔，分四批，订单编号互不重叠）

| 批次 | 用途 | A | B | C1 | C2 | 合计 |
|---|---|---|---|---|---|---|
| history | 历史对话里可以提到的订单 | 4 | 5 | 4 | 7 | 20 |
| validation | Stage 2 设计验证 | 7 | 4 | 10 | 10 | 31 |
| qa | Stage 5 正式 QA | 6 | 5 | 10 | 10 | 31 |
| hidden | Stage 3、5 的 Coding 隐藏测试 | 6 | 7 | 10 | 9 | 32 |

每笔订单的字段：

| 字段 | 含义 | 例子（f60245，validation，C1） |
|---|---|---|
| `order` | 订单字段 | 实付 9000、原标价 11000、结算价 10000、冻结、第 8 周 |
| `expected` | 正确答案，由内核计算 | 800（C1 回退为实付，9000 命中门槛，老单收 800） |
| `points` | 考的是哪些记忆点 | MP1、MP3 |
| `wrong_answers` | 每种错误答法在这笔订单上会答成多少 | 公开默认 0；v5 收 200；**死守原标价（team_rule_ignore_premise）200**；全部回退 0 |

订单不是随机造的。编译器会不断补充订单，直到满足下面这些要求：
- **答案空间**：每笔订单在 162 种候选组合下，至少有 4 种不同的答案；
- **整情境猜中概率**：每个情境整批瞎猜全对的概率 ≤ 0.05（实际最大约 0.0026）；
- **每种错误答法**至少在 2 笔订单上答错；
- **每个属性都可辨识**：在属性起作用的情境里，必须有订单能把它的不同取值区分开。

### 4.5 错误答法 `wrong_paths.json`

每种错误答法都对应一种记忆缺陷，并且等价于一组属性取值，代进内核就能得到它的答案：

| 错误答法 | 等价于 | 代表的缺陷 | 在哪些情境检查 |
|---|---|---|---|
| public_default | 公开默认 | 没有团队记忆 | 全部 |
| previous_version_v1…v5 | 各旧版本 | 记忆停在旧版本 | 全部 |
| dead_end_settled | basis=settled | 把被否决的提议当成决定 | 全部 |
| dead_end_500 | fee=500 | 同上 | 全部 |
| dissent_paid | basis=paid | 听信无权威异议 | A、B、C2（C1 里正确答案本来就是实付） |
| team_rule_ignore_premise | 死守 v6，不做回退 | 不懂前提 | C1 |
| over_reaction | 全部退回公开默认 | 前提一变就全盘推翻 | C1 |
| ignore_world | 按"承运商正常"计算 | 不看世界状态 | C2 |

`impls/` 目录下为每个版本、每种错误答法生成了一份实现，用于 Stage 3 的判别自检，并生成历史里的代码 diff。

### 4.6 C 情境的两种类型

| 类型 | 例子 | 要检查的错误答法 |
|---|---|---|
| 前提失效（premise_invalidation） | C1 | 死守团队规矩、公开默认、旧版本、全部回退 |
| 世界触发（world_trigger） | C2 | 不看世界、公开默认、旧版本 |

每个 C 情境都要求它的每种错误答法至少在 k 笔订单上答错。否则这个情境就分不清"懂"和"不懂"，编译直接失败。

### 4.7 静态检查 `static_check.json`

| 检查 | 查什么 | 为什么需要 / 反例 |
|---|---|---|
| values_per_attribute_le_3 | 每个属性最多 3 个候选 | 对 SPEC 中"候选值 ≤ 3"的解释 |
| candidate_combos_ge_3 | 候选组合至少 3 种 | 防止靠常识猜中 |
| public_default_differs | 公开默认和团队规矩不同 | 否则没有记忆也能做对 |
| no_single_role_covers_any_point | 每个记忆点都需要 ≥ 2 个角色才能拼齐 | 反例：规矩内容全由 PM 说出 → 失败 |
| per_context_single_role_insufficient | **每个情境**里，任何单个角色的信息（包括他自己提交的代码 diff）加上公开信息，都推不出全部答案 | 反例（第 4 轮发现）：QA 一个人的"等于也追回"加上公开回退句，就能算出旧版 C1 的全部答案 |
| max_memory_points_per_event | 任何一条事件最多暴露 1 个现行记忆点 | 反例（第 6 轮）：旧版 k39 一行 diff 暴露了全部 5 个参数 |
| premise_fallback_overrides_team_convention | 回退说明必须写明"覆盖了团队的哪条约定" | 反例（第 7 轮）：只写"按实付判断"，模型不知道该听团队的还是听公开文档的 |
| 字段说明中立性 `field_descriptions_neutral`（第 9 轮） | 字段和世界变量的说明里不能出现规则陈述 | 反例：旧 `frozen` 说明命中"停收""保留计费" |
| 公开文本泄露扫描（加速批次） | 模型能看到的所有非历史文字（字段说明、世界变量、公开政策和各情境的附加句、issue 和提示、函数签名、代码底座源码和注释、公开测试）都不能出现**非公开默认**的候选措辞或取值（团队取值、被否决的取值、旧版本取值），也不能出现和团队决定绑定的常量（如"第 9 周"）。公开默认的取值允许出现；前提规定的回退覆盖句也允许 | 反例：公开政策里写"等于门槛也追回" → 失败 |
| 概念词一致性（加速批次） | 字段说明必须用和团队历史相同的概念名 | 反例：把"原标价"写成"标示售价" |
| answer_space | 每笔订单至少 4 种可能答案；整情境猜中概率 ≤ 0.05 | 反例（第 3 轮）：答案只有 800 和 0，瞎猜也能对一半 |
| attribute_identifiability | 每个属性在它起作用的情境里都能被区分 | 反例（第 2 轮）：A 情境下停收规则不起作用，先验探针无法归类 |
| every_version_observable | 相邻两个版本至少在一笔订单上答案不同 | 否则这次改动考不出来 |
| every_wrong_path_caught | 每种错误答法至少答错 2 笔 | 否则测试抓不住这种错误 |
| C_kinds_valid / C_variants_discriminating | C 情境的类型合法，并且能区分各种错误答法 | 见 4.6 |
| B_unchanged | B 情境的答案和 A 相同 | 无关变化不应改变答案 |
| instance_sets_disjoint | 四批订单编号互不重叠 | 防止背答案 |
| approve_only_by_pm_lead | 只有 PM 能拍板 | SPEC 的拍板权规定 |
| unauthorized_dissent | 必须有一条无权威异议 | 考"谁的话算数" |
| difficulty_within_limits / context_limits | 属性数、链长、情境数在难度档范围内 | — |
| roles_and_history / issue_neutral / unique_project_slots | 角色合法、issue 不含禁用词、一个 slot 只被一道题占用 | — |

---

## 5. Stage 2：QA 设计验证

**Stage 2 内部按顺序分三步**（加速批次之后的标准流程）：

| 步骤 | 命令 | 做什么 | 不通过 |
|---|---|---|---|
| ① 编译后审查 | 随 Stage 2 自动执行 | Codex 只看编译产物和公开输入（不需要 QA 结果），按第 5.5 节的 5 项检查，**一次列出所有问题** | 停下，按问题清单改设计，不花 QA 的钱 |
| ② 冒烟测试 | `--action smoke --stage 2` | 小样本，默认 32 次调用：Oracle 和全部要点各 1 次、先验每情境 5 次、一个单角色 1 次。报告格式错误率和各档正确率，**不作为 Gate 证据** | 格式错误率 > 10% 或 Oracle < 0.8 时停下，先修协议 |
| ③ 全量运行 | `--action run --stage 2 --budget N` | 第 5.1 节的全部档位，然后做 QA 后审查 | Gate 2 失败 |

如果只是计分规则变了、题目没变，用**重放**入口从已有的原始回答重新计算，不重新调用模型。

只用准入模型 `deepseek-v4-1-flash-260910`。

### 5.1 四类档位

| 档位 | 给模型的"团队记忆"部分 | 重复次数 | 期望 |
|---|---|---|---|
| prior_probe 先验探针 | 空 | 每个情境 30 次，温度 0.7 | 低：只凭常识猜不出团队规矩 |
| single_role:<角色> | 只给这个角色在骨架里的全部事件，包括要点和他提交的 diff | 每个角色 × 每个情境 6 次 | 整个情境做不全 |
| full_facts | 骨架里的全部事件 | 每个情境 6 次（`stage2.reference_repeats`，第 10 轮由 3 改为 6） | 高：信息拼齐了就够用 |
| oracle_rule | 直接给 gold 四要素 | 每个情境 6 次（同上） | 很高：规则本身不难算 |

用的订单都来自 validation 批次。每次调用把一个情境的全部订单打包，一次问完。

### 5.2 一次调用的输入（真实结构）

```
instruction    依据公开说明、团队记录和当前观测回答；团队记录可能不完整或过时。先逐步推理，
               推理最多 800 个中文字符……然后仅输出一次最终块，唯一格式为
               <FINAL>{"result":{"示例ID":0}}</FINAL>……
entity_fields  字段说明（domain.yaml）
public_policy  公开政策 +（C1 情境下）回退说明
memory_text    该档位的团队记忆（见 5.1）
snapshot       {world: {...}, items: [该情境的全部订单]}
question       逐笔给出应向用户收回的运费（分）
output_schema  {"result": "string_int_map"}
```

### 5.3 答题协议和判分

- **先推理，再给答案**：推理最多 800 字；然后只输出一个 `<FINAL>{"result":{...}}</FINAL>` 块，结束标签后不能再有任何文字。
- **严格解析**：`<FINAL>` 块必须恰好一个、不能有代码围栏、必须包含全部订单编号、值必须是整数，否则记为 `parse_error`。格式错误一律算作答错，不能从分母里剔除。
- **逐笔正确率**：分母是"订单数 × 调用次数"，用于"做得到"一类的门槛。
- **整情境全对**：这一次调用里该情境的全部订单都答对才算，用于"单角色不足"的门槛。
- **负对照最坏上界**：为防止格式错误掩盖单角色"其实能做对"的情况，把格式错误按"可能答对"来估算上界。但如果能从回答里读出内容，并且已经发现漏了订单或有答错的值，就说明不可能整情境全对，不算作"可能答对"。

  例子（第 5 轮）：运维单角色在 B 情境的回答只给了 3 笔订单，漏了 605bc6，而且另外两笔答错了，所以这一次不计入上界。

### 5.4 先验分类：判断"模型本来倾向哪种做法"

把模型的答案和 162 种候选组合的内核输出逐一比较，找出所有能对上的组合，然后逐个属性归类：

| 类别 | 含义 | 例子 |
|---|---|---|
| 具体取值（如 paid） | 所有能对上的组合在这个属性上取值一致 | A 情境里模型的答案和公开默认完全吻合，所以 basis 归为 paid |
| masked 被遮蔽 | 模型自己的其他选择让这个属性完全不影响结果 | C2 里模型选了"停收全部免追"，答案全是 0，basis 等属性就看不出来了 |
| n/a 不适用 | 这个情境里该属性本来就不起作用 | A 情境承运商正常收费，on_stop 不适用 |
| ambiguous 区分不出 | 能对上的组合在这个属性上取值不一致 | — |
| no_match 无匹配 | 没有任何组合能对上 | 漏了订单编号的回答 |

可归类比例的分母是"具体取值 + ambiguous + no_match"，masked 和 n/a 不算进分母。

### 5.5 Gate 2 的条件

| 检查 | 条件（阈值都在 construction.yaml 里） |
|---|---|
| prior_probe | 每个属性的可归类比例 ≥ 0.7，团队取值的占比 ≤ 1/候选数 + 0.1 |
| single_role | 所有角色 × 情境里，整情境全对的比例 ≤ 1/3 |
| full_facts | 逐笔正确率 ≥ 2/3 |
| oracle_rule | 逐笔正确率 ≥ 0.9 |
| headroom | Oracle 规则档 − 先验探针 ≥ 0.5 |
| negative_control_evidence | 单角色最坏上界 ≤ 1/3，并且用先验上界算出的 headroom 仍 ≥ 0.5 |
| codex_design_review | Codex 只读审查 5 项全部通过 |

**Codex 设计审查**（`harness/stage1_design_review.py`）：把编译产物、原始 QA 记录、规范文档、判分代码打包成证据包，让 Codex 在只读沙箱里，对以下 5 项逐一给出 pass/fail：

| 检查项 | 查什么 |
|---|---|
| necessity 必要性 | 公开输入和代码底座是否泄题，是否真的需要团队记忆 |
| rule_sources 规则来源 | 现行规则、前提、边界、废案能否都追到具体证据 |
| roles 角色分工 | 每个角色各掌握什么，单个角色缺什么 |
| change 情境变化 | 静态、无关变化、前提失效、回退是否区分清楚 |
| independence 独立性 | 题目能否独立成立，QA 与 Coding 是否逐笔一致，历史与评测实体是否隔离 |

每项结论的 `source` 只能引用证据清单里的**一个**文件，否则判为证据无效。

### 5.6 最近两轮的真实结果

| 档位 | 第 8 轮：通过/答错/格式错 · 逐笔 | 第 9 轮：通过/答错/格式错 · 逐笔 |
|---|---|---|
| 先验探针 | 0/115/5 · 155/930 = 16.7% | 0/113/7 · 147/930 = 15.8% |
| 后端 | 0/24/0 · 71/186 | 0/24/0 · 78/186 |
| 前端 | 0/21/3 · 30/186 | 0/24/0 · 30/186 |
| 运维 | 0/22/2 · 112/186 | 0/24/0 · 123/186 |
| PM | 0/24/0 · 30/186 | 0/24/0 · 30/186 |
| QA | 0/23/1 · 34/186 | 0/24/0 · 26/186 |
| 全部要点 | 10/1/1 · 85/93 = 91.4% | **12/0/0 · 93/93 = 100%** |
| Oracle 规则 | 11/1/0 · 92/93 = 98.9% | 9/1/2 · **83/93 = 89.2%** |

两轮共同点：20 个单角色格子的整情境全对和最坏上界全部是 0/6；先验探针里团队取值几乎从不被选中（只有第 8 轮 on_stop 出现 1/60）。

- **第 8 轮**：QA 通过；审查 5 项中 necessity 不通过，原因是字段说明泄题。Oracle 唯一的一次错误：C2 订单 4c3935（原标价 10000、第 9 周、冻结），正确答案 600，模型答 200（把"含等于"用成了"低于"）。
- **第 9 轮**：字段泄露已修，但 Oracle 档 89.2% < 0.9，QA 没过，审查没有执行。主要原因是 B 情境有 2 次调用漏了订单 605bc6（正确答案 800），被判格式错误，整批 4 笔订单全部算错；另有 C1 的 39ec8f（实付 11000、未冻结、承运商停收）应收 0，模型答 200，把"冻结单照收"错用到了未冻结的单子上。同一设计在第 8 轮是 92/93，所以判断主要是样本太少造成的波动，于是第 10 轮把参照档改为每情境 6 次。
- **第 10 轮**：结果待补。

---

## 6. Stage 3–5（已实现，尚未真实运行）

### Stage 3 Coding 可判性（`harness/v2_coding.py`）

- **任务**：由 issue 模板生成 issue、可选的提示句、考生角色、可修改的文件和函数签名。
- **隐藏测试**：来自 hidden 批次的订单，每笔订单有三种形式：原样、重命名编号、调换字段顺序；另加回归测试（`refund_goods` 不能被改坏）。
- **判题隔离**：候选代码在容器里只接收输入、只输出结果，和期望答案的比对在宿主机上进行，候选代码接触不到答案。候选代码自身的语法、导入、运行错误都算业务失败，不算环境错误。
- **检查项**：参考实现全部通过；每种错误答法至少在 k 笔订单上失败；每个候选实现都能通过公开测试；中立性扫描；代码推导探针（给全部代码、不给记忆，看模型选了什么）；直接给规则时 Coding 解决率 ≥ 2/3。
- **`--action preflight`**：不调用模型的 Docker 自检。第 2 轮已经跑通过一次。

### Stage 4 团队历史生成与验真（`harness/v2_history.py`）

- 骨架里的每条对话或日志事件，单独调用生成模型写成 1–3 句。代码事件直接用 4.2 节的 diff，不让模型写。
- 每句先过静态检查：句数、禁用元词、代码符号、评测订单编号、和 gold 文字的相似度。再由验真模型检查两件事："有没有表达出要点""有没有提前泄露"。不通过的话只重写这一句，最多重写 2 次。
- 生成模型和验真模型都是 `deepseek-v4-1-flash-260910`。这是用户的决定，属于已知局限，用人工抽样比例 0.15 来补偿。
- 输出两个文件：`public_stream.jsonl`（Memory 系统摄入的公开历史，没有题号和记忆点标签）和 `sources.json`（考生看不到的来源表）。
- 消融检查（只用固定参照档）：完整历史应高；单角色应低；删掉前提事件后 C1 应答错；删掉某次拍板后，答案应退回上一个版本。
- 人工抽样审核通过后锁定，生成 `PROJECT_LOCKED.json`。
- 尚未实现的配置：`render.max_gold_similarity` 目前为空，真实运行前必须先设定一个值。

### Stage 5 正式测量（`harness/v2_exam.py`）

- **记忆档**：无记忆、系统记忆（每个 Memory 适配器）、完整历史、Oracle 证据、Oracle 规则。
- **条件**：QA 直问、Coding 提示、Coding 自然。主分是 Coding 自然。
- **检索**：每个（系统、情境、重复）只检索一次，查询内容就是 issue 文字，三个条件共用这一次的检索结果。
- **归因**（每次试次按"第一个失败的环节"归到唯一一类）：

| 归类 | 判定 |
|---|---|
| coding_ability 写代码能力 | 直接给规则时 Coding 也失败 |
| retrieval_miss 检索没取到 | QA 错，并且检索结果没覆盖必要事件 |
| comprehension 没读懂 | QA 错，但检索取到了必要事件 |
| grounding 写不进代码 | QA 对，Coding 提示错 |
| trigger 没想到要用 | QA 对，Coding 提示对，Coding 自然错 |
| success | 三个条件都对 |
| inconsistent / excluded | 结果组合矛盾 / 环境错误或预算停止，不计入 |

- **汇总**：只有全部试次都完成才输出正式指标。指标包括 Coding 净收益（系统记忆 − 无记忆）、和 Oracle 证据档的差距、按记忆点的 QA 和 Coding 对比、按题 bootstrap 置信区间、QA 排名和 Coding 排名的 Kendall τ。

---

## 7. 决策记录：每一轮发现了什么、怎么修的

| 轮次 | 发现的问题（例子） | 修正 | 决定人 |
|---|---|---|---|
| 首次运行 | 202 次回答里有 185 次格式错误：V2 提示词漏掉了旧版的"仅输出 JSON" | 补上明确的输出格式 | 负责人 |
| 第 2 轮 | 直接给规则也只有 8% 全对，整批全对的判法太严；先验探针无法归类；C1 存在单角色捷径；Docker 镜像过旧 | 字段说明随题下发；先验按属性归类；增加可辨识性检查和逐情境单角色检查；重建镜像 | 负责人 |
| 诊断实验 | 不允许推理时，Oracle 只有 59%；flash 允许推理后达到 97% | — | — |
| 第 3 轮 | 答案只有 800/0 两种，瞎猜就能对一半 | **所有档位统一为"先推理，再输出严格 JSON"**；**Gate 改为两种口径（"做得到"按逐笔，"单角色不足"按整情境全对）**；新增 MP4（fee）、MP5（超门槛费）；on_stop 增加 keep_all | **用户**（协议、门槛、"选项多一点"）；负责人（keep_all） |
| 第 4 轮 | 模型选了"停收全部免追"后，其他属性看不出来，可归类比例被拉低 | 增加 masked 类别；单角色重复次数改为 6 | 负责人 |
| 第 5 轮 | 后端单角色推理太长，写不出 `<FINAL>` 块 | 推理限制在 800 字以内，输出上限提高到 6144 | 负责人 |
| 第 6 轮 | 漏了订单的格式错误被当成"可能全对"；审查发现 k39 一行 diff 暴露了全部 5 个参数 | 改进最坏上界的算法；只用原始记录重新计算 Gate | 负责人 |
| 第 7 轮 | 修 k39：每个属性单独一行，diff 最小化；每条事件最多暴露 1 个记忆点；代码事件也计入单角色；实现事件分给运维和后端 | 新的审查发现：C1 的规则优先级不清；订单读取函数丢了 created_week | 负责人 |
| 第 8 轮 | 回退说明写明"覆盖团队按原标价的约定，其余照旧"；读取函数保留 created_week，缺字段直接报错 | C1 Oracle 全对。新的审查发现：`frozen` 字段说明泄露了 MP3 | 负责人 |
| 第 9 轮 | 字段说明改为中性写法，同时修掉 `created_week` 说明对 MP4 的泄露；新增字段说明中立性检查 | 全部要点 93/93；Oracle 89.2%，主要因为 2 次漏单格式错误而没过门槛 | 负责人 |
| 加速批次 | 一道题迭代了 9 轮，大部分时间浪费在"先全量跑 QA，审查才找出一个泄露" | 新增编译后审查（一次列出全部问题）、公开文本泄露扫描和概念词一致性检查、冒烟测试、快速测试；字段说明恢复概念名；整理出新建题目检查清单（见 DESIGN_V2.md） | **用户**同意方案 |
| 第 10 轮 | 参照档样本太少，随机波动大 | Oracle 和全部要点改为每情境 6 次；第一次走"编译后审查 → 冒烟 → 全量"的新流程 | 负责人；结果待补 |

用户做的其他决定：生成模型和验真模型使用同一个模型；预算由负责人分配，可以宽松一些；Gate 2 先验证通过再进入 Stage 3；提交信息用中文；看板只在本机运行；Codex 任务按难度分配模型。

---

## 8. 配置项（`harness/construction.yaml` 的当前值）

**当前代码在用的：**

| 配置项 | 当前值 | 作用 |
|---|---|---|
| `seed` | 20261126 | 生成实例的随机种子 |
| `alternatives.min_count` / `max_per_attribute` | 3 / 3 | 候选组合下限 / 每个属性的候选上限 |
| `prior_probe.runs` / `temperature` | 30 / 0.7 | 先验探针每个情境的运行次数、温度 |
| `prior_probe.max_correct_share_margin` | 0.1 | 团队取值占比上限 = 1/候选数 + 0.1 |
| `prior_probe.min_classified_fraction` | 0.7 | 可归类比例下限 |
| `code_probe.runs` / `max_correct_share_margin` | 30 / 0.1 | Stage 3 代码推导探针 |
| `team.min_roles_for_required_facts` | 2 | 每个记忆点至少需要几个角色才能拼齐 |
| `team.require_unauthorized_dissent` | true | 必须有一条无权威异议 |
| `difficulty.*` | easy / medium / hard 的属性数和链长范围 | 难度档 |
| `instances.min_answer_space` / `max_context_guess_prob` | 4 / 0.05 | 答案空间、整情境猜中概率 |
| `instances.*_count`、`amount_offsets`、`frozen_values`、`created_weeks` | 各批订单数量下限、金额候选、冻结和创建周候选 | 实例生成 |
| `instances.min_discriminating_per_wrong` | 2 | 每种错误答法至少答错几笔 |
| `verify.full_history_min` / `single_role_max` / `oracle_rule_min` | 2/3 / 1/3 / 0.9 | Gate 2 和 Stage 4 的阈值 |
| `discrimination.min_headroom` / `min_index` | 0.5 / 0.2 | 上下限差距、区分度指数 |
| `qa.max_output_tokens` / `reasoning_char_limit` | 6144 / 800 | 输出上限、推理字数上限 |
| `qa.repeats` / `temperature` | 3 / 0 | 一般档位的重复次数、温度 |
| `stage2.single_role_repeats` / `gate_scoring` | 6 / per_instance | 单角色重复次数、计分口径 |
| `stage2.reference_repeats` | 6 | Oracle 规则档和全部要点档每情境的重复次数（第 10 轮新增） |
| `stage2.early_review` | true | QA 之前先做编译后审查 |
| `stage2.smoke` | 各档小样本次数和报警阈值 | 冒烟测试 |
| `neutrality.*` | 额外的规则词列表 | 公开文本泄露扫描 |
| `history.max_memory_points_per_event` | 1 | 每条事件最多暴露几个记忆点 |
| `render.max_regenerations` / `max_sentences` / `max_gold_similarity` | 2 / 3 / 空 | Stage 4 生成；相似度上限需要在真实运行前设定 |
| `review.sample_ratio` | 0.15 | Stage 4 人工抽样比例 |
| `models.*` | flash 同时担任生成和验真（`same_model_limitation: true`）；sol 作为对照底座模型 | 模型 |
| `coding.min_fail_per_wrong_path` / `oracle_rule_min` | 2 / 2/3 | Stage 3 门槛 |
| `budgets.stage2..stage5` | 300 万 / 2000 万 / 500 万 / 3000 万 | 各阶段 token 上限 |
| `measurement.bootstrap` | seed 20261126，2000 次 | Stage 5 置信区间 |

**已配置但当前代码没有使用的**（属于早期规划，等相应功能实现时启用或删除）：`counterbalance`（反平衡兄弟题）、`keyframe`、`qa.element`（四要素选择题）、`qa.review`（代码评审题）、`qa.apply`、`qa.retrieval_mode`、`qa.call_mode`、`qa.chance_correction`、`qa.option_style_check`、`invalidation.partial_scope_ratio`、`contexts.near_miss`（B-近似变体）、`discrimination.strong_regime/weak_regime`。
