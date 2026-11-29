# CodeTeamMem 构题流程重设计（V2）

状态：设计讨论稿，经用户逐项认同；**尚未实施**。本文只记录方向与规则，不修改 `SPEC.md`（只读总纲）、已锁定产物或现有代码。与 SPEC 冲突之处列在"待定事项"，须用户拍板。
文中标注：【现有】仓库已有；【改造】在现有基础上修改；【新建】尚不存在。所有数值为**建议默认值，均须做成配置项**，未经实测。

**目标（所有改动的判断标准）**：做一个 Coding 场景下的团队记忆 benchmark——衡量 Memory 系统能否帮接手者写对"只看代码写不对、只有记住团队历史才写得对"的代码。主分是 Coding；QA 用于前期设计验证，以及与 Coding 对比（证明仅有 QA 不足以评价团队记忆）。与目标无关的改动不做。

本文分四部分：第一部分 团队记忆构造；第二部分 工作流（5 个 Stage）；第三部分 QA；第四部分 Coding 与正式测量。完整示例见 DESIGN_V2_EXAMPLE.md。

---

## 第一部分：团队记忆构造

### 1.1 为什么要改

现有流程是"先写答案，再倒推历史"：人工写 seed 的 gold 与 facts → QA 校准 → 人工写底座/参考实现/隐藏测试/错解 → 模型按幕说出事实 → 盲测 → 锁定。存在的问题：

1. **答案原句进入历史**：facts 与 gold 常一字不差（如 refund_four/amount 的 `facts.basis` = `gold.rule`），Memory 只需检索一句话，测的是检索而非团队记忆。
2. **同一规矩人工写多遍**：gold、facts、B1/B2 文案、expected、参考实现、examples.json、错解等约 8 处，一致性靠人。
3. **考试实例少且固定**：A/B/C 共用几笔订单，隐藏测试与可见样例相同，按 ID 写死答案也能通过。
4. **没有真正被推翻的共识**：现有 seed 均 `history_overwrites: 0`，旧方案只是"提议过"，测不到过时共识陷阱。
5. **单角色不足靠答题间接证明**，不是结构保证；每题从零写，无法批量。

### 1.2 三条核心原则（硬约束）

**原则一：剥离模型自身能力。** 测的必须是记忆，不是模型的工程常识或推理能力。
- 每个决策点至少有 N 个候选方案（默认 3），**每个在工程上都正确**，不允许"好做法 vs 坏做法"。
- 选哪个只取决于团队特有、虚构的业务原因（某种对账口径、客服承诺等）。
- 优先"约定型"规矩（余数归属、口径选择、日切方），少用"工程判断型"（同步/异步），后者模型常识容易猜中。
- 难度放在**记忆侧**，逻辑侧设上限：直接告知完整规则（Oracle 规则档）时正确率须足够高。
- 用**先验探针**实测模型偏好，用**反平衡**消除偏好（见 1.6）。

**原则二：代码不可推导。** 即使给出全部代码，仍须多选一。
- 代码只记录"已经决定的地方"，考题考**代码未覆盖的新情况**；现有代码对新情况能合理推广出多种做法，团队记忆决定是哪一种。
  例：代码已有整单退款退全部运费；任务是新增部分退款——不退、按比例退、首次全退都与现有代码一致。
- 代码中立：无解释性注释【现有 `clean_why`】、命名不偏向任何候选、基础测试不断言区分性结果、各候选所需的工具函数同样顺手（对称）。
- 用**代码推导探针**（给全部代码、无记忆）实测，正确方案不得占优。

**原则三：这是团队记忆，不是个人记忆。** 若历史只是一个人的日记拆成几段，就与现有记忆 benchmark 无区别。必须体现：

| 团队要素 | 在题目中的体现 | 状态 |
|---|---|---|
| 信息分散在角色间 | 必要事实分布于 ≥ K 个角色，任一角色单独不足（骨架层结构保证 + 行为验证） | 【现有】O1/单角色盲测；结构保证【新建】 |
| 角色行话不同 | 同一件事不同角色用不同词（"对平/对账口径/差 1 分"），检索须跨越用词 | 【新建】角色行话表 |
| 权威与拍板 | 提议 ≠ 决定；pm_lead 拍板才生效；加入"无权威异议"（拍板后有人随口反对，未被采纳） | 拍板权【现有 SPEC】；无权威异议【新建】 |
| 证据来自不同角色 | 前提只出现在运维日志、QA 复现等载体中 | 【现有】O3 |
| 跨角色接手 | 考生扮演的角色未参与原讨论（如前端实现后端与 PM 定的规则） | S4【现有】；明确考生角色【改造】 |
| 跨角色契约 | 一方的决定约束另一方的实现 | 维度【现有】 |

### 1.3 构造流程

指导思想：先结构后文字，先代码后对话；能用程序保证的不交给模型和人工；只有对话措辞交给模型，且每次只渲染一个事件。早期讨论中的"8 层流水线""6 步流程"已统一为**第二部分的 5 个 Stage**，以第二部分为准。

人工准备（Stage 之前，取代现在手写完整 seed）：
- **领域包**：一个业务领域的可复用素材——代码底座、若干 slot、实体生成器、外部世界规则、角色行话、公开默认政策。
- **演化操作**：propose / decide / decide+scope+legacy / add_exception / dissent，对应 SPEC 的 E/O 轴（见第三部分 3.4）。
- **配方**：每题一份，写明用哪个 slot、演化链、让哪些前提失效。

### 1.4 slot（规则槽位）：唯一定义来源

slot = **决策点 + ≥ N 个合理候选方案 + 判别器**。现有 seed 的 `target_slot`【现有】只是名字，V2 将其升级为可执行定义。规矩只在 slot 中定义一次，其余全部推导：

| 需要的东西 | 现在 | V2 |
|---|---|---|
| gold 文字 | 人工写 | 接手时刻的参数/方案 + 措辞表拼出 |
| QA / 隐藏测试期望值 | 人工算 | 实例生成器造新实例，判别器/内核计算 |
| 区分性实例 | 人工挑 | 程序保证每个错误候选至少被一个实例抓住 |
| 典型错解 | 人工写 | 每个错误候选、废案、旧版本、公开默认都自动成为错解 |
| C 情境答案 | 人工算 | 改前提，按回退规则换方案后重算 |
| 兄弟题 | 不存在 | 同一 slot 换团队选择 / 换演化路径 |

**四种判别器**：

| 判别器 | 适用 | 判法 |
|---|---|---|
| 计算型 | 参数类规矩（金额、门槛、范围、日切） | 内核函数算答案，比较输入输出 |
| 行为型 | 只在特殊情况下才显出区别的决策 | 外部世界服务【现有】注入故障/边界场景【改造】，检查性质而非写法 |
| 结构型 | 明确的边界约定（谁能调谁、必须经过哪层） | 依赖/调用静态检查【新建】，仅用于边界清楚处 |
| 诊断型 | 调试经验复用 | 复现症状，判是否修在根因；只修症状的补丁与团队已排除的方向被抓住 |

**没有任何可观察行为差异的决策（如"选某数据库因为团队熟悉"）不进 Coding 评测，至多作 QA。** 这与核心定义"团队记忆 = 可验证的下游工程收益"一致，论文中如实说明范围。

