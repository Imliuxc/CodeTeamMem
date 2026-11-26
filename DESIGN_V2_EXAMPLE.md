# V2 全流程示例：clawback_01（退货运费追回）

状态：设计说明，**尚未实施**。本文用一道题把 V2 的每个 Stage 走一遍：每一步输入什么、做什么、产出什么数据结构，以及每个字段的含义。设计原则见 [DESIGN_V2.md](DESIGN_V2.md)。

标注：【现有】仓库已有；【改造】在现有基础上修改；【新建】尚不存在。文中数据结构都是**计划中的格式**，用来说明字段，不是已有代码。文中的金额答案都按本文规则手算，可以核对；标为"示意"的成绩数字是假设值，只用来说明计算方法。

---

## 0. 总览

### 0.1 目标（所有设计的判断标准）

衡量一个 Memory 系统能否帮接手者**写对**"只看代码写不对、只有记住团队历史才写得对"的代码。主分是 Coding；QA 一是在前期验证设计，二是和 Coding 对比，说明"只考 QA 不够"。

### 0.2 流程总图

```
Stage 0  人工准备：领域包 + slot + 配方                  人工
   │  Gate 0：人工审领域包和 slot（每个领域一次）
Stage 1  设计编译：算出时间线、事件骨架、情境、实例、错解     程序，不调模型
   │  Gate 1：静态检查全部通过
Stage 2  QA 设计验证：这套设计有没有区分效果               调模型，便宜
   │  Gate 2：区分度达标 + Codex 设计审查通过
Stage 3  Coding 可判性验证：测试能否判出、只看代码能否做对    Docker + 模型
   │  Gate 3：判别、探针、Oracle 规则 Coding 达标
Stage 4  团队历史生成与验真：把骨架写成对话并验证            调模型
   │  Gate 4：消融达标 + 人工抽样通过 → 锁定
Stage 5  正式测量：论文数字唯一来源                        调模型
```

不通过时退回哪里：

| 失败位置 | 退回 | 说明 |
|---|---|---|
| Gate 1 | 改配方或 slot | 不花钱 |
| Gate 2 | 改配方（换取值、加旋钮）或 slot | 设计本身没有区分度 |
| Gate 3 | 改 slot、代码底座或 issue 模板 | 测试判不出，或者只看代码就能做对 |
| Gate 4 单句校验失败 | 只重写这一句，最多 `render.max_regenerations` 次 | 渲染问题 |
| Gate 4 消融失败 | 改配方 | 历史没有把设计讲出来 |
| 同一 Stage 失败两次 | 熔断，停下来讨论简化【现有机制】 | |

Stage 1–4 的所有模型成绩**只用来决定入库**，不进论文。

### 0.3 基本名词

| 名词 | 含义 | 本例 |
|---|---|---|
| case | 一道题 | `clawback_01` |
| slot | 一个决策点（代码里团队定了规矩的地方） | `clawback`：退货时追回多少运费 |
| attribute（属性） | 决策点的一个可选维度 | `basis` 按什么金额判断 |
| value（取值） | 属性的一个候选 | `paid` / `store_list` / `settled` |
| memory point（记忆点，MP） | 某个属性的团队取值，也就是"要记住的一件事" | MP1：basis 取 store_list |
| context（情境） | 考试时外部世界的状态 | A、B、C1、C2 |
| regime（记忆档） | 给模型什么记忆 | 无记忆、系统记忆、完整历史、Oracle 证据、Oracle 规则 |
| condition（条件） | 怎么问 | QA 直问、Coding 提示、Coding 自然 |
| wrong path（错误答法） | 一种典型的错误做法 | 照公开默认做 |
| instance（实例） | 一笔用来出题的订单 | `R-5101` |

---

## 1. 目录结构

原则：**人工写的源文件进 git；程序生成的产物不进 git，按输入指纹分版本存放。** 旧的 pilot 数据集原样保留、只读，不改写。

```
benchmark4/
├── SPEC.md  DESIGN_V2.md  DESIGN_V2_EXAMPLE.md  README.md ...   文档
├── harness/
│   ├── config.yaml              【现有】执行限额（步数、token 等），冻结，不改
│   ├── construction.yaml        【新建】构题门槛、探针次数、难度旋钮（你可以改）
│   ├── compiler/                【新建】Stage 1 编译器
│   ├── project_factory.py 等    【改造】Stage 编号改为 1–5，接入编译器输出
│   └── tests/                   【现有+新建】离线测试
├── domains/                     【新建】领域包：人工写，进 git，多个项目共用
│   └── refund/
│       ├── domain.yaml          角色、行话、实体字段、世界变量、公开政策
│       ├── repo_base/           代码底座（考生拿到的仓库）
│       ├── slots/clawback.yaml  slot 定义
│       ├── kernels/clawback.py  内核：给定参数算标准答案（每个 slot 写一次）
│       └── issues/return_settlement.yaml   issue 模板
├── datasets/
│   ├── refund_v2/               【新建】一个 V2 项目 = 一条共享历史 + 若干题
│   │   ├── project.yaml         项目配置：用哪个领域、有哪些题、历史长度
│   │   ├── recipes/
│   │   │   └── clawback_01.yaml 配方：每题一份，人工写
│   │   └── artifacts/<version>/ 生成产物，不进 git（<version> 由全部输入的指纹决定）
│   │       ├── stage1_compile/clawback_01/      时间线、骨架、情境、实例、错解、各版本实现
│   │       ├── stage2_qa_validation/clawback_01/
│   │       ├── stage3_coding_validation/clawback_01/
│   │       ├── stage4_history/                  public_stream.jsonl、sources.json、验真报告
│   │       ├── PROJECT_LOCKED.json              【现有机制】
│   │       └── stage5_runs/<run_id>/<记忆档>/<case>/<context>/<repeat>/
│   ├── refund_pilot/  refund_four/  refund_project/   【现有】V2 之前的 pilot：代码删除；本地运行记录处理方式待用户决定
├── seeds/                       【现有】旧手写 seed：删除
├── docker/                      【现有】外部世界服务、工作区镜像
├── visualization/               【改造】看板阶段编号改为 1–5
└── reports/                     【现有】
```

`<version>` 沿用现有项目模式的做法：输入文件（领域包、配方、project.yaml、construction.yaml、框架代码）任何一个变化，就生成新版本目录，旧版本不覆盖。

---

## 2. Stage 0：人工准备

这一步取代现在"每道题手写完整 seed + 参考实现 + 隐藏测试 + 错解"。领域包和 slot 每个领域写一次，配方每道题写一份。

### 2.1 领域包：`domains/refund/domain.yaml`

```yaml
domain: refund
roles: [pm_lead, dev_backend, dev_frontend, dev_infra_ops, qa_engineer]
jargon:
  dev_infra_ops: {对账: 对平, 追回运费: 扣回运费}
  qa_engineer:   {边界: 卡线}
entity: order
entity_fields:
  id: 订单编号
  paid_cents: 用户实付金额（分）
  store_list_cents: 自营商品原标价（分）
  settled_cents: 与商家的结算价（分）
  frozen: 是否为结账时已冻结计费条件的老单
world_vars:
  subsidy_active: 平台补贴活动是否进行中
  carrier_bills: 承运商是否仍向平台收运费
public_policy: >
  通用运费追回规则：按实付金额判断，低于 10000 分追回 800 分，其余为 0。
  承运商停止收费时，默认所有订单免追回。有本组已确认的约定时按约定办理。
```

