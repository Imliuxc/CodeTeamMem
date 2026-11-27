> 当前（Batch 2b-3 / 2c）：项目仅支持 V2 五阶段，Stage 2–5 已接通；下文“最小编译器”“后续未实现”等是早期批次范围记录。现行操作和统计规则见根 README 与 [V2_NOTES](../V2_NOTES.md)。

# V2 Stage 0 / Stage 1 最小编译器

规格来源：[设计 §1.8、§3.4–3.5](../../DESIGN_V2.md)、[示例 §0–3、§8.3](../../DESIGN_V2_EXAMPLE.md)。只编译 clawback 类型，不调用模型、网络、Docker，不读 `.env`，不兼容旧 seed。入口：

```sh
PYTHONPATH=.. python3 -m benchmark4.harness.compiler --project datasets/refund_v2/project.yaml --case clawback_01
```

输入为项目、项目列出的全部配方、所引用 domain/slot/kernel/issue、construction 和 compiler 目录源文件（排除 `__pycache__`）。对排序后的逻辑路径、长度、文件字节计算 SHA256；路径不含机器绝对路径。任何输入修改生成新目录，同指纹重复执行逐字节核对已有产物，拒绝覆盖不同内容。配置 seed 控制实例选择和中性十六进制 ID。

## 判断规则和证据口径

- 标准答案来自内核。四批 history/validation/qa/hidden 的 ID 全局唯一，订单中的 ID 必须一致；同一 context 内按 order 除 id 外全部业务字段的键在四批之间两两不相交。无模型准确率、论文指标或因果归因。
- 候选数为属性候选的笛卡尔积。工程合理性仍属于人工 Gate 0，程序不声称已经证明。
- 候选订单空间为配置的门槛偏移量的三金额笛卡尔积 × frozen_values。错解适用情境必须符合声明范围，并在该空间内存在与正确结果不同的订单；结果写入 wrong_paths 的 relevant_contexts。例如 dissent_paid 在 C1 与正确答案相同，不能当作该情境中的错解。
- 每批独立补充实例，直到每个适用的（情境、错解）达到 min_discriminating_per_wrong；C 采用该值与 invalidation 门槛的较大值。配置的四批 count 是最小总量而非上限。重复数值使用不同实体 ID，不能解释为独立模型试次。
- 静态报告 coverage 的分母是该批、该情境所有实例，分子是重算内核后的不同结果数。参数与 world override 相同的 wrong path 合并为一类，保留 aliases/alias_contexts/meanings，覆盖门槛按类计数。wrong_answers 只列错误类，不把缺失标签视为正确。C 变体按 kind 强制检查适用类及每一个历史版本，缺失计 0，未达门槛拒绝整个编译结果；不会静默丢弃 C。
- 每个 MP 的必要角色由最后确立它的 source 操作的 propose/approve/premise/evidence 事件收集，忽略 noise/implement/dissent；达到 team.min_roles_for_required_facts 才通过。这是结构代理，不能替代后续单角色行为验证。
- points 在 context.tested_points 的范围内，通过改变该属性的候选值、重算答案来标记。它代表能区分该属性的实例，不声称该标签证明某种认知归因。
- 相邻生效版本必须在已生成的实例中有输出差异；报告保留 witness IDs。B 用每笔实例分别在 A、B 世界重新计算，要求全部相同。
- 缺少必需字段、未知操作、非时序链、未知取值直接失败；不补猜。静态失败仍输出产物与失败报告，CLI 非零退出。

- C 配方和编译情境携带 `kind`：非空 `invalidate` 推导为 `premise_invalidation`，否则为 `world_trigger`；显式 kind 与推导冲突直接拒绝。前提失效检查 `team_rule_ignore_premise/public_default/全部 previous_version/over_reaction`；世界触发检查 `ignore_world/public_default/全部 previous_version`。忽略前提仍读当前世界；忽略世界使用 A 世界。world_trigger 若实际破坏任一前提则静态失败，不允许靠 world 字段绕过失效声明。缺失适用错解按零证据处理；不适用类别不生成也不进入分母。

## 已接受决议与实现差异

2. previous_version 是冻结的历史参数，不再次应用当前前提回退；增加 v1、v3 错解，实现对所有旧版本的拒绝检查（示例仅展示 v2）。
3. 链长按生效版本数计算（本例 4），不是全部 7 个操作，否则 medium 的 4–5 上限与示例冲突。v1 是初始化，公开默认与 v1 相同，因此可观察性从 v1→v2 开始。
4. 障碍数没有建议阈值，difficulty.*.obstacles 为 null，不作障碍数门禁；仍报告实际数（reject/dissent/带 premise 操作）。模型 ID、render.max_gold_similarity 同样保持 null，留待用户或 pilot，后续 Stage 未实现。
5. rule_state 总是输出完整对象，不使用 same_as_A 字符串。gold 从措辞表拼装，dead_end 为文字列表而非硬编码示例原句。signature 的冒号必须加 YAML 引号，修复示例语法问题。
6. refund_goods = order.paid_cents（整笔商品退款）已确认为既有行为，本题改变 clawback。
7. 金额候选空间可配置，当前采用门槛前/等于/后的等价类覆盖比较逻辑。若扩展内核到其他分段或连续逻辑，必须扩展生成器；空间中无证据按失败处理，不能推断全输入空间不可区分。
8. skeleton 只含结构要点，不渲染对话。evidence 使用 log，不伪造 pytest 执行输出；implement 保存模板源码的真实 unified diff，首版从空文件开始。历史引用仅来自 history ID。噪声按 `domain.history_noise` 的多主题/角色列表轮换，包含词汇相近与无关项。
9. 本次仅允许新增文件，因此长期规则写在此新增 README；未修改仓库已有 README。Stage 2–5 的配置仅声明、不执行；repo_base、模型验证、人工 Gate 0、中立性行为探针、反平衡兄弟题不在此范围。