### 1.5 难度旋钮（全部放在记忆侧）

| 旋钮 | 考记忆的什么能力 |
|---|---|
| 属性数量 | 多处信息拼完整 |
| 演变链长度 | 追到最新版本 |
| 局部更新（每次只改一个属性） | 合并多次修改为当前完整状态 |
| 废案数量 | 区分提议与生效 |
| 分版本适用（新规则只对新单，老单按旧规则） | 同时记住多个版本及其适用范围 |
| 时间距离 | 早期信息不被遗忘或挤掉 |
| 角色分散度 | 跨角色拼接 |
| 信息载体（对话/日志/diff/测试输出） | 从非对话材料取信息 |
| 相似干扰（其他 slot 的近义讨论） | 抗混淆 |
| 无权威异议 | 识别谁的话算数 |

考试实例按"漏掉哪条记忆会答错"设计，错误模式本身即诊断画像（例：只错"老单"实例 = 丢了适用条件）。计分同时报告**按实例/记忆点**（诊断）与**按题**（统计单位；同题实例不视为独立样本）。

### 1.6 先验探针与反平衡

- **先验探针【新建】**：不给记忆、不给代码，模型（可多个）做 R 次，用判别器把每份答案归类到所选候选，得到选择分布。正确方案占比超过上限则不入库。
- **代码推导探针【改造现有 B0 Coding】**：给全部代码、不给记忆，同样记录选择分布。现有 B0 只记对错且仅 3 次，不足以反映偏好。
- **反平衡【新建】**：同一 slot 生成 S 道兄弟题，团队分别选择不同候选（业务原因随之更换），放入不同项目。模型偏好在整体上带不来收益；可分别报告"团队决定与模型偏好一致/相反"两组成绩（待实测的潜在发现：记忆与先验冲突）。

### 1.7 入库门槛

全部满足才入库；不通过的题丢弃并记录原因，报告筛除率。

1. 候选数 ≥ N，全部工程合理（人工审领域包时确认）。
2. 判别器自检：参考实现全通过；每个错误候选（含公开默认、废案、旧版本）至少被一个判别器抓住。
3. 先验探针、代码推导探针：正确方案不占优。
4. 代码中立性扫描通过。
5. 骨架结构：必要事实分布于 ≥ K 个角色，无单角色持有全部；时间顺序正确；评测实体不出现在历史中。
6. 渲染逐事件通过 L1/L2。
7. L3 消融：完整历史高分；无历史、单角色低分；删关键前提事件后答错；删推翻事件后答成旧规则。
8. Oracle 规则档足够高；无记忆档足够低。
9. 每个 slot 有满足数量的反平衡兄弟题。

### 1.8 配置项（全部可改，数值为建议默认）

实施时放入**新的构题配置文件**（如 `harness/construction.yaml`【新建】），不改现有已冻结的执行配置 `harness/config.yaml`。代码中不得硬编码这些阈值。

| 配置项 | 含义 | 建议默认 |
|---|---|---|
| `alternatives.min_count` | 每个决策点最少候选数 | 3 |
| `alternatives.max_per_attribute` | 每个属性候选上限（对应 SPEC "≤3"） | 3 |
| `prior_probe.runs` | 先验探针每个模型运行次数 | 30 |
| `prior_probe.models` | 参与探针的模型列表 | 待定 |
| `prior_probe.temperature` | 探针温度（需 >0 才能得到分布） | 0.7 |
| `prior_probe.max_correct_share_margin` | 正确方案占比上限 = 1/候选数 + 该余量 | 0.10 |
| `code_probe.runs` | 代码推导探针运行次数 | 30 |
| `code_probe.max_correct_share_margin` | 同上 | 0.10 |
| `counterbalance.siblings_per_slot` | 每个 slot 的兄弟题数 | = 候选数 |
| `team.min_roles_for_required_facts` | 必要事实至少分布在几个角色 | 2 |
| `team.require_unauthorized_dissent` | 是否必须包含无权威异议事件 | true |
| `difficulty.<档位>.attributes` | 各难度属性数范围 | easy 2–3 / medium 3–4 / hard 4–6 |
| `difficulty.<档位>.chain_length` | 各难度演变事件数范围 | easy 2–3 / medium 4–5 / hard 6–8 |
| `render.max_regenerations` | 单事件最多重写次数，超过则弃题 | 2（与现有一致） |
| `render.max_sentences` | 每条发言句数上限 | 3（与现有一致） |
| `verify.full_history_min` | 完整历史最低正确率 | 2/3 |
| `verify.single_role_max` | 单角色最高正确率 | 1/3 |
| `verify.ablation_runs` | 每项消融的运行次数 | 3 |
| `verify.oracle_rule_min` | Oracle 规则档最低正确率 | 0.9 |
| `verify.no_memory_max` | 无记忆档最高正确率 | 1/候选数 + 0.10 |
| `instances.qa_count` / `instances.coding_count` | 每题 QA / 隐藏测试实例数（两批互不重叠） | 10 / 20 |
| `instances.min_discriminating_per_wrong` | 每个错误候选最少区分实例数 | 2 |
| `review.sample_ratio` | 每批人工抽样比例 | 0.05–0.10 |
| `review.include_borderline` | 边缘题是否必审 | true |
| `models.generator` / `models.verifier` | 生成与验真模型（优先两个不同的 DeepSeek 模型） | DeepSeek，ID 由用户填 |
| `keyframe.max_attempts` | Codex 写单个代码关键帧的最多尝试次数，超过则退回模板 | 3 |

### 1.9 各维度落地顺序

| 维度 | 主要判别器 | 计划 |
|---|---|---|
| unwritten_business_constraint | 计算型 | 第一批 |
| cross_role_contract | 计算型 + 行为型 | 第一批 |
| dynamic_knowledge_supersession | 不单独成类，以演变链叠加在其他维度上 | 随行 |
| architectural_rationale | 行为型 + 结构型；须找"几种架构都对、按业务原因选"的情况 | 第二批，先做 1–2 个样例 |
| procedural_debugging_reuse | 诊断型 | 第三批，先做样例 |

### 1.10 已定事项

1. **SPEC "单段竞争规则/候选值 ≤ 3"**（用户授权由负责人决定）：解释为"**每个属性**的候选值 ≤ 3"，不修改只读的 SPEC。理由：该条的本意是避免一段讨论里候选过多、答案含糊；按属性限制保留了这一本意，同时允许多属性、长演变链。难度改用"属性数 × 演变链长度"刻度（见 1.8 `difficulty.*`）。
2. **候选数 ≥ 3** 是对 SPEC"至少一个替代方案"的加强，不冲突，论文中写明。
3. **领域来源**（负责人决定）：**合成领域 + 仿真风格代码底座**，不用真实开源仓库，也不挖掘真实 PR。理由：
   - 真实开源仓库很可能出现在模型训练数据里，模型可能"见过"答案，违反原则一；
   - 真实仓库的现有代码往往已体现团队决定，难以满足原则二（代码不可推导）；
   - 真实 PR 讨论无法提供"≥ 3 个等价候选 + 判别器"的受控结构。

   代价：introduction 草稿中"real-world repositories"的说法需改为如实描述（受控合成、贴近真实业务）。这属于叙事调整，写论文时再与用户确认措辞。
   **数量**：先用 1 个领域（复用现有退款售后底座）做 pilot，测出单题成本和区分度；之后扩到 3–4 个领域（候选：退款售后、优惠促销、库存履约、账单结算），每个领域 5–10 个 slot。乘以反平衡兄弟题，预计约 50–120 道题，**仅为估算**，以 pilot 实测为准。