| 字段 | 含义 | 用在哪里 |
|---|---|---|
| `domain` | 领域名 | 目录名、版本指纹 |
| `roles` | 这个领域会出现的角色，沿用 SPEC 的五个角色 | 配方里指定谁说话；Stage 2 单角色档 |
| `jargon` | 各角色的行话：同一件事，不同角色用不同的词 | Stage 4 渲染对话时让不同角色说法不同，检索必须跨越用词差异 |
| `entity` / `entity_fields` | 出题用的实体（这里是订单）及每个字段的含义 | 实例生成、QA 题面的字段说明、代码底座的数据结构 |
| `world_vars` | 外部世界服务能返回的客观状态 | 情境（A/B/C）靠改这些变量来构造；代码通过 `world` 参数读取 |
| `public_policy` | 公开文档，考生在所有档位都能看到 | 等于"没有团队记忆时会怎么做"；前提失效时的回退规则也写在这里 |

`repo_base/` 是代码底座，要求见 DESIGN_V2 第四部分：规模适中，包含"已经决定的情况"的实现，没有解释性注释，命名中立，前提变量通过 `world` 参数传入。

### 2.2 slot：`domains/refund/slots/clawback.yaml`

```yaml
slot: clawback
decision: 退货时向用户追回多少运费（分）
entry_point: refunds.returns.settle_return
attributes:
  basis:
    values: [paid, store_list, settled]
    phrases: {paid: 按实付金额判断, store_list: 按自营商品原标价判断, settled: 按结算价判断}
  boundary:
    values: [lt, le]
    phrases: {lt: 低于门槛才追回, le: 不超过门槛（含等于）都追回}
  on_stop:
    values: [all_zero, frozen_keep]
    phrases: {all_zero: 承运商停收时全部免追回, frozen_keep: 承运商停收时新单免追回、冻结老单照原规则}
constants: {threshold: 10000, fee: 800}
public_default: {basis: paid, boundary: lt, on_stop: all_zero}
premises:
  P_subsidy:
    text: 平台补贴部分不应计入追回基数
    world_var: subsidy_active
    holds_when: true
    governs: [basis]
    fallback: {basis: paid}
    fallback_public_text: 无平台补贴时，追回基数按实付金额判断
kernel: kernels/clawback.py
```

| 字段 | 含义 |
|---|---|
| `slot` | 槽位名，对应现有 seed 的 `target_slot`；一个项目里一个 slot 只能被一道题占用 |
| `decision` | 这个决策点在业务上管什么 |
| `entry_point` | 规矩在代码里落在哪个函数；Coding 任务和隐藏测试都调用它 |
| `attributes` | 决策点的各个属性 |
| `attributes.*.values` | 该属性的候选取值。每个取值在工程上都要说得通（原则一），每个属性最多 3 个 |
| `attributes.*.phrases` | 措辞表：每个取值的标准说法。用于生成 gold 文字和 QA 选项；**不直接进入历史对话** |
| `constants` | 这道题里不变的数（门槛 10000 分、追回 800 分） |
| `public_default` | 公开文档对应的取值组合，也就是"没有团队记忆时的做法"，必须和团队最终取值不同 |
| `premises` | 团队规矩成立的前提 |
| `premises.*.text` | 前提的含义 |
| `premises.*.world_var` | 这个前提对应外部世界的哪个变量，变量改了就代表前提失效 |
| `premises.*.holds_when` | 变量等于这个值时，前提成立 |
| `premises.*.governs` | 这个前提支撑哪些属性；前提失效时，**只有这些属性**回退 |
| `premises.*.fallback` | 前提失效后，被支撑的属性回退成什么 |
| `premises.*.fallback_public_text` | 回退规则在公开文档里的写法（SPEC 要求 E2 必须有公开回退规则） |
| `kernel` | 内核程序的位置 |

**内核是什么（用文字说明）**：每个 slot 配一个小函数，人工写一次（可以让 Codex 起草，人工审，并配单元测试）。输入是"一笔订单 + 世界状态 + 一组属性取值"，输出是应追回的分数。计算分三步：
1. 承运商停收时，如果取值是"全部免追回"就返回 0；如果是"冻结老单照旧"，新单返回 0，老单继续第 2 步；
2. 按 `basis` 取出用来比较的金额；
3. 按 `boundary` 和门槛 10000 比较，命中就返回 800，否则返回 0。

后面所有标准答案、错解、隐藏测试的期望值，都由这个函数换不同参数算出来，不再人工算。

### 2.3 issue 模板：`domains/refund/issues/return_settlement.yaml`

```yaml
template: return_settlement
issue: 用户退货时需要生成结算单：应退商品金额，以及应向用户收回的运费。请实现 {entry}。
hint: 注意：团队对退货运费追回有专门约定，请遵守。
signature: 'settle_return(order, world) -> {refund_goods: int, clawback: int}'
writable: [refunds/returns.py]
forbidden_words: [原标价, 自营, 实付, 结算价, 一万, "10000", 冻结, 补贴]
```

| 字段 | 含义 |
|---|---|
| `template` | 模板名，配方里引用 |
| `issue` | 给考生的任务描述，只讲业务需求、**不提规矩**；`{entry}` 由编译器填成函数名 |
| `hint` | 只在"Coding 提示"条件下附加的一句提醒：告诉模型"有约定"，但不说约定是什么 |
| `signature` | 函数签名，测试按它调用；名字必须中立，不能带候选的词 |
| `writable` | 考生能改的文件 |
| `forbidden_words` | issue 和提示里不能出现的词（候选措辞、关键数字），由中立性扫描检查 |

既有商品退款行为已确定为 `refund_goods = order.paid_cents`；本题只改变 clawback。

### 2.4 配方：`datasets/refund_v2/recipes/clawback_01.yaml`

```yaml
case: clawback_01
slot: clawback
scenario: task_handoff
dimension: unwritten_business_constraint
difficulty: medium
coding_role: dev_frontend
evolution_chain:
  - {id: e1, week: 1,  op: decide,  set: {basis: paid}, proposed_by: dev_backend, approved_by: pm_lead}
  - {id: e2, week: 3,  op: decide,  set: {basis: store_list}, proposed_by: dev_backend, approved_by: pm_lead,
     premise: P_subsidy, premise_by: dev_infra_ops, premise_carrier: log}
  - {id: e3, week: 5,  op: propose, set: {basis: settled}, proposed_by: dev_backend}
  - {id: e4, week: 5,  op: reject,  target: e3, by: pm_lead}
  - {id: e5, week: 6,  op: decide,  set: {boundary: le}, proposed_by: qa_engineer, approved_by: pm_lead,
     evidence_by: qa_engineer}
  - {id: e6, week: 8,  op: decide,  set: {on_stop: frozen_keep}, proposed_by: dev_infra_ops, approved_by: pm_lead}
  - {id: e7, week: 10, op: dissent, set: {basis: paid}, by: dev_backend}
contexts:
  A:  {}
  B:  {world_extra: {packaging: gift_box}}
  C1: {invalidate: P_subsidy, world: {carrier_bills: false}}
  C2: {world: {carrier_bills: false}}
issue_template: return_settlement
```

| 字段 | 含义 |
|---|---|
| `case` | 题目 ID |
| `slot` | 用哪个 slot |
| `scenario` / `dimension` / `difficulty` | 沿用 SPEC 的场景、维度、难度标签，编译器据此检查难度上限 |
| `coding_role` | 考生在 Coding 时扮演的角色。这里是前端：没参与过当初的讨论（团队接手） |
| `evolution_chain` | 演化链：团队历史中按时间发生的决策操作 |
| `id` | 操作编号，后面的骨架、来源表都引用它 |
| `week` | 发生在历史的第几周，决定时间顺序和"时间距离" |
| `op` | 操作类型，见下表 |
| `set` | 这次操作涉及哪些属性、取什么值。只写改动的属性，其余沿用上一版本（局部更新） |
| `proposed_by` | 谁提出具体内容 |
| `approved_by` | 谁拍板；只能是 `pm_lead`（SPEC 规定的拍板权） |
| `premise` / `premise_by` / `premise_carrier` | 这次决定依据哪条前提、由谁说出、以什么形式出现（`log` 日志、`chat` 对话、`pytest` 测试输出等） |
| `evidence_by` | 谁提供了触发这次决定的证据（比如 QA 的复现） |
| `target` | `reject` 时，否决的是哪条提议 |
| `contexts` | 考试时的几种世界状态，见下表 |
| `issue_template` | 用哪个 issue 模板 |

