# V2 Batch 2b-1：Stages 1–3

依据 [DESIGN_V2](../DESIGN_V2.md) 第二至四部分与[完整示例](../DESIGN_V2_EXAMPLE.md) §0–5、§8。旧 refund_project/refund_four 保留原入口和编号。本批只实现新格式 Stage 1–3；V2 CLI 接受 Stage 2–5，但 Stage 4/5 与 lock 明确拒绝执行，等待后续批次。

## 入口与证据

`factory --project datasets/refund_v2/project.yaml --action check` 编译并执行底座中立性静态检查。输出在项目的 `artifacts/<fingerprint>/`，Stage 1 原生文件在 `stage1_compile/<case>/`，后续证据在 `cases/<case>/`。指纹覆盖配方、domain/slot/kernel/issue、construction、公开底座、harness 执行代码与执行配置。任何不同内容拒绝覆写编译文件。状态保存在版本目录的 `state.json`。

`run --stage 2/3 --budget N --approve <fingerprint>` 消耗前一 Gate 的明确批准；同阶段两次业务失败熔断，预算耗尽进入 NEEDS_HUMAN，环境错误单列。复用既有 Factory、Batch、BudgetGuard 和 Coding 进展限制。Stage 3 前重新验证 Stage 2 原始 QA 与缓存审查，不信任报告中的 passed。`preflight` 实现无模型 Docker 自检；本批没有真实运行它。

真实调用前必须设置 construction 的 models.generator 和 models.verifier，且两者不同。仓库保持 null。模型、沙箱、设计审查均可注入测试替身；mock 只验证程序行为，不构成模型表现或论文测量。

## 判断规则、分母及边界

- 静态中立：扫描公开底座和 issue/hint 的 forbidden_words、default/默认、Python 注释及 docstring。所有编译实现和全部属性笛卡尔积候选都在临时副本执行 tests_base；一个失败即不通过。公开测试只检查签名、键和精确整数类型，不断言候选差异。生成的控制侧实现不参加词扫描，否则候选参数自身会被误判泄漏。扫描只能证明这些机械条件，不证明语义中立或无模型偏好。
- QA：来源为 compiled validation 批次，全部 compiled contexts 均纳入。每次调用同一情境的一批订单；分母是该档全部情境 × 配置重复数的调用次数，全批准确才算该次正确。prior_probe 使用 prior_probe.runs/temperature，其他档使用 qa.repeats/temperature。single_role 按 skeleton 的 role 取 must_express，full_facts 取全部要点，oracle_rule 取 timeline.gold。只给模型允许的公开输入，不给 expected。
- JSON 使用既有 `{"result": <string_int_map>}` 响应契约，键必须恰好覆盖实例 ID，拒绝重复键、布尔值、浮点值、额外键及 Markdown。parse_error 计失败、留在固定分母。预算/环境中断保留原始证据但不能出具完整 Gate。
- QA 先验分布逐次比较完整输出向量与所有候选组合的内核输出。唯一匹配才归类；无匹配、多重匹配、格式错误全部 unclassified，不随机选择或删除。属性占比以上述全部探针调用为分母。headroom = oracle_rule − prior_probe；single_role_max 是最高角色正确率。门槛来自 construction。原始证据在 stage2_qa.json；stage2_report.json 是审查后的最终报告，stage2_admission.json 为同内容别名。重放从原始答案重新计算，不相信缓存分数。
- 五项 Codex 审查沿用只读调用和证据定位校验。bundle 包含编译产物、输入快照、底座、原始 QA、设计规范及判分实现；缓存绑定内容哈希，篡改或未知结论不允许通过。
- Coding：hidden 批次每笔订单均生成原始、rename_ids、reorder_fields，以及 refund_goods 回归检查。主结果 resolved 要求所有检查通过。per_point 要求带该标签的所有原始及变形检查通过；未覆盖点不声称通过。候选只接收调用参数，宿主机调用 2a judge_proxy 比较输出。候选错误是业务失败；基础设施错误不归因于业务。
- 错解门槛按每个 wrong_path 声明的 relevant_contexts 分别计数，只数原始隐藏订单失败，不把变形/回归重复计为 k 个独立实例。不适用情境不纳入；缺失证据不算通过。reference 必须通过全部情境。code_probe 分母为各情境配置运行数，按 team_rule / closest_wrong_path / other 记录次数；Oracle Coding 解决率同样按配置运行数计算，格式错误/模型错误计失败。
- 以上是实现检查和诊断相似性，不是记忆失败的因果归因；模型实测、真实 Docker 隔离验收、语义中立性尚未验证。

## deviations：设计未完全规定处的最简解释

1. QA 每个情境一次询问 validation 全批，与示例 §4.2 保持一致；§3.3 的逐题调用留给后续正式 QA 题型。示例 expected 是响应 result 内层，不是取消 result 包装。
2. 候选组合在某些情境不可辨识（如 A 的 carrier_bills=true 时 on_stop 不影响输出），不假定示例 §4.3 所说的全部向量都唯一；多匹配整体标 unclassified。当前不补造可区分实例，也不将这种结果解释为已证明无偏好。
3. full_facts 下限复用 verify.full_history_min；Oracle QA 用 verify.oracle_rule_min。格式错误不能支撑“低能力”的结论：负对照额外按 parse_error 全部可能正确的上界检查单角色上限与 headroom，证据不足不能通过。
4. Oracle Coding 的 R 未单独给配置，采用 qa.repeats；代码探针温度采用 code_probe.temperature（未设置时沿用 prior_probe.temperature），Oracle 用 qa.temperature。代码探针团队方案上限为 1 / 候选组合数 + code_probe.max_correct_share_margin。
5. closest_wrong_path 采用原始隐藏输出完整向量精确匹配；多条错路完全相同则按名字排序取第一条，同时保留 matching_wrong_paths 和匹配计数；无完整匹配为 other，不能把近似匹配当成因果归因。
6. 回归检查对每笔隐藏订单验证既有 refund_goods = paid_cents；不使用示例中省略输入的 REG-1 占位数据。错解 k 按适用情境逐一检查，比聚合后凑 k 更明确。
7. 本批不接 V2 Stage 4–5、历史生成、正式测量、可视化看板或旧流程删除；CLI 不把它们映射到旧流程。