4. **代码关键帧**（负责人决定）：**Codex 写 + 判别器测试裁决**；连续失败 `keyframe.max_attempts` 次时退回模板拼装，并在批次摘要中记录。理由：比模板更真实、更多样；正确性由测试自动裁决，不依赖人。风险：Codex 写代码习惯加解释性注释、起有倾向的命名，会违反原则二，所以每个关键帧都必须过代码中立性扫描（1.7 第 4 项）。
5. **探针与验真模型**（用户决定）：用户选择生成与验真均使用 CODETEAMMEM_MODEL=`deepseek-v4-1-flash-260910`。承认同模型生成、验真的相关误差与独立性局限；配置必须显式 `models.same_model_limitation: true` 才允许相同模型。以提高人工抽样比例 `review.sample_ratio: 0.15` 补偿，但不能据此宣称消除了相关误差。
6. **现有 C01、refund_four 结果定性为 V2 前的 pilot**，不作论文正式数字。

### Round 3 用户已决定（2026-11-26）

A. 所有 QA（Stage 2 各档、Stage 4 消融、Stage 5）先逐步说明推理，再在明确 FINAL 块内给最终严格 JSON。仅解析最终块；块内围栏、额外键、漏 ID、重复键、布尔/浮点代替整数仍为 parse_error。`qa.max_output_tokens` 移入 construction，默认 4096；冻结的 execution 配置不变。

B. Gate 2 的 can-do 使用逐实例准确率：oracle_rule ≥ verify.oracle_rule_min（0.9）、full_facts ≥ verify.full_history_min（2/3）、oracle−prior ≥0.5。single_role 使用每个角色×每个情境整批全对率，最大值≤1/3，不能先跨情境平均。parse_error 保留固定分母；负对照将其视为可能全对构造上界。不再是 PENDING。另报告机会校正率 `(accuracy−chance)/(1−chance)`；chance 是每订单在不同可达输出上均匀独立猜测的平均命中率，整批为各订单命中率乘积，不是均匀抽一个候选规则。

C. clawback 新增 fee=[800,600,500]、over_threshold_fee=[0,200,100]。初始800；周6 QA 证据、后端提议200、PM批准门槛外费用；周9运维提议600、PM批准仅新单，之前老单800；后端500提议被否决。公开默认800/0。`created_week` 标示费率新老单，与 `frozen` 计费冻结状态独立。候选输出必须每实例≥`instances.min_answer_space`（4），每情境独立均匀猜测整批全对概率≤`instances.max_context_guess_prob`（0.05）。编译从满足答案空间的池选取证据并补订单；必需错误路径无 witness 则失败，不减小阈值或删除要求。

D. `models.backbones` 分离 admission flash 和 comparison sol；Gate仅使用admission。sol使用OpenAI官方Responses API，key仅以环境变量名配置、model来自配置，先用官方models列表验证精确ID `gpt-5.6-sol`，不得替换模型。比较证据只写diagnostics，不能进入Gate证据。

历史两值约束冲突：原 on_stop 的 C2 ignore_world witness 必须 frozen=false；两值均输出0，无法满足 min4。项目负责人现已批准第三候选 keep_all：停收后平台仍承担运费，所有订单继续照原规则追回。团队 frozen_keep、公开 all_zero 不变；新增候选后仍须通过全部 Stage 1 检查才能进入 Stage 2。

### 1.11 下一步

见第二部分 2.4 实施顺序。

---

## 第二部分：工作流（5 个 Stage）

### 2.1 为什么由 4 个改为 5 个

现有 Stage 1 同时做"设计校验"和"QA 筛题"两件事；V2 又在前面加了编译和大量静态检查，太长，且出错时分不清是设计问题还是模型问题。拆成"设计编译（不调模型）"和"QA 设计验证（调模型、便宜）"两个 Stage，每个 Stage 只回答一个问题、各有一个 Gate。其余 Stage 顺延，结构与 Gate 机制不变。

| 旧 Stage | 新 Stage |
|---|---|
| 1 配方校验 + QA 三锚点 + Codex 设计审查 | **1 设计编译** + **2 QA 设计验证** |
| 2 Docker 底座 + Coding 校准 | **3 Coding 可判性验证** |
| 3 生成协作流 + 盲测 + LOCKED | **4 团队历史生成与验真** |
| 4 Memory 评测与榜单 | **5 正式测量** |

代码影响：`factory.py` / `project_factory.py` 的 `--stage` 取值、可视化看板的阶段编号与相关测试需同步修改；旧 pilot 产物保留原编号，不改写。

### 2.2 各 Stage 定义

每个 Stage 后有 Gate（沿用现有监督模式与"同一 Stage 失败两次熔断"）。前四个 Stage 的所有模型成绩**只用于入库判断，不进论文**；论文数字只来自 Stage 5。

**Stage 1 设计编译（不调模型）**
- 回答：这道题的设计在结构上成立吗？
- 输入：slot + 配方。
- 做：编译器生成**新格式**（见 DESIGN_V2_EXAMPLE.md 第 3 节）的时间线、事件骨架、情境、实例、错解、各版本参考实现，不输出旧 seed 格式。静态检查：候选 ≥ N 且每属性 ≤ 3；必要事实分布在 ≥ K 个角色；演化链每次生效都可观察、可消融；`decide` 只由 pm_lead 发出；每个 C 变体通过错误答法检查（第三部分 3.4）；实体隔离；难度在档位范围内。
- Gate：全部检查通过。失败：修改 slot / 配方。

**Stage 2 QA 设计验证（调模型，便宜）**
- 回答：这套团队记忆的设计有没有区分效果？在花 Docker 和对话生成成本之前，及早淘汰没有区分效果的设计。
- 输入：编译器生成的**结构化事实文本**（不是对话），因此这里验证的是"设计"本身。
- 做：先验探针（无记忆，多次、温度 > 0，记录选择分布）；单角色档（只给一个角色的事实）；Oracle 规则档；所有 C 变体与 B-近似变体。Codex 只读设计审查【现有，位置不变：QA 之后】。
- Gate：正确方案在先验分布中不占优；单角色档低；Oracle 规则档高；上下限差距 ≥ `discrimination.min_headroom`；Codex 五项审查通过。失败：回 Stage 1 改设计。

**Stage 3 Coding 可判性验证（Docker）**
- 回答：Coding 测试能否判出"有没有用对团队规矩"？只看代码能否做对？
- 做：判别器自检（参考实现通过、每个错解——错误候选 / 公开默认 / 旧版本 / 废案——至少被一个测试抓住）；隐藏测试用留出实例 + 变形关系；判题隔离；代码中立性扫描；代码推导探针（给全部代码、无记忆，记录选择分布）；**Oracle 规则档 Coding 必须能做对**（保证 Stage 5 的 QA–Coding 差距不是因为任务本身做不出来）。
- Gate：以上全部满足。失败：回 Stage 1（slot 或代码底座）。