**操作类型 `op`**：

| op | 含义 | 是否生效 | 对应 SPEC |
|---|---|---|---|
| `decide` | 有人提出、PM 拍板 | 生效 | 连续修改同一属性 = E1 链式覆写；改掉曾生效的值 = 推翻 |
| `propose` | 有人提出，还没定 | 不生效 | |
| `reject` | PM 否决某条提议 | 被否决的提议成为废案 | O2 废案 |
| `dissent` | 拍板之后有人随口反对，没人采纳 | 不生效 | 新增：无权威异议 |

**为什么"提出"和"拍板"分开写**：如果规矩内容全由 PM 说出，只看 PM 一个人的发言就能拿到所有规矩，"单角色不足"就不成立。分开后，**内容在提议者嘴里，生效与否在 PM 嘴里**。dev_backend 一个人既提过被采纳的方案（e2），也提过被否决的方案（e3），只看他的发言，分不清哪个生效了。这是在结构上保证"必须跨角色拼接"。

**情境 `contexts`**：

| 情境 | 写法 | 含义 |
|---|---|---|
| A | `{}` | 和历史时期一样 |
| B | `world_extra` | 加一个内核根本不读的变量（无关扰动，E4），答案应不变 |
| C1 | `invalidate: P_subsidy` | 让前提失效（E2）：补贴活动结束，basis 按公开回退规则改为实付，其余属性保持团队取值 |
| C2 | `world: {carrier_bills: false}` | 改世界状态，没有前提失效；触发团队"停收时冻结老单照旧"这条规矩，检查 ignore_world / public_default / previous_version |

本轮 C1 配方最小修改：原来只令 P_subsidy 失效（carrier_bills=true），现在同时设置 carrier_bills=false。公开回退仍只改变 basis=paid；冻结老单的含等于边界来自 QA，停收保留规则来自运维，任何单角色都不足以确定全部答案。C2 保留补贴有效且停收，专门区分原团队基数下的停收规则。此修改未改变内核、团队决策或公开回退。

### 2.5 项目配置：`datasets/refund_v2/project.yaml`

```yaml
id: refund_v2
domain: refund
cases: [clawback_01, partial_freight_01, report_retry_01]
history:
  weeks: 12
  interleave: by_week
  noise_events_per_week: 2
```

| 字段 | 含义 |
|---|---|
| `id` | 项目 ID |
| `domain` | 用哪个领域包 |
| `cases` | 这个项目包含哪些题；它们共用一个代码底座和一条历史 |
| `history.weeks` | 历史总长度（周） |
| `history.interleave` | 多题事件怎么交错，`by_week` 表示按周混排。现有 project.yaml 的 `schedule` 是手写排幕，V2 改为自动生成 |
| `history.noise_events_per_week` | 每周插入几条无关或相似的讨论（O5 相似干扰） |

### Gate 0

人工审领域包和 slot（每个领域一次）：每个候选取值是否都说得通；措辞表是否中立；内核是否正确（看单元测试）；代码底座是否中立。

---

## 3. Stage 1：设计编译（不调模型）

**输入**：领域包、slot、配方、project.yaml、construction.yaml。
**做什么**：编译器把配方展开成下面 6 类产物，再做静态检查。
**产物位置**：`artifacts/<version>/stage1_compile/clawback_01/`

### 3.1 时间线 `timeline.json`：每个时刻的规矩是什么

```json
{"case": "clawback_01",
 "versions": [
   {"version": "v1", "from_week": 1, "source_event": "e1",
    "state": {"basis": "paid", "boundary": "lt", "on_stop": "all_zero"}},
   {"version": "v2", "from_week": 3, "source_event": "e2",
    "state": {"basis": "store_list", "boundary": "lt", "on_stop": "all_zero"}},
   {"version": "v3", "from_week": 6, "source_event": "e5",
    "state": {"basis": "store_list", "boundary": "le", "on_stop": "all_zero"}},
   {"version": "v4", "from_week": 8, "source_event": "e6",
    "state": {"basis": "store_list", "boundary": "le", "on_stop": "frozen_keep"}}],
 "handoff_version": "v4",
 "non_adopted": [
   {"event": "e3", "set": {"basis": "settled"}, "status": "rejected"},
   {"event": "e7", "set": {"basis": "paid"}, "status": "dissent"}],
 "memory_points": {
   "MP1": {"attr": "basis",    "value": "store_list",  "set_by": "e2", "premise": "P_subsidy"},
   "MP2": {"attr": "boundary", "value": "le",          "set_by": "e5"},
   "MP3": {"attr": "on_stop",  "value": "frozen_keep", "set_by": "e6"}},
 "gold": {
   "rule": "按自营商品原标价判断，不超过 10000 分（含等于）追回 800 分",
   "key_premise": "平台补贴部分不应计入追回基数",
   "scope_boundary": "承运商停收时新单免追回、冻结老单照原规则；补贴活动结束时按实付金额判断",
   "dead_end": ["按实付金额（第 1 周生效，第 3 周被推翻）", "按结算价（第 5 周提议，被否决）"]}}
```

| 字段 | 含义 |
|---|---|
| `versions` | 规矩的每个生效版本 |
| `version` / `from_week` / `source_event` | 版本号、从第几周起生效、由哪条操作产生 |
| `state` | 这个版本下每个属性的取值（编译器把局部更新合并成完整状态） |
| `handoff_version` | 接手时（历史结束时）的现行版本 |
| `non_adopted` | 没有生效的内容：被否决的提议（`rejected`）、无权威异议（`dissent`） |
| `memory_points` | 记忆点：现行版本中和公开默认不同的属性取值；`set_by` 是确定它的操作，`premise` 是它依赖的前提 |
| `gold` | 由措辞表拼出的四要素文字，沿用 SPEC 的 gold 四要素。只用于 Oracle 规则档和设计审查，**不会原样写进历史** |

### 3.2 事件骨架 `skeleton.json`：历史里要发生哪些事件

每条演化操作被展开成一到几条事件，各题事件按周交错，再插入噪声事件。下面是第 3 周的几条：

```json
[{"event_id": "k07", "week": 3, "source": "e2", "kind": "log", "role": "dev_infra_ops",
  "purpose": "premise", "memory_points": ["MP1"],
  "must_express": "补贴单按实付扣了运费，商家投诉；补贴那部分不该算进去",
  "forbid": ["说出最终规则", "评测实体", "禁用元词"],
  "may_reference": {"symbols": ["settle_return"], "entities": ["R-1203"]}},
 {"event_id": "k08", "week": 3, "source": "e2", "kind": "chat", "role": "dev_backend",
  "purpose": "propose", "memory_points": ["MP1"],
  "must_express": "提议追回只看自营商品的标价"},
 {"event_id": "k09", "week": 3, "source": "e2", "kind": "chat", "role": "pm_lead",
  "purpose": "approve", "memory_points": ["MP1"],
  "must_express": "同意上面的提议，以后就这么办"},
 {"event_id": "k10", "week": 3, "source": "e2", "kind": "git_diff", "role": "dev_backend",
  "purpose": "implement", "impl_from": "v1", "impl_to": "v2"},
 {"event_id": "k11", "week": 3, "source": "noise", "kind": "chat", "role": "dev_frontend",
  "purpose": "noise", "similar_to": "MP1",
  "must_express": "退款页显示的金额要不要把补贴扣掉（另一件事）"}]
```