## Batch 2b-1 更新

现在可由 `factory --project ... --action check` 编译并运行公开底座中立性检查；Stage 2/3 原生读取编译产物。指纹扩展至 domain repo_base、harness Python 执行代码及执行配置。原文第 9 条的“Stage 2–5 均未执行、repo_base 不在范围”仅描述上一批：本批范围、判分分母、证据规则与明确 deviations 见 [V2_NOTES.md](../V2_NOTES.md)。模型配置仍为 null，实际模型及 Docker 结果未验证。

## 2026-11-27：属性可辨识性
validation、qa、hidden 各自检查全部情境：逐属性的每对取值，其他属性分别固定为该情境团队有效值及 prior 全部背景组合。以门槛前/等于/后三个等价类和 frozen 两值判定该背景是否影响输出；无影响的背景报告 inactive，不要求不存在的区分实例。对有影响的背景自动补充配置候选池内的 witness；候选池没有 witness 则编译报错，不能将采样缺口当作不可测。静态报告保留每个对比及 witness IDs；删去任何必需证据导致检查失败。该有限结构宇宙适用于目前 clawback 比较内核，其他内核须扩展生成器。

## 2026-11-27：逐情境单角色不足
检查来源为每个角色实际可见 skeleton.must_express、slot 属性措辞、公开 fallback 与当前世界；分母为全部情境 × 全部角色，不以跨情境平均掩盖捷径。逐属性收集角色文本明确提到的所有候选值，冲突提议保留全部；没看到取值则保留全域，PM 的泛化批准不泄露隐含的取值。公开前提失效按 fallback 覆盖相应有效属性。枚举一致候选，若全部产生 validation 中的正确输出则拒绝该情境，空实例亦失败；报告候选约束、可见事件 ID 和产生不同输出的反例。这是当前受控措辞生成器的结构检查，不是自然语言推理或心理因果证明；未来新增可携带属性值的表达方式时须扩展解析。

每条 premise 的 `fallback_override_text_by_attribute` 必须恰好覆盖 `governs` 中的全部属性。每个声明都必须逐字出现在 `fallback_public_text`，并明确包含“团队”及“不再适用/失效/作废/被覆盖”之一；否则静态检查 `premise_fallback_overrides_team_convention` 失败。这是结构化声明与公开文本的一致性机械检查，不声称理解任意自然语言同义改写。
C1 最小配方修改：carrier_bills 从 true 改为 false，同时保留 subsidy_active=false 的实付回退。旧 C1 的 QA 单角色已持有唯一未知的 boundary=le，会被新检查拒绝；新 C1 还需 ops 的 on_stop=frozen_keep，因此需要跨角色。停收情境中冻结单仍可检验 basis、boundary，tested_points 不再只保留 on_stop。

Round 11 补充：回退公开文本不再整句豁免泄漏扫描，只能点名 governed attribute 而不能出现非公开默认候选值。带 scope 的 decide 事件建立首次可表达周次；之前事件的 must_express/diff/text/log 命中 scope、`*_change_week` 或周次 token 即失败。Round 13 起 premise 不再分设 `history_text`；history premise 与 Stage 2/Oracle gold 共用 slot `premises.<id>.text`，`premise_text_single_source` 逐字检查。repo_base 及 tests_base 同时对团队决策常量数值与非公开默认数值候选做整词泄漏扫描。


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

Round 7 运行注意：源码变更期间不要启动或保留会向真实项目写编译产物的测试进程。进程已经导入的旧实现与稍后读取的磁盘指纹可能不一致。发生同指纹产物差异时必须保留原目录并拒绝覆写；本轮旧 f095c7f5 目录由修改期间的定向测试写入，缺少日志别名检测结果，不用于准入。使用本说明更新后的新指纹重新 check；离线完整套件已在最终代码上通过438项。

## Round 12（2026-11-27 项目负责人已决定）

SPEC 要求前提失效的公开回退写出常规默认值，因此公开默认不算泄题，非公开的团队/旧版/废案值仍为泄题。前提失效情境从 `tested_points` 剔除被回退支配属性的 MP；该属性的实例标签改为 `public_fallback`。C1 因此测 MP2–MP5，basis 另报 `public_fallback`。实例生成使用一个跨全部 context 和四个 set 的业务键集合；静态检查的键同样不含 context，任意两行 order 除 id 外的字段相同都失败。