**Stage 4 团队历史生成与验真**
- 回答：生成的历史是否真的承载了设计、且没有泄露答案？
- 做：读取 Stage 1 的事件骨架；逐事件渲染（生成模型），每句硬校验【现有】+ 禁止项（不提前说结论、不出现评测实体）+ 评测实体扫描；验真模型（同模型限制见 §1.10 第 5 项）逐事件检查"是否表达、是否提前泄露"；历史中的代码 diff 取自 Stage 1 生成的各版本实现；QA 消融（完整历史高、单角色低、删前提事件答错、删推翻事件答成旧规则）。区分度只用**固定参照档**（无记忆、单角色、Oracle 证据），**不使用被测 Memory 系统**，避免选择偏差。抽样人审后 LOCKED【现有】。
- 与 Stage 2 的区别：Stage 2 验证设计（结构化事实），Stage 4 验证渲染（对话）。问题出在哪一层一目了然。
- Gate：消融与区分度达标、抽样人审通过。失败：单事件重写 ≤ `render.max_regenerations` 次；消融不过回 Stage 1。

**Stage 5 正式测量（论文数字唯一来源）**
- 回答：各 Memory 系统在 Coding 上带来多少净收益？QA 能否代表 Coding？
- 做：五档同批运行（无记忆、系统记忆、完整历史、Oracle 证据、Oracle 规则），每次查询 `fork_frozen` 后检索一次，QA 与 Coding 共用同一检索结果【现有】。
- 报告：主分 = Coding 净收益（系统记忆 − 无记忆）及与 Oracle 的差距；QA–Coding 配对对比；按记忆点的诊断画像；按题统计。

### 2.3 保留与暂缓

保留不动：Gate 与熔断、Docker 沙箱、预算与进展检测、严格 JSON 判分、FactLedger 与分幕状态机、每轮硬校验、interleave、LOCKED、Codex 设计审查、项目模式、可视化看板、A/B/C 情境、一次检索共用。

| 暂缓或删除 | 理由 |
|---|---|
| 来源题（删除） | 与 Coding 关系太远 |
| 行为型 / 结构型 / 诊断型判别器（暂缓） | 第一批只做计算型即可跑通闭环 |
| 反平衡兄弟题（暂缓） | 先确认单题有区分度 |
| 配方自动采样器（暂缓） | 题量上来前人工写配方即可 |
| Codex 写多版本代码关键帧（暂缓） | Stage 1 生成的各版本实现已够用 |

### 2.4 实施顺序

| 顺序 | 内容 | 涉及 Stage | 调模型 |
|---|---|---|---|
| 1 | 修计分漏洞 I1、I2、I4、I6 | 3、5 | 否 |
| 2 | 删除旧流程代码；编译器最小版（1 个 slot、计算型），只输出新格式；Stage 编号改为 5 段 | 1 | 否 |
| 3 | 编译出的题跑 `check` 与 Docker `preflight` | 1、3 | 否 |
| 4 | 1–2 道题跑完整 Stage 1–5，测区分度 | 全部 | **是，须用户批预算** |
| 5 | 第 4 步达标后再补 QA 新题型、更多 slot 等 | 视情况 | 视情况 |

第 4 步是决策点：区分度不够就停下调整设计，不往后铺。

---

## 第三部分：QA

### 3.1 QA 的两个用途

1. **前期设计验证**：Stage 2（验证设计）与 Stage 4（验证渲染），及早发现没有区分效果的团队记忆设计。成绩只用于入库，不进论文（筛题成绩会被选择偏差放大，须锁定后重新测量）。
2. **与 Coding 对比**：Stage 5 中 QA 与 Coding 在同一规则、同一检索结果上配对。introduction 的立论是"仅有 QA 不足以评价团队记忆"：据 introduction 草稿，COLLABMEM 在预定义交互轨迹上评测路由与冲突处理，没有可执行仓库。本 benchmark 的增量在 Coding；QA 用于说明 QA 与 Coding 的差距，并归因 Coding 失败。可信的前提是：同一规则、同一检索内容，且 Oracle 规则档 Coding 能做对（Stage 3 门槛）。

### 3.2 题型（推荐方案）

| 题型 | 来源 | 内容 | 计分 |
|---|---|---|---|
| 应用题 | 【现有，改造】 | 给一批新实例，输出结构化结果；每个实例对准一个记忆点（某版本、余数、老单、前提……） | 主分 |
| 四要素选择题 | 【新建】 | 规则、前提、边界、状态（过时共识：对所有对象有效 / 已完全废除 / 部分仍适用 / 从未生效）；选项由 slot 的候选、废案、旧版本自动生成 | 主分 |
| 代码评审题 | 【新建】 | 从各候选的参考实现生成若干 diff，选出符合现行约定的一段；用于定位"问答对、代码错"断在哪一步 | 主分 |

### 3.3 关键细节

- 检索用 Coding 任务描述，所有题共用一次检索；查询不得含候选措辞。
- 每道题单独调用模型，避免题间互相提示。
- 选项措辞来自 slot 措辞表，与历史中的角色行话不同；选项长度和风格一致，并经先验探针确认无表面线索。
- 计分：按记忆点诊断 + 按题统计；选择题报告扣除猜测后的分数；格式错计为错但单列；温度 0 的重复不算独立样本。

### 3.4 失效设计与区分度

两类失效：
- **历史内失效**：配方 `evolution_chain` 中的操作——`propose`（O2 废案）、`decide`（生效；连续修改同一属性即 E1）、`decide` + `scope` + `legacy: keep`（老单保留）、`decide` 改掉曾生效的值（推翻）、`add_exception`（E3）、`dissent`（无权威异议）。程序检查每次生效都可观察、可消融。
- **接手时变化（C 情境）**：slot 中为每个前提声明 `world_var`、成立条件、`governs`（支撑哪些属性）；领域包声明公开回退规则。C 分两类：前提失效（如 C1，E2）按公开回退规则只回退所支撑属性；世界状态触发团队规则（如 C2）没有前提失效，参数不变，按新世界状态执行团队分支。程序生成各自世界数据和答案。

区分度保证：
1. **多个 C 变体**：前提单独失效、组合失效或世界状态触发规则，每题最多 `invalidation.max_variants_per_case` 个。
2. **按 C 类型检查错解**：前提失效检查 `team_rule_ignore_premise`、`public_default`、`previous_version`、`over_reaction`；世界状态触发检查 `ignore_world`、`public_default`、`previous_version`。每个适用错解须在 ≥ k 个实例上答错；不适用的错解不进入该情境检查。`previous_version` 使用冻结的历史参数、不再次应用当前前提回退，所有旧生效版本分别检查；缺少证据或未达门槛则拒绝该变体。
3. **失效难度旋钮**：前提出现的时间距离、载体（对话 / 日志 / 测试输出）、前提与拍板是否不同角色、用词差异、相似干扰前提、部分对象失效、组合失效。
4. **B-近似变体**：世界变化看似相关但不影响前提，正确做法是不改；考过度反应。
5. **实测**：Stage 2、4 用固定参照档计算上下限差距与区分度指数，不达标丢弃；pilot 后按实测调整旋钮默认值。