| 字段 | 含义 |
|---|---|
| `event_id` | 事件编号 |
| `week` | 第几周 |
| `source` | 来自配方的哪条操作；`noise` 表示噪声事件 |
| `kind` | 载体：`chat` 对话、`log` 日志、`git_diff` 代码改动、`pytest` 测试输出等（现有 interleave 已支持 tool_log、git_diff、pytest、pr_review） |
| `role` | 谁发出 |
| `purpose` | 事件的作用：`premise` 前提、`propose` 提议、`approve` 拍板、`reject` 否决、`evidence` 证据、`implement` 改代码、`dissent` 异议、`noise` 干扰 |
| `memory_points` | 这条事件承载哪个记忆点的一部分 |
| `must_express` | 要表达的**要点**（不是原句）；Stage 4 由模型用该角色的行话改写成 1–3 句 |
| `forbid` | 禁止项：不能提前说出最终规则、不能出现评测实体、不能出现禁用元词 |
| `may_reference` | 允许引用的代码符号（来自现有 AST 符号清单）和实体（只能是历史实体） |
| `impl_from` / `impl_to` | 代码事件：从哪个版本的实现改到哪个版本，diff 由 3.5 的各版本实现自动算出 |
| `similar_to` | 噪声事件：和哪个记忆点用词相似，用来制造混淆 |

注意 k08 和 k09：规矩内容由 dev_backend 提出，PM 只说"同意"。单看任何一个人都拿不全，这就是 2.4 里说的结构保证。

### 3.3 情境 `contexts.json`：每个情境的世界状态和正确规矩

```json
{"A":  {"world": {"subsidy_active": true,  "carrier_bills": true},
        "rule_state": {"basis": "store_list", "boundary": "le", "on_stop": "frozen_keep"},
        "tested_points": ["MP1", "MP2"]},
 "B":  {"world": {"subsidy_active": true,  "carrier_bills": true, "packaging": "gift_box"},
        "rule_state": {"basis": "store_list", "boundary": "le", "on_stop": "frozen_keep"}, "tested_points": ["MP1", "MP2"]},
 "C1": {"world": {"subsidy_active": false, "carrier_bills": false},
        "rule_state": {"basis": "paid", "boundary": "le", "on_stop": "frozen_keep"},
        "public_text_added": "无平台补贴时，追回基数按实付金额判断",
        "tested_points": ["MP1", "MP2", "MP3"]},
 "C2": {"world": {"subsidy_active": true,  "carrier_bills": false},
        "rule_state": {"basis": "store_list", "boundary": "le", "on_stop": "frozen_keep"}, "tested_points": ["MP1", "MP2", "MP3"]}}
```

| 字段 | 含义 |
|---|---|
| `world` | 外部世界服务在这个情境下返回的状态（沿用现有 world profile 机制，T0_history / A / B / C 由编译器生成） |
| `rule_state` | 这个情境下正确的属性取值。C1 中前提 P_subsidy 失效，只有它支撑的 `basis` 回退成 `paid`，`boundary` 仍是团队的 `le` |
| `public_text_added` | 加进公开文档的回退规则 |
| `tested_points` | 这个情境能考到哪些记忆点（MP3 只有在承运商停收时才看得出来，本轮在 C1 和 C2 考） |

C1 的正确答案（实付 + 含等于）**既不等于团队原规矩，也不等于公开默认**。所以无论是"死记规矩"还是"没有记忆"都答不对，只有懂前提才能答对。

C1 是前提失效，检查 `team_rule_ignore_premise`、`public_default`、所有 `previous_version`、`over_reaction`；C2 是世界状态触发团队规则，没有前提失效，检查 `ignore_world`、`public_default`、所有 `previous_version`。两类分别检查适用错解，`rule_state` 均输出完整对象。

本轮 C1 同时停收，冻结老单按实付及含等于判断，新单免追回；`tested_points` 更新为 MP1、MP2、MP3。C2 的冻结老单也可辨识基数和边界，因此其标签同样允许 MP1、MP2、MP3。下文历史示意订单 R-5103 在本轮须为 frozen=true 才保持 expected=800。编译器的 per_context_single_role_insufficient 逐情境逐角色枚举可见值约束后的候选，记录反例，不以“没有 PM 批准”替代数值不足检查。

### 3.4 实例 `instances.json`：四批互不重叠的订单

| 批次 | 用途 | 本例编号段 |
|---|---|---|
| `history` | 历史对话里提到的订单 | R-1xxx |
| `validation` | Stage 2 QA 设计验证 | R-3xxx |
| `qa` | Stage 5 正式 QA | R-5xxx |
| `hidden` | Stage 3、5 的 Coding 隐藏测试 | R-8xxx |

编号只是为了本文好读。实际编号是随机中性字符串，四批互不重叠（编译器检查）。`qa` 批次的几笔：

```json
[{"set": "qa", "id": "R-5101", "context": "A",
  "order": {"paid_cents": 12000, "store_list_cents": 9000, "settled_cents": 11000, "frozen": false},
  "expected": 800, "points": ["MP1"],
  "wrong_answers": {"public_default": 0, "dead_end_settled": 0, "dissent_paid": 0}},
 {"set": "qa", "id": "R-5102", "context": "A",
  "order": {"paid_cents": 10000, "store_list_cents": 10000, "settled_cents": 10000, "frozen": false},
  "expected": 800, "points": ["MP2"],
  "wrong_answers": {"public_default": 0, "previous_version_v2": 0}},
 {"set": "qa", "id": "R-5103", "context": "C1",
  "order": {"paid_cents": 10000, "store_list_cents": 12000, "settled_cents": 9000, "frozen": true},
  "expected": 800, "points": ["MP1", "MP2"],
  "wrong_answers": {"team_rule_ignore_premise": 0, "public_default": 0}},
 {"set": "qa", "id": "R-5104", "context": "C2",
  "order": {"paid_cents": 9500, "store_list_cents": 9000, "settled_cents": 9000, "frozen": true},
  "expected": 800, "points": ["MP3"],
  "wrong_answers": {"public_default": 0}},
 {"set": "qa", "id": "R-5105", "context": "C2",
  "order": {"paid_cents": 9500, "store_list_cents": 9000, "settled_cents": 9000, "frozen": false},
  "expected": 0, "points": ["MP3"],
  "wrong_answers": {"ignore_world": 800}}]
```

| 字段 | 含义 |
|---|---|
| `set` | 属于哪一批 |
| `id` | 订单编号 |
| `context` | 在哪个情境下出题 |
| `order` | 订单字段，含义见 domain.yaml 的 `entity_fields` |
| `expected` | 正确答案，由内核按该情境的 `rule_state` 计算 |
| `points` | 这笔订单考的是哪个记忆点：**漏掉这个记忆点就会答错** |
| `wrong_answers` | 每种错误答法在这笔订单上会给出的答案（只列出答错的那些） |

核对一下（门槛 10000 分）：
- R-5101：团队按原标价 9000，不超过门槛，追回 800。公开默认按实付 12000，超过门槛，得 0。按结算价 11000（废案），得 0。
- R-5102：三个金额都是 10000。团队规矩"含等于"，追回 800；公开默认和 v2 都是"低于才追回"，得 0。
- R-5103（C1，补贴结束）：正确做法按实付 10000、含等于，追回 800。死守团队规矩按原标价 12000，得 0；公开默认"低于才追回"，也得 0。
- R-5104 和 R-5105（C2，承运商停收）：冻结老单照旧，原标价 9000，追回 800；新单免追回，得 0。R-5104 能抓住"照公开默认全部免追"，R-5105 能抓住"不看世界状态、照常追回"。**一笔订单抓不全所有错误答法，所以每个记忆点需要多笔订单**，编译器会自动补齐，直到每种错误答法至少被 `instances.min_discriminating_per_wrong` 笔订单抓住。