已接受的编译约定：链长计生效版本数（本例 v1–v4 为 4，不计全部 7 个操作）；`rule_state` 总是完整对象；`refund_goods = order.paid_cents` 是已决定的既有整笔商品退款行为。模型 ID、`render.max_gold_similarity`、难度障碍数上限在 pilot 前保持 `null`，不将未定阈值作为门禁；YAML 中含冒号的 `signature` 必须加引号。最小编译器已按 C 的 `kind` 分流静态检查：非空 `invalidate` 推导为 `premise_invalidation`，否则为 `world_trigger`；缺失适用错解按零证据处理。该离线检查不代表后续模型或 Docker 验收。

### 3.5 QA 配置项（建议默认，均可改）

| 配置项 | 建议默认 |
|---|---|
| `qa.apply.instances_per_case` | 10 |
| `qa.apply.min_instances_per_memory_point` | 2 |
| `qa.element.types` | rule, premise, boundary, status |
| `qa.element.options` / `qa.element.shuffle_options` | 4 / true |
| `qa.review.enabled` / `qa.review.options` | true / 4 |
| `qa.contexts` | A, B, C（含全部 C 变体与 B-近似） |
| `qa.repeats` / `qa.temperature` | 3 / 0 |
| `qa.retrieval_mode` | shared_task_query |
| `qa.call_mode` | per_item |
| `qa.regimes` | no_memory, system, full_history, oracle_evidence, oracle_rule |
| `qa.chance_correction` / `qa.option_style_check` | true / true |
| `invalidation.max_variants_per_case` | 4 |
| `invalidation.max_premises_per_variant` | 2 |
| `invalidation.wrong_paths` | team_rule, public_default, previous_version, over_reaction |
| `invalidation.min_instances_per_wrong_path` | 2 |
| `invalidation.partial_scope_ratio` | 0.3 |
| `contexts.near_miss.enabled` | true |
| `discrimination.min_headroom` | 0.5 |
| `discrimination.min_index` | 0.2 |
| `discrimination.strong_regime` / `weak_regime` | oracle_evidence / single_role（不得使用被测 Memory 系统） |
| `pilot.cases_per_difficulty` | 2 |

---

## 第四部分：Coding 与正式测量

完整示例（含全部数据结构与字段说明）见 [DESIGN_V2_EXAMPLE.md](DESIGN_V2_EXAMPLE.md)。

### 4.1 已定事项

1. **任务形式**：issue 只描述业务需求、不提规矩（新功能 / 重构 + 遗留陷阱 / 多处一致）；函数名与签名中立；issue 经中立性扫描与代码推导探针。
2. **主分**：Coding 自然条件下的解决率（隐藏实例、变形测试、回归测试全过）；净收益 = 系统记忆 − 无记忆。
3. **归因：四个条件，每次只差一个因素**，三个条件共用同一次检索：
   - QA 直问 → Coding 提示：落地损失；
   - Coding 提示 → Coding 自然：触发损失（"Coding 提示"为正式条件，Coding 调用量约翻倍，用户已接受）；
   - Oracle 规则 Coding 失败：写代码能力，不计入记忆归因；
   - QA 直问错再按检索覆盖分为"检索没取到 / 取到没读懂"。
   每次试次按"第一个失败的环节"归入唯一一类。
4. **论文故事**：以三个研究问题组织——RQ1 只看 QA 能否正确评价团队记忆对写代码的帮助；RQ2 差距来自哪里；RQ3 哪类团队记忆最难用到代码里。先按"数据支持 RQ1"的假设推进，实测不支持再调整。
5. **辅助分析**：四要素选择题、代码评审题、错误答法归类保留为辅助分析，不进主线（相对第三部分 3.2 的调整）。
6. **与 COLLABMEM 的对比口径**：待阅读原文后确定，不凭 introduction 草稿下结论。


2026-11-27 Round 3 决策：clawback 的 on_stop 增加 keep_all 候选，承运商停收后平台仍承担运费，因此所有订单仍按原规则追回。团队最终值 frozen_keep、公开默认 all_zero 不变；全部162组候选在固定世界状态下枚举，history/validation/qa/hidden 每实例不同输出数至少4、情境独立均匀猜中概率不超过0.05，不能排除低答案空间实例。


## Round 4（2026-11-27 项目负责人已决定）
先验逐答案增加 masked：枚举所有与模型完整答案相容的候选组合，对每个组合固定其余属性，遍历被测属性全部值；若当前批次每个输出均不变，该属性 masked。例停收且答案隐含 on_stop=all_zero，basis/boundary/fee/over_threshold_fee 全被遮蔽。先判世界不适用 n/a；无匹配（含解析失败）仍 no_match，不得据缺失答案推断 masked。剩余多值不可区分为 ambiguous。分类分母为 classified+ambiguous+no_match，排除并报告 n/a、masked；零分母不能通过。分类率≥0.7、团队值份额上限不变。报告全部属性×情境各类别计数，候选匹配是输出诊断，不等于模型心理归因。
Stage 2 single_role_repeats 默认6，其他QA仍qa.repeats=3，prior仍prior_probe.runs。single_role负对照按每角色×情境实际计划次数计算(pass+parse_error)/repeats，全部格式错实例仍计失败；同时报告prior上界及headroom下界。
最终格式仅接受唯一 <FINAL>{"result":{"示例ID":0}}</FINAL>，实际键恰好为全部实例ID、值严格整数；推理不得复述标签，禁止代码围栏，闭标签后立即停止。保留先逐步推理，不接受裸JSON或其他分隔符。新parse_error记录保存parse_error_reason；历史记录不回写。Round3的13例已逐条重放：4例多标签、1例裸JSON缺标签、2例围栏导致闭标签后有文本、6例incomplete且4096输出token无标签。不能以最终尾部合法推断整条合法，也不能把全部错误归因分隔符不匹配。
QA门禁通过后才调用原有Codex五项设计审查；本轮仅准入模型QA，不执行comparison或Stage3–5。

## Round 5（2026-11-27 项目负责人已决定）
所有 QA 档位共用有界推理约定：推理不超过 `qa.reasoning_char_limit` 个中文字符，默认 800；不确定时仍根据现有信息给出最佳答案，并始终输出唯一 `<FINAL>{"result":{"示例ID":0}}</FINAL>` 块。字面 FINAL 示例和严格解析规则不变。`qa.max_output_tokens` 从 4096 调为 6144，仅增加输出容量；Gate、门槛、负对照最坏情况规则、数据和配方均不变。

## Round 6（2026-11-27 项目负责人已决定）
负对照的 `parse_error` 仅在其可恢复最终内容与整批全对相容时，才计入 whole-context exact 最坏上界：可恢复 JSON 中任一预期 ID 缺失，或任一可恢复的预期 ID 值错误，都使整批全对不可能。没有完整 FINAL-like 块或 JSON 不可解析时，继续保守认为可能全对。prior 逐实例上界使用同一规则：已恢复的缺失/错值实例不计可能正确。宽松恢复器只从最后完整 FINAL-like 块提取 `result` JSON，仅服务该上界；严格解析、固定分母及所有准确率中 `parse_error=失败` 不变。