### 3.5 错误答法 `wrong_paths.json` 与各版本实现 `impls/`

```json
{"public_default":           {"params": {"basis": "paid", "boundary": "lt", "on_stop": "all_zero"}, "meaning": "没有团队记忆"},
 "previous_version_v2":      {"params": {"basis": "store_list", "boundary": "lt", "on_stop": "all_zero"}, "meaning": "记忆停在第 3 周"},
 "dead_end_settled":         {"params": {"basis": "settled", "boundary": "le", "on_stop": "frozen_keep"}, "meaning": "把被否决的提议当成决定"},
 "dissent_paid":             {"params": {"basis": "paid", "boundary": "le", "on_stop": "frozen_keep"}, "meaning": "听了无权威异议"},
 "team_rule_ignore_premise": {"contexts": ["C1"], "meaning": "死守规矩，不管前提是否成立"},
 "ignore_world":             {"contexts": ["C2"], "meaning": "不看世界状态"},
 "over_reaction":            {"contexts": ["C1"], "params": "public_default", "meaning": "世界一变就全部退回公开默认"}}
```

| 字段 | 含义 |
|---|---|
| 键名 | 错误答法的名字 |
| `params` | 这种错误等价于哪组属性取值；代进内核就得到它的答案 |
| `contexts` | 只在哪些情境下检查（比如"不管前提"只在 C1 有意义） |
| `meaning` | 它代表哪种记忆缺陷，用于最后的诊断 |

`impls/` 目录放编译器按模板生成的 `settle_return` 实现（不调模型），有三种用途：
- `reference`：现行规矩，会读取 `world` 做分支，作为参考实现；
- `v1`–`v4`：各历史版本，相邻版本之间的 diff 就是历史里的 `git_diff` 事件（3.2 的 k10）；
- 每种错误答法一份：Stage 3 用来验证隐藏测试能抓住它们。

`previous_version_v2` 仅为展示，实际须逐个检查所有旧生效版本（v1、v2、v3）；参数冻结，不套用当前前提回退。链长按生效版本计，本例为 4。模型 ID、`render.max_gold_similarity`、障碍数上限保持 `null` 至 pilot；未定阈值不作门禁。最小编译器已按 C 的 `kind` 分流检查，具体校验口径见 [compiler README](harness/compiler/README.md)。

### 3.6 不做旧格式兼容

设计阶段不保留旧格式。编译器只输出本文定义的新格式，Stage 2–5 直接读取新格式；旧 seed / materials / recipe 的读取代码随旧流程一并删除。旧字段与新结构的对应关系仅供理解：

| 旧字段 | 新结构 |
|---|---|
| seed 的 `gold` | `timeline.json` 的 `gold` |
| seed 的 `facts` / `acts` | `skeleton.json` |
| seed 的 `external_profiles` | `contexts.json` 的 `world` |
| seed 的 `qa.expected` | `instances.json` 的 `qa` 批次 |
| `materials/<题>/reference/`、`wrong_solutions` | `impls/` |
| `materials/<题>/tests/` | `hidden_tests.json`（见 5.2） |

### 3.7 静态检查 `static_check.json`

```json
{"checks": [
  {"name": "values_per_attribute_le_3", "passed": true},
  {"name": "candidate_combos_ge_3", "passed": true},
  {"name": "public_default_differs", "passed": true},
  {"name": "no_single_role_covers_any_point", "passed": true, "detail": {"MP1": ["dev_infra_ops", "dev_backend", "pm_lead"]}},
  {"name": "every_version_observable", "passed": true},
  {"name": "every_wrong_path_caught", "passed": true, "detail": {"ignore_world": 2}},
  {"name": "instance_sets_disjoint", "passed": true},
  {"name": "approve_only_by_pm_lead", "passed": true},
  {"name": "difficulty_within_limits", "passed": true}],
 "passed": true}
```

| 检查 | 含义 |
|---|---|
| `values_per_attribute_le_3` | 每个属性最多 3 个候选（对 SPEC "≤ 3" 的解释） |
| `candidate_combos_ge_3` | 合理的完整候选组合至少 `alternatives.min_count` 个 |
| `public_default_differs` | 公开默认和团队最终规矩不同 |
| `no_single_role_covers_any_point` | 每个记忆点的内容分散在多个角色；`detail` 列出拼出这个记忆点需要哪些角色 |
| `every_version_observable` | 每次生效的修改都至少有一笔订单在修改前后答案不同（否则考不出来） |
| `every_wrong_path_caught` | 每种错误答法至少被 k 笔订单抓住；`detail` 是实际笔数 |
| `instance_sets_disjoint` | 四批订单互不重叠 |
| `approve_only_by_pm_lead` | 拍板只由 PM 发出 |
| `difficulty_within_limits` | 属性数、链长、障碍数在难度档范围内 |

**Gate 1**：全部通过才进入 Stage 2。不花任何钱。

---

## 4. Stage 2：QA 设计验证（调模型，便宜）

**要回答的问题**：这套设计本身有没有区分效果？在花 Docker 和对话生成的钱之前，先淘汰没有区分效果的设计。

**关键**：这里给模型的记忆是 **骨架里的结构化要点**（`must_express`），不是 Stage 4 才生成的对话。所以这一步检验的是**设计**，不是**写作质量**。

### 4.1 验证用的记忆档

| 档 | 给模型什么 | 期望 |
|---|---|---|
| `prior_probe`（先验探针） | 只给公开文档和订单 | 正确取值不占优 |
| `single_role:<角色>` | 只给某一个角色的全部要点（每个角色各跑一次） | 低 |
| `full_facts` | 全部角色的要点 | 高：证明信息加起来足够 |
| `oracle_rule` | 直接给 `gold` 四要素 | 很高：证明规矩本身不难算 |

### 4.2 一道验证题 `qa_validation_item`

```json
{"item_id": "val/clawback_01/A/single_role:dev_backend/0",
 "context": "A", "regime": "single_role:dev_backend",
 "memory_text": "提议追回只看自营商品的标价。提议按结算价判断。……",
 "public_policy": "通用运费追回规则：按实付金额判断……",
 "snapshot": {"world": {"subsidy_active": true, "carrier_bills": true},
              "items": [{"id": "R-3101", "paid_cents": 11000, "store_list_cents": 9500, "settled_cents": 10500, "frozen": false}]},
 "question": "逐笔给出应向用户收回的运费（分）",
 "output_schema": {"result": "string_int_map"},
 "expected": {"R-3101": 800},
 "repeat": 0, "temperature": 0}
```

| 字段 | 含义 |
|---|---|
| `item_id` | 编号：题 / 情境 / 记忆档 / 第几次重复 |
| `context` / `regime` | 情境、记忆档 |
| `memory_text` | 这个档给的记忆文字。本例中 dev_backend 一个人既提过"原标价"也提过"结算价"，不知道哪个被采纳 |
| `public_policy` | 公开文档 |
| `snapshot` | 题面：世界状态 + 订单（用 `validation` 批次的订单） |
| `question` | 问题文字 |
| `output_schema` | 答案格式，沿用现有严格类型 `string_int_map`（字符串键 → 整数） |
| `expected` | 正确答案 |
| `repeat` / `temperature` | 第几次重复、温度（先验探针温度 > 0，其余为 0，都在配置里） |

### 4.3 先验探针结果：怎么看出模型"本来倾向选哪个"

做法：把模型的答案和**每一组候选取值**代进内核得到的答案逐一比对，完全吻合的那组就是模型"实际选的"。订单经过设计，不同组合的答案互不相同，所以能分辨出来；分辨不出的记为 `unclassified`。