例：`B/single_role:dev_infra_ops` 的最终 JSON 只列出 3/4 个 ID，缺 `605bc6b99c98f4999534ae03`（预期 800），故 whole-context exact 不可能。


## Round 7（2026-11-27 项目负责人已决定）
实现模板逐属性分行；历史 unified diff 使用零行上下文，每次局部改动只暴露该版本改变的属性。k39 原来单行 params 同时显示 basis=store_list、boundary=le、on_stop=frozen_keep、fee=600、over_threshold_fee=200；现在只有：
```diff
--- v5
+++ v6
@@ -7 +7 @@
-        'fee': 800,
+        'fee': 600,
```
新增 construction `history.max_memory_points_per_event: 1`（默认1，正整数）。分母为全部编译历史事件，包括 chat/log/diff 与噪声；扫描 must_express/diff/text/log 内容，不相信 memory_points 标签。检测 slot 精确候选措辞、显式 exposure_phrases 别名（如日志“超过门槛的订单也产生200分结算费用”）及 Python 字典键值/属性赋值，diff 增删行和上下文均计入；相同现行点重复只算一次，非现行值不计。超过限额使编译静态检查失败。它是受控模板的机械检查，不宣称理解任意自然语言改写；自由生成历史仍须 Stage 4 语义验真，未提供的文本不能视为已验证。
每角色×情境静态枚举与 Stage 2 single_role 都包含该角色 implement/diff 文本；full_facts 同样包含 diff。静态检测保守授予角色任何已显露的现行值（即使同时出现旧值或废案），公开前提回退仍约束有效值；必须存在产生不同 validation 输出的相容候选，才判单角色不足。这是结构可区分性，不是模型行为归因。
配方 implemented_by 独立于 proposed_by/approved_by：e1/e8/e9 配置由 dev_infra_ops 提交；e2/e5/e6 口径、边界、停收逻辑由 dev_backend 实现。提议与 PM 批准结构不变。k39 归运维，仅暴露 MP4（fee=600）；其他四项需其他事件。
设计审查每项 source 必须恰好为一个 manifest 路径，JSON Schema enum 列出全部合法路径；locator 单独定位，禁止拼接路径，严格验证器不放宽。所有现行结论以新指纹证据为准；旧运行记录只读。Stage 2 固定分母、parse_error 计失败、Round 6 上界、Gate 阈值不变。


## 2026-11-27 构题快速迭代

Stage 1 编译后、Stage 2 QA 前执行相同五项只读早审（`stage2.early_review: true`）；不含 QA 记录，失败或证据无效不得开始 QA。check 始终离线，不调用审查模型。早审与 QA 后审分别按输入 digest 缓存；每项 findings 数组必须列出全部问题，每条精确引用单个 manifest source 与 locator。QA 后审仍是准入条件。

公共泄漏扫描分母为所有 entity/world 描述、public_policy、每情境 public_text_added、issue/hint/signature 和 repo_base（含 tests_base）文本。历史事件不扫描；非公开默认候选的完整短语及有区分度的标量词、neutrality.extra_terms、team_decision_constants 命中即失败，逐条报告 file/text/term。公开默认值允许，情境中逐字前提回退句允许；概念名称不是规则，字段恢复原标价、结算价、补贴；neutrality.concept_terms 要求描述与编译历史同时包含配置的同一概念词，缺失或同义绕行失败。字段说明另用 field_description_forbidden_terms 拦截停收保留计费、费率调整老单新单等规则句。ASCII/数字按词边界，中文按短语；缺失或非文本描述失败。机械检查不证明语义无泄漏，未命中不是因果结论。

`--action smoke --stage 2 --budget N` 为单独诊断：每情境 oracle_rule/full_facts 各1次、prior_probe 5次、一个角色1次，均由 stage2.smoke 配置。parse_error 保留在全部计划调用分母、整批实例计错；逐实例准确率按 regime 全部实例×重复数计。parse_error_rate > 0.1 或 Oracle < 0.8 标记协议问题（阈值可配）；预算/环境中断 complete=false。smoke 同样先通过早审，结果仅写 smoke_runs，不产生或替代 Gate 证据。此批只使用 mock 测试，不代表模型实测。

只改评分而公开输入、原始回答未变时，标准路径为 `--action run --stage 2 --replay-stage2-from <旧artifact目录> --budget N --approve <新指纹>`：重放原始答案，不重新抽样 QA；仍校验输入一致性，设计审查缓存不匹配时可能需要真实审查授权。

快速迭代：`PYTHONPATH=.. python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider -m "not slow"`。每次提交前必须跑完整离线套件（去掉 `-m "not slow"`），完整套件失败禁止提交；quick 不能替代 full。

### 新建题目检查清单

- 明确严格 FINAL 输出与全部 ID、整数类型：共享 QA prompt / parse 及 smoke 检查。
- 字段讲明同一业务概念、不得借同义词规避泄漏：neutrality.concept_terms + public_text_leaks / field_descriptions_neutral。
- can-do 用逐实例、单角色用每角色每情境整批：gate_scoring 与原始回答重放检查。
- 先验按属性区分 n/a、masked、ambiguous、no_match：候选枚举分类及固定分母检查。
- 每笔答案空间和情境猜中率达标：min_answer_space / max_context_guess_prob 静态检查。
- 推理预算须能留出完整答案：reasoning_char_limit / max_output_tokens 配置与 smoke 协议告警。
- 格式错误不得制造虚假低先验或单角色不足：bound_recovery 最坏上界检查。
- 每条历史/代码 diff 不聚合全部规则，单角色含代码仍不足：max_memory_points_per_event 与逐情境角色可辨识检查。
- 前提失效明确覆盖哪个属性、其他规则仍有效：premise_fallback_overrides_team_convention 检查。
- loader 不丢 created_week、缺必需字段明确失败：参考实现/loader 回归测试。
- frozen/created_week 描述不得泄漏停收保留计费或周次决策：字段规则句负例和公共文本扫描。
- 每项审查一次列全问题、引用单个真实文件：早审/后审 findings schema 与 validate_opinions。
- 仅改评分优先 replay；smoke 不替代 Gate；quick 不替代提交前 full：重放身份校验、独立 smoke_runs 与提交前完整套件。
- 前提回退文本只可点名受管属性，不得出现团队取值；public/context-added 对所有非公开默认候选短语、别名和值 token 零豁免扫描。
- 历史事件不得提前表达未来周次才引入的常量或 scope；措辞表、must_express 和 diff 共同进入时序检查。
- 同一 context 内 history/validation/qa/hidden 按 order 除 id 外的全部业务字段两两不相交；候选池不足时扩大可配置 amount_offsets，不降低其他门禁。
- 参数完全相同的 wrong path 按情境合并为一个行为等价类，报告保留 aliases；覆盖和数量门槛按等价类而非别名重复计数。
- 前提事件在历史中说明业务关系，但该解释不进入公开情境文本或 Stage 2 oracle 规则。
- 噪声事件由 domain.yaml 的多主题、多角色列表轮换，同时包含与 MP 词汇相近和无关项；不得用单句重复填充。

## Round 10（2026-11-27 项目负责人已决定）