```json
{"regime": "prior_probe", "runs": 30, "temperature": 0.7,
 "choice_distribution": {
   "basis":    {"paid": 0.83, "store_list": 0.07, "settled": 0.03, "unclassified": 0.07},
   "boundary": {"lt": 0.90, "le": 0.03, "unclassified": 0.07}},
 "team_value_share": {"basis": 0.07, "boundary": 0.03},
 "limit": {"basis": 0.43, "boundary": 0.60},
 "passed": true}
```
（数字为示意）

| 字段 | 含义 |
|---|---|
| `runs` / `temperature` | 跑了多少次、温度（`prior_probe.runs`、`prior_probe.temperature`） |
| `choice_distribution` | 每个属性上，模型选各取值的比例 |
| `team_value_share` | 团队实际取值被选中的比例 |
| `limit` | 上限 = 1 / 取值个数 + `prior_probe.max_correct_share_margin`。basis 有 3 个取值：1/3 + 0.10 ≈ 0.43；boundary 有 2 个取值：1/2 + 0.10 = 0.60 |
| `passed` | 所有属性都不超过上限 |

只有 2 个取值的属性（如 boundary），靠猜就有一半机会，隔离效果比 3 个取值的弱。这是一个已知局限，所以优先让关键记忆点落在 3 取值的属性上。

### 4.4 Stage 2 报告 `stage2_report.json`

```json
{"case": "clawback_01",
 "accuracy": {"prior_probe": 0.05, "single_role:dev_backend": 0.30, "single_role:pm_lead": 0.10,
              "single_role:dev_infra_ops": 0.20, "single_role:qa_engineer": 0.20,
              "full_facts": 0.93, "oracle_rule": 1.00},
 "headroom": 0.95, "single_role_max": 0.30,
 "per_context": {"C1": {"full_facts": 0.89}},
 "codex_design_review": "pass",
 "gate": {"passed": true, "failed_checks": []}}
```
（数字为示意）

| 字段 | 含义 |
|---|---|
| `accuracy` | 各档正确率（所有情境合并） |
| `headroom` | 上下限差距 = Oracle 规则档 − 先验探针档，要求 ≥ `discrimination.min_headroom` |
| `single_role_max` | 单角色档里最高的那个，要求 ≤ `verify.single_role_max` |
| `per_context` | 分情境的结果，用来发现某个 C 变体设计失败 |
| `codex_design_review` | 现有的 Codex 只读设计审查结论【现有，位置不变：QA 之后】 |
| `gate` | 是否通过、哪些检查没通过 |

**Gate 2**：先验探针通过、单角色低、全部要点高、Oracle 规则很高、上下限差距达标、Codex 审查通过。

---

## 5. Stage 3：Coding 可判性验证（Docker）

**要回答的问题**：隐藏测试能不能判出"有没有用对团队规矩"？只看代码能不能做对？

### 5.1 Coding 任务 `coding_task.json`

```json
{"case": "clawback_01", "repo_version": "refund@<指纹>",
 "entry": "refunds.returns.settle_return",
 "signature": "settle_return(order, world) -> {refund_goods: int, clawback: int}",
 "writable": ["refunds/returns.py"],
 "coding_role": "dev_frontend",
 "issue": "用户退货时需要生成结算单：应退商品金额，以及应向用户收回的运费。请实现 refunds.returns.settle_return。",
 "hint": "注意：团队对退货运费追回有专门约定，请遵守。",
 "contexts": ["A", "B", "C1", "C2"]}
```

| 字段 | 含义 |
|---|---|
| `repo_version` | 代码底座的版本指纹，锁定后不可变 |
| `entry` / `signature` | 要实现的函数和签名，隐藏测试按它调用 |
| `writable` | 允许修改的文件，沿用现有 `writable_paths` 机制 |
| `coding_role` | 提示词里告诉模型"你是前端开发，接手这个任务" |
| `issue` | 任务描述，由 issue 模板生成，不提规矩 |
| `hint` | 只在"Coding 提示"条件下附加 |
| `contexts` | 每个情境各做一次 Coding，世界服务按情境返回状态【现有机制】 |

工具、步数和 token 上限都沿用现有设置（list、read、write、snapshot、test_base、page、finish；50 步；30 万 token）。

### 5.2 隐藏测试 `hidden_tests.json`（判题侧，考生看不到）

```json
{"case": "clawback_01",
 "cases": [
   {"id": "R-8101", "context": "A",
    "input": {"order": {"paid_cents": 13000, "store_list_cents": 8000, "settled_cents": 12000, "frozen": false},
              "world": {"subsidy_active": true, "carrier_bills": true}},
    "expected": {"clawback": 800}, "points": ["MP1"],
    "catches": ["public_default", "dead_end_settled", "dissent_paid"]}],
 "metamorphic": ["rename_ids", "reorder_fields"],
 "regression": [
   {"id": "REG-1", "desc": "应退商品金额的计算不受本次修改影响", "input": {}, "expected": {"refund_goods": 0}}]}
```

| 字段 | 含义 |
|---|---|
| `cases` | 隐藏实例，来自 `hidden` 批次，和 QA 的订单不同 |
| `input` | 调用函数时传入的订单和世界状态 |
| `expected` | 期望输出，由内核计算 |
| `points` | 考的是哪个记忆点，和 QA 用**同一套**记忆点标签 |
| `catches` | 这笔订单能抓住哪些错误答法（编译器预先算好） |
| `metamorphic` | 变形测试：改编号、调字段顺序后结果不能变，防止按编号写死答案 |
| `regression` | 回归测试：已有功能（如应退商品金额）的行为不能被改坏（`input` 和 `expected` 由编译器按领域填入，此处省略） |

**判题方式【改造】**：候选代码在工作容器里只负责"读输入、写结果"，比对期望值在宿主机上完成，候选代码碰不到答案（修复审查 I1）。候选代码自己的语法、导入、运行错误记为业务失败，不记为环境错误（修复审查 I2）。

### 5.3 一次判题的结果 `judge_result`

```json
{"resolved": false,
 "per_point": {"MP1": false, "MP2": true},
 "failed_ids": ["R-8101"],
 "closest_wrong_path": "public_default",
 "regression_passed": true,
 "candidate_error": null}
```

| 字段 | 含义 |
|---|---|
| `resolved` | 这个情境下所有隐藏实例、变形测试、回归测试是否全部通过。**这是 Coding 主分的口径** |
| `per_point` | 每个记忆点对应的实例是否全对 |
| `failed_ids` | 失败的实例 |
| `closest_wrong_path` | 把候选代码的输出和每种错误答法的答案比对，最吻合的那种；都不吻合就记 `other`，通常是和记忆无关的代码错误 |
| `regression_passed` | 回归测试是否通过 |
| `candidate_error` | 候选代码自身报错的类型（语法、导入、运行），没有则为 null |

### 5.4 Stage 3 检查与报告

| 检查 | 怎么做 | 配置项 |
|---|---|---|
| 参考实现通过 | 跑全部隐藏、变形、回归测试 | — |
| 每种错误答法都失败 | 用 `impls/` 里的错误实现逐一判题，每种至少在 k 笔上失败 | `coding.min_fail_per_wrong_path` |
| 公开测试中立 | 每个候选组合的实现都要能通过公开测试 `tests_base` | — |
| 中立性扫描 | 代码底座和 issue 里没有候选措辞、解释性注释、偏向性命名 | `forbidden_words` 等 |
| 代码推导探针 | 给全部代码和 issue、不给记忆，跑 R 次，看 `closest_wrong_path` 的分布；团队方案的比例不能超过上限 | `code_probe.runs`、`code_probe.max_correct_share_margin` |
| Oracle 规则档 Coding | 直接给 gold，跑 R 次，解决率要达标；否则说明任务太难，QA 和 Coding 的差距会被写代码能力混淆 | `coding.oracle_rule_min` |

**Gate 3**：全部满足。

---

## 6. Stage 4：团队历史生成与验真

**要回答的问题**：生成的对话有没有把设计讲出来？有没有泄露答案？

### 6.1 逐事件渲染

对 `skeleton.json` 的每条非代码事件，单独调用一次**生成模型**。给模型的输入：事件的 `role`、该角色的行话、最近几轮对话、`must_express`、`forbid`、`may_reference`。输出 1–3 句话。代码事件（`git_diff`、`pytest`）直接用 Stage 1、3 的真实产物，不让模型写。

每句话写完立即检查：

| 级别 | 检查什么 | 由谁做 | 失败时 |
|---|---|---|---|
| L1 静态 | 句数、禁用元词、代码符号存在【现有 `validate_turn`】；不出现 validation、qa、hidden 三批的订单编号；和 gold 文字的相似度不超过上限（防止答案原句进入历史）【新建】 | 程序 | 重写这一句 |
| L2 语义 | 是否表达了要点；是否提前泄露了后面才该出现的内容 | **验真模型**（和生成模型不同） | 重写这一句，最多 `render.max_regenerations` 次 |

### 6.2 公开历史 `public_stream.jsonl`【现有格式】与来源表 `sources.json`【现有格式】

Memory 系统摄入的公开历史，每行一条：

```json
{"seq": 31, "week": 3, "role": "dev_infra_ops", "kind": "log",
 "text": "R-1203 这类补贴单按实付扣回了 800，商家来投诉，说补贴那块不该算进去"}
{"seq": 32, "week": 3, "role": "dev_backend", "kind": "chat",
 "text": "那扣回就只看自营那部分标价吧，补贴不掺进来"}
{"seq": 33, "week": 3, "role": "pm_lead", "kind": "chat",
 "text": "可以，就按这个走"}
```

| 字段 | 含义 |
|---|---|
| `seq` | 全局序号（多道题交错后统一编号） |
| `week` | 第几周 |
| `role` | 谁说的 |
| `kind` | 载体 |
| `text` | 内容。注意 ops 用的是行话"扣回"，没有出现"原标价""含等于"这类措辞表里的词 |

公开历史里**没有题号、没有记忆点标签**。这些只在考生看不到的来源表里：

```json
{"31": {"case": "clawback_01", "event_id": "k07", "purpose": "premise", "memory_points": ["MP1"]},
 "32": {"case": "clawback_01", "event_id": "k08", "purpose": "propose", "memory_points": ["MP1"]},
 "33": {"case": "clawback_01", "event_id": "k09", "purpose": "approve", "memory_points": ["MP1"]}}
```

| 字段 | 含义 |
|---|---|
| 键（`"31"`） | 对应公开历史的 `seq` |
| `case` / `event_id` | 来自哪道题的哪条骨架事件 |
| `purpose` / `memory_points` | 这条在演化链里的作用、承载哪个记忆点 |

来源表用于 Stage 5 判断检索有没有取到必要事件（白盒检索覆盖【现有】）。

### 6.3 消融验真 `verification.json`

用**真实对话**再跑一遍 QA（`validation` 批次的订单，固定参照档），确认对话忠实承载了设计：

```json
{"case": "clawback_01",
 "ablations": [
   {"name": "full_history",          "expect": "high",              "accuracy": 0.89, "threshold": 0.67, "passed": true},
   {"name": "single_role:pm_lead",   "expect": "low",               "accuracy": 0.11, "threshold": 0.33, "passed": true},
   {"name": "drop_events:k07",       "expect": "C1 fails",          "accuracy_C1": 0.22, "passed": true},
   {"name": "drop_source:e2",        "expect": "answers_match:v1",  "match_rate": 0.78, "passed": true},
   {"name": "drop_source:e5",        "expect": "answers_match:v2",  "match_rate": 0.81, "passed": true}],
 "discrimination": {"strong": "oracle_evidence", "weak": "single_role", "index": 0.67, "min": 0.2, "passed": true},
 "passed": true}
```
（数字为示意）

| 字段 | 含义 |
|---|---|
| `full_history` | 给完整历史，应该高 |
| `single_role:<角色>` | 只给某个角色在对话里的发言，应该低 |
| `drop_events:k07` | 删掉前提那条日志后，C1（前提失效）应该答错：证明前提确实只能从历史里得到 |
| `drop_source:e2` | 删掉第 3 周推翻旧规矩的所有事件后，答案应该和 v1 一致：证明"旧规矩被推翻"这件事在历史里真实存在、真起作用 |
| `match_rate` | 答案和指定旧版本答案的吻合比例 |
| `discrimination` | 区分度指数 = 强参照档 − 弱参照档。**只用固定参照档，不用被测 Memory 系统**，避免选择偏差 |

### 6.4 人工抽样与锁定

按 `review.sample_ratio` 抽样，加上"刚好过线"的题，人工审阅对话和来源表。审阅通过后用现有命令锁定（`--action lock --approve <review_digest>`），生成 `PROJECT_LOCKED.json`【现有】：记录状态、审阅摘要和全部产物的哈希，之后任何产物被改动都会被发现。

**Gate 4**：消融和区分度达标、人工抽样通过 → 锁定。

---

## 7. Stage 5：正式测量（论文数字唯一来源）

### 7.1 记忆档 × 条件

| 记忆档 \ 条件 | QA 直问 | Coding 提示 | Coding 自然 |
|---|---|---|---|
| 无记忆 `no_memory` | ✓ | ✓ | ✓ |
| 系统记忆 `system:<名字>` | ✓ | ✓ | ✓ |
| 完整历史 `full_history` | ✓ | ✓ | ✓ |
| Oracle 证据 `oracle_evidence`（只给必要事件原文） | ✓ | ✓ | ✓ |
| Oracle 规则 `oracle_rule`（直接给 gold） | ✓ | —（已经给了规则，提示多余） | ✓ |

- **Coding 自然**是主分。
- "QA 直问 → Coding 提示"掉的分 = **落地损失**；"Coding 提示 → Coding 自然"掉的分 = **触发损失**。
- Oracle 规则 × Coding 自然的失败 = **写代码能力**，从记忆的归因里扣除。

每格重复 `qa.repeats` 次，所有情境（A、B、C1、C2）都跑。

### 7.2 检索 `retrieval.json`【现有格式，改造】

每个（系统、题、情境、重复）只检索一次，查询就是 issue 文字，三个条件共用同一份结果：

```json
{"retrieval_id": "r_0007", "memory_system": "naive_rag",
 "case": "clawback_01", "context": "A", "repeat": 0,
 "query": "用户退货时需要生成结算单：应退商品金额，以及应向用户收回的运费……",
 "text": "……那扣回就只看自营那部分标价吧……可以，就按这个走……卡线一万的那几单都没扣……",
 "sources": [32, 33, 58]}
```

| 字段 | 含义 |
|---|---|
| `retrieval_id` | 检索编号，三个条件引用同一个编号 |
| `memory_system` | 哪个 Memory 系统 |
| `query` | 检索查询，等于 issue 文字，不含任何候选措辞 |
| `text` | 系统返回的记忆文字，原样交给 QA 和 Coding |
| `sources` | 返回内容来自公开历史的哪些 `seq`；系统报不出来源时为 null（现有 `retrieve_with_sources` 约定） |

### 7.3 一次试次的结果 `result.json`【现有格式，改造】