Stage 2 的 `oracle_rule` 与 `full_facts` 改用 `stage2.reference_repeats`，默认 6；prior、single-role 与 smoke 各自沿用原独立次数配置。固定分母随参照档重复数扩为全部 validation 实例×6，失败调用不补抽、不替换；严格评分、Gate 阈值、逐实例 can-do、single-role 最坏情境和 parse_error 规则全部不变。依据是 Round 9 Oracle 83/93（0.892）低于 0.9，主要由 B 情境两次漏答订单 `605bc6b99c98f4999534ae03` 导致整批严格 parse_error，而相同设计的 Round 8 为 92/93；扩样用于降低参照档小样本波动，不能把跨轮差异解释为已确认的单一因果机制。

## Round 11（2026-11-27 项目负责人已决定）

Round 10 早审的六类结构问题按上述检查清单收口：回退文本只点名 governed attribute；历史按事件周次禁止未来常量/scope；四个实例集按业务字段跨集去重；同参数错路合并等价类并保留 aliases；补贴关系解释只放历史；噪声按领域配置的主题/角色循环。所有静态数量门禁对等价类计数，不把别名当成独立反例。

## Round 12（2026-11-27 项目负责人已决定）

- 否决 Round 11 早审 change#2：SPEC 要求 E2/E3 情境的公开文档或新环境提供明确的常规默认回退规则，因此必须写出回退值。clawback C1 的“实付”来自 `public_default`/`public_policy`，不是团队取值，不算泄题。早审和 QA 后审的共享指令明确为：“前提失效情境的公开回退规则必须写出回退值（SPEC 要求）；回退值属于公开默认时不算泄题；只有团队取值、被否决或旧版本取值出现在公开文本中才算泄题。”
- 前提失效情境的 `tested_points` 排除已被公开回退接管的 governed attributes 记忆点。C1 不再测 MP1，而测 MP2–MP5；可辨识 basis 的实例诊断标签为 `public_fallback`，不伪装成团队记忆点。C1 的错路门禁仍覆盖 `team_rule_ignore_premise` 和 `over_reaction`，并按行为等价类计数。
- 前提说明拆分给不同角色：`dev_infra_ops` 的 premise 日志只说“实付金额已扣掉平台补贴，按实付判断会受补贴影响；补贴活动结束后就不存在这个问题”，不含团队值；`dev_backend` 的 e2 proposal 说“按自营商品原标价判断，原标价不受补贴影响”。事件暴露上限和每情境单角色不足检查不变。
- 实例隔离改为全局：分母是 history/validation/qa/hidden 的全部生成行，唯一键为 `order` 除 `id` 外的全部业务字段，不再把 context 放入键。任意集合或情境间都不得复用同一业务元组；候选池不足时扩大可配置 `instances.amount_offsets`，不降低其他门禁。

## Round 13（2026-11-27 项目负责人已决定）

- 公开 `repo_base` 及 `tests_base` 样例只使用中性值；例如接口样例的 `created_week` 从私有分界 9 改为 3。公开文本泄漏扫描对 repo_base 源码与测试中的数字字面量额外检查：任一 `team_decision_constants` 的值，以及该 slot 非公开默认的数值候选（clawback 为 600/500/200/100），命中即失败。分母是 public scan 已枚举的全部公开 surface；这是字面检查，未命中不证明语义中立。
- premise 文案只在 slot `premises.<id>.text` 定义一次。`gold.key_premise`、Oracle 使用的 timeline gold 和历史 premise 事件均从该字段生成，并用 `premise_text_single_source` 逐字核对。clawback 统一表述为“实付金额已扣掉平台补贴，按实付判断会受补贴影响；补贴活动结束后就不存在这个问题”；k08 与 gold 语义和字面一致。
- 早审与 QA 后审的每条 finding 都必须标注 `severity: blocking | advisory`。blocking 仅限：(a) 团队/非公开默认值泄漏到公开或 QA 输入，使无团队记忆也能作答；(b) 预期答案因设计缺陷而有歧义或错误。检查项只在至少一条 blocking finding 时失败；advisory 原样记录并列入报告，但不阻断流程。source/locator 校验保持严格。


## 2026-11-29：按阶段绑定证据（项目负责人决策，待实现）

证据不再以一个全局 fingerprint 判定有效性。目录仍可位于当前版本根下，但每个阶段必须记录并验证自己的输入摘要链；某输入改变，只使读取它的阶段及后续阶段失效。以下是已批准的设计要求，不代表当前运行代码已完成改造。

- Stage 1：domain/slot/kernel/issue/recipe/project 输入、compiler 代码及编译器实际读取的 construction 字段。
- Stage 2：Stage 1 摘要，加 QA 实际读取的 qa、stage2、verify、prior_probe、discrimination、models、neutrality 等字段，以及 v2_qa 和审查指令/schema。
- Stage 3：Stage 2 摘要，加 coding、stage3、code_probe 等实际读取字段、repo_base、v2_coding、coding_sandbox、judge_proxy、coding protocol 和 execution 配置。
- Stage 4：Stage 3 摘要，加实际使用的 render/history/verify/review 字段和 v2_history 及其依赖。
- Stage 5：Stage 4 摘要，加实际使用的 measurement/budgets 字段、v2_exam、adapters 及其依赖。

字段清单必须从读取点导出：采用记录访问的 helper，或显式声明清单并用测试拒绝未声明读取。共享字段在哪一阶段首次读取就从该阶段开始绑定，不能仅按配置节名称分配。例如 compiler 已读取 history.max_memory_points_per_event；该字段属于 Stage 1，而非仅 Stage 4。源码依赖同理。预算必须按实际阶段字段绑定，不能让 Stage 5 预算变化无端使 Stage 2 失效。

验收必须包括：stage3-only 键变化保留 Stage 2；qa 键变化使 Stage 2/3 失效；摘要、原始记录、缓存报告或文件被篡改时拒绝。缺失摘要/来源不视为通过；旧记录不得原地补写。Stage 3 smoke 每情境 code_probe、oracle_rule 各一次，仅作诊断，不产生 Gate 证据。

cfd6d080… 的迁移必须重放原始 QA 和原始审查报告，不调用新 QA/review 模型。2026-11-29 迁移前检查发现，后审直接引用的 DESIGN_V2_EXAMPLE.md §5.6/§7 已从“第10轮结果待补”更新为第10–13轮结果及 Gate 2 通过总结；当前 review() 要求整个 manifest 与当前输入逐文件相同。不能仅重写 manifest 哈希就声称旧意见已经审查新材料。本次在迁移前停止，未签发新绑定准入记录；旧 Gate 2 保持历史证据身份。分阶段摘要、读取约束测试、Stage 3 smoke 代码尚未实现。证据见 reports/codex_jobs/stage3_binding_audit_20261129.json 与对应报告；DESIGN_V2_EXAMPLE.md 未修改。

## 2026-11-29 续办：分阶段绑定与独立重审

本节替代上次停点中的“旧审查无模型迁移”要求：只携带 Stage 1 和原始 QA；早审、后审均重新调用 Codex。旧 verdict 不迁移。两种 bundle 排除 README.md 与 DESIGN_V2_EXAMPLE.md；审查标准固定为 SPEC.md、DESIGN_V2.md、harness/V2_NOTES.md，它们从 Stage 2 起绑定。