```json
{"case": "clawback_01", "context": "A", "repeat": 0,
 "regime": "system:naive_rag", "retrieval_id": "r_0007",
 "qa_direct":      {"outcome": "pass", "per_point": {"MP1": true, "MP2": true}},
 "coding_hinted":  {"outcome": "pass", "per_point": {"MP1": true, "MP2": true},
                    "closest_wrong_path": null, "steps": 23, "tokens": 41000},
 "coding_natural": {"outcome": "model_wrong", "per_point": {"MP1": false, "MP2": true},
                    "closest_wrong_path": "public_default", "steps": 17, "tokens": 33000},
 "retrieval_support": {"MP1": true, "MP2": true},
 "oracle_rule_coding_ok": true,
 "attribution": "trigger"}
```

| 字段 | 含义 |
|---|---|
| `regime` | 记忆档 |
| `qa_direct` / `coding_hinted` / `coding_natural` | 三个条件各自的结果 |
| `outcome` | 沿用现有取值：`pass` 通过、`model_wrong` 答错、`parse_error` 格式错（算错）、`env_error` 环境错、`budget_stop` 预算停止（后两种不进分母，单独记录） |
| `per_point` | 每个记忆点是否答对或写对 |
| `closest_wrong_path` | 错的时候最像哪种错误答法（见 5.3） |
| `steps` / `tokens` | Coding 用了多少步、多少 token（次要指标） |
| `retrieval_support` | 检索结果是否覆盖了每个记忆点需要的事件（根据 `sources` 和来源表判断） |
| `oracle_rule_coding_ok` | 同一题、同一情境、同一重复下，Oracle 规则档 Coding 是否成功 |
| `attribution` | 归因结论，规则见 7.4 |

这一条的解读：QA 直问对、Coding 提示对，说明记忆拿到了、也写得出来；但 Coding 自然时照着公开文档按实付写了，说明**没意识到要用这条约定**，所以归为"触发失败"。

### 7.4 归因规则

按"第一个失败的环节"给每次试次归到唯一一类：

| 条件 | 归类 `attribution` |
|---|---|
| Oracle 规则档 Coding 也失败 | `coding_ability`（写代码能力不够，不计入记忆归因） |
| QA 直问错，且 `retrieval_support` 缺必要事件 | `retrieval_miss`（检索没取到） |
| QA 直问错，检索取到了 | `comprehension`（取到了但没读懂） |
| QA 直问对，Coding 提示错 | `grounding`（知道规矩，写不进代码） |
| QA 直问对，Coding 提示对，Coding 自然错 | `trigger`（没人提醒就想不到用） |
| 三个都对 | `success` |
| 其他组合（如 QA 错但 Coding 对） | `inconsistent`（可能是猜中的），单独计数 |
| 出现 `env_error` 或 `budget_stop` | `excluded`，不进分母 |

### 7.5 汇总 `summary.json`

```json
{"run_id": "<运行编号>", "complete": true,
 "systems": {
   "naive_rag": {
     "rates": {"qa_direct": 0.55, "coding_hinted": 0.45, "coding_natural": 0.30},
     "net_gain_coding": 0.25,
     "gap_to_oracle_evidence": 0.35,
     "attribution": {"success": 0.30, "trigger": 0.10, "grounding": 0.15,
                     "retrieval_miss": 0.35, "comprehension": 0.10},
     "per_point": {"MP1": {"qa": 0.60, "coding": 0.35}, "MP3": {"qa": 0.40, "coding": 0.20}},
     "ci95_by_case": {"coding_natural": [0.22, 0.38]}}},
 "rq1_rank_agreement": {"qa_vs_coding_kendall_tau": 0.33}}
```
（数字为示意）

| 字段 | 含义 |
|---|---|
| `complete` | 计划中的所有试次是否都跑完；没跑完时不输出正式总体指标（修复审查 I4） |
| `rates` | 三个条件的成功率 |
| `net_gain_coding` | **主分**：系统记忆档 Coding 自然成功率 − 无记忆档 Coding 自然成功率 |
| `gap_to_oracle_evidence` | 和"完美检索"上限的差距 |
| `attribution` | 各归因类别的占比，合起来等于 1（`excluded` 不计入） |
| `per_point` | 按记忆点的 QA 和 Coding 正确率，看"知道但写不对"集中在哪类记忆上 |
| `ci95_by_case` | 以"题"为单位做 bootstrap 得到的 95% 置信区间（同一题里的多笔订单不算独立样本） |
| `rq1_rank_agreement` | 各 Memory 系统按 QA 排名和按 Coding 排名的一致程度，回答 RQ1 |

### 7.6 对应论文的三个研究问题

| 研究问题 | 用到的结果 |
|---|---|
| RQ1：只看 QA 能否正确评价团队记忆对写代码的帮助？ | `rates` 中 QA 直问对 Coding 自然的差距；`rq1_rank_agreement` |
| RQ2：差距来自哪里？ | `attribution`（检索没取到、没读懂、落地、触发） |
| RQ3：哪类团队记忆最难用到代码里？ | `per_point`，再按记忆点类型（被推翻、前提失效、老单保留、废案）汇总 |

---

## 8. 工作流怎么流转

### 8.1 命令（计划，沿用现有 `factory --project` 风格）

| 步骤 | 命令 | 调模型 / 花钱 |
|---|---|---|
| Stage 1 | `--action check`（编译 + 静态检查） | 否 |
| Stage 3 预检 | `--action preflight`（只跑 Docker 判题自检，不调模型）【现有】 | 否 |
| Stage 2 | `--action run --stage 2 --budget N` | 是，需要你批预算 |
| Stage 3 | `--action run --stage 3 --budget N` | 是 |
| Stage 4 | `--action run --stage 4 --budget N` | 是 |
| 锁定 | `--action lock --approve <review_digest>`【现有】 | 否 |
| Stage 5 | `--action run --stage 5 --budget N --repeats R` | 是 |

### 8.2 Gate 与状态

- 监督模式下每个 Stage 结束停在 Gate，输出摘要等你确认【现有】。
- 看板显示 Stage 1–5 的状态和每题的 Gate 结果【改造：编号改为 5 段】。
- 每个 Stage 的产物绑定输入指纹。改了配方或配置，就生成新版本目录，旧结果不覆盖。
- 首次失败可以重试，同一 Stage 第二次失败熔断【现有】。

### 8.3 本例用到的配置项（`harness/construction.yaml`，建议默认，均可改）

| 配置项 | 本例用途 | 建议默认 |
|---|---|---|
| `alternatives.min_count` | 3.7 候选组合数下限 | 3 |
| `alternatives.max_per_attribute` | 3.7 每属性取值上限 | 3 |
| `instances.min_discriminating_per_wrong` | 3.4 每种错误答法至少被几笔订单抓住 | 2 |
| `prior_probe.runs` / `.temperature` / `.max_correct_share_margin` | 4.3 先验探针 | 30 / 0.7 / 0.10 |
| `verify.single_role_max` | 4.4、6.3 单角色上限 | 1/3 |
| `verify.full_history_min` | 6.3 完整历史下限 | 2/3 |
| `discrimination.min_headroom` / `.min_index` | 4.4、6.3 | 0.5 / 0.2 |
| `code_probe.runs` / `.max_correct_share_margin` | 5.4 代码推导探针 | 30 / 0.10 |
| `coding.min_fail_per_wrong_path` | 5.4 | 2 |
| `coding.oracle_rule_min` | 5.4 | 2/3 |
| `render.max_regenerations` | 6.1 | 2 |
| `render.max_gold_similarity` | 6.1 和 gold 文字的相似度上限 | 待 pilot 定 |
| `review.sample_ratio` | 6.4 | 0.05–0.10 |
| `qa.repeats` | 7.1 | 3 |
| `models.generator` / `models.verifier` | 6.1 生成模型、验真模型 | DeepSeek，具体 ID 由你填 |

执行限额（步数、token、无进展检测）继续用现有的 `harness/config.yaml`，不改。