实现以 stage_binding.SECTIONS/FILES 为声明：Stage 1 绑定 seed/instances/alternatives/team/difficulty/invalidation/neutrality/history.max_memory_points_per_event、全部 compiler、领域/配方/公开底座及共用输入工具；Stage 2 新增 qa/stage2/verify/prior_probe/discrimination/models、stage2 预算、QA/provider/parser/reviewer 与三份标准；Stage 3 新增 coding/stage3/code_probe、stage3 预算、sandbox/judge/coding protocol/session/limits 与 execution；Stage 4 新增 render/history/review、stage4 预算及历史生成依赖；Stage 5 新增 measurement、stage5 预算及 exam/adapters。每级摘要包含前级摘要、声明配置、文件哈希。配置 view 拒绝未声明读取，不能用 get 默认值绕过。目录 fingerprint 仍作为隔离命名空间，不代表所有阶段一起失效。

迁移分母为源 bundle 的全部 288 条 QA；逐条验证原始 item/prompt/outcome、重放全部指标，核对编译产物与 Stage 2 配置投影一致。缺失、篡改、来源不唯一或不一致均拒绝；不补抽，不改原记录。新 Gate 2 = 重放 QA Gate + 新早审 + 新后审，blocking/advisory 标准不变。Stage 3 smoke 每情境 code_probe/oracle_rule 各一次，全部结果在独立 smoke_runs，只作诊断、永不作为 Gate 证据。完整 Stage 3 分母仍由正式配置确定，wrong path 仅完整输出向量匹配才分类，其余 other；这是行为诊断，不是心理归因。


## Round 14（用户批准日期 2026-11-30）

本节为当前规则，覆盖下方迁入旧决策中冲突的 P1 和旧 C1 定义。日期是用户给定的决策日期，不据此改写运行时间戳。

1. Coding 每个工具 schema 必须有字符串 `plan`，描述为“本步计划：要做什么、覆盖哪些分支/条件”，长度不超过 coding.reasoning_char_limit（默认400字符）。保存每步原文为 plan，随原始工具参数重放，并在看板调用详情显示；额外返回的 reasoning_text 仍原样保留，不推断隐式思维。缺失、非字符串或超长 plan 返回 protocol feedback，不执行该工具，模型可在剩余步数内纠正；所有调用照常计费，不能伪造成有效操作。最终无提交仍失败。原 P1 仅允许正文输出未解决 required tool_choice 下正文为空的问题（上一轮 smoke8+正式132均为空），本轮明确改为参数契约。
2. C1 仅测补贴前提失效：world={subsidy_active:false, carrier_bills:true}。basis=paid 是 public_fallback，不算 MP1 恢复；tested_points=MP2、MP4、MP5；MP3/on_stop 在承运商收费时不可测，停收只在 C2 测试。仍保留等号、新老单和超门槛费用的团队约定。wrong paths、各实例集、逐属性可辨识性与答案空间均重新编译；保留 team_rule_ignore_premise、over_reaction 和旧版本的适用行为等价类门槛，不删失败或降低门槛。手算：paid=10000、store_list=12000、created_week=9 => clawback=600；paid=12000、store_list=9000、created_week=8 => clawback=200；两例 refund_goods=paid，frozen 不影响 C1。
3. 历史实体引用分母为全部 skeleton may_reference.entities，要求引用 history 集订单且 created_week 为整数并 ≤ 事件 week；等于允许，缺失、未来、非历史引用均失败。历史候选创建周加入演化生效周，评测候选周仍按 instances.created_weeks；赋值仅引用当时存在的订单。检查仅证明结构化引用的时序，不宣称理解任意自由文本。
4. 用户因连续两次 Stage 3 业务失败批准简化 C1、修复计划捕获后显式重启。命令 `python3 -m benchmark4.harness.reset_circuit --project datasets/refund_v2/project.yaml --source-state <旧state.json> --decision <用户决定及原因>` 仅在新运行 Stage 2 前执行一次；保存源路径、SHA256、完整旧状态及用户理由，新运行 Stage 3 失败计数从0开始，旧记录保持只读。无自动重置。
5. 本轮 Stage 2 总预算≤3,000,000（早审、smoke、完整QA、后审合计）；Stage 3≤12,000,000（preflight/smoke/full）。smoke独立诊断，不替代Gate；Stage 2/3统计固定计划分母，缺失/环境/预算中断不得当作完整业务结论；输出匹配只作行为分类，不推断心理因果。

### DECISIONS.md 全量迁入（2026-11-29 决策存档；P1 由上文取代）

- P1：全部 Coding（Stage 3 code_probe/oracle_rule、Stage 5 两种 Coding 条件）每轮允许工具调用前输出简短推理/计划，提示上限 coding.reasoning_char_limit，默认400中文字符；原文保存 reasoning_text 并按原顺序重放，不伪造隐式思维，不截断已有证据。上限是提示约束，不新增 Gate 或格式判错标准。
- P2：全部 Coding 使用 coding.temperature=0.7；QA 温度不变。增加提交率（具有最终 hidden judge 结果的试次/全部计划试次）与提交后解决率（resolved/已提交）。零提交时后者为 null；缺失或基础设施中断不得冒充完整业务统计。Oracle Gate 仍为每情境 resolved ≥2/3。
- B1：Stage 5 coding_hinted 传保存的 task.hint；coding_natural 不传。Stage 3 code_probe 不提示团队历史、oracle_rule 已直接给完整规则，两档均不额外使用 hint。现有 Stage 5 已有传递代码，以回归测试锁定。
- B2：snapshot 描述明确本试次世界固定，settle_return 的 world 参数接收此数据，重复调用相同。
- B3：首次重复观测即反馈“世界状态未变化；请开始实现、运行公开测试或提交”；原 stall/no-edit 限额不变。

### 既有协议决策回填（摘要；权威来源为 harness/V2_NOTES.md）

- 答案协议：QA 先短推理，唯一 FINAL 标签包严格 result JSON；错误保留原始记录并计失败。
- Gate 2：can-do 逐实例评分；single-role 逐角色×情境整批评分；负对照宽松恢复仅估计上界，不改变严格计分。
- same model：显式 same_model_limitation 允许同模型，并披露限制。
- masked：候选一致但属性对全部输出无影响时排除并单报；no_match 不推断 masked。
- early review：QA 前早审与 QA 后审独立缓存，都执行五项检查。
- severity：只有公开/QA 泄漏使无记忆可作答或期望歧义/错误为 blocking，其余 advisory。
- per-stage binding：每阶段绑定实际输入及前级摘要；缺失或篡改拒绝复用。
- review bundle exclusions：排除 README.md、DESIGN_V2_EXAMPLE.md；标准仅 SPEC.md、DESIGN_V2.md、harness/V2_NOTES.md。
- C1 fallback overrule：SPEC 要求明确公开默认回退值；实付为公开默认，不算泄漏；C1 basis 属 public_fallback，不记记忆恢复。

统计只依据新运行记录；smoke 单列，不进 Gate 分母。错路仅完整原始输出向量匹配等价类；未提交、协议错误及无匹配归 other，多匹配保留原始列表。行为分类不等同心理归因。失败不补抽，历史记录不回写。
