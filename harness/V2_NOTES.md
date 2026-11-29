# 当前状态：Batch 2b-3 / 2c

旧项目执行路径已退役，仅保留 V2 五阶段。CLI 不再提供旧项目 QA 导入和 repeats 参数；重复数来自锁定 construction 配置。看板读取 V2 证据，演示为 Mock。下文 2b-1/2b-2 中“保留旧入口”等措辞是批次历史，不是当前兼容承诺；判分、分母、缺失证据及诊断规则继续有效。

本批回归收口：QA/历史原始证据身份逐项按类型敏感的摘要比较，布尔值不能冒充整数重复编号；缺 raw_answer 拒绝重放。Stage 2/3 环境失败次数分别使用冻结 execution.stage1/stage2.infrastructure_retries，初次加配置次数后 NEEDS_HUMAN，仍不计业务失败。Stage 5 单题环境错误保留已写结果并停止该题后续调用，继续其他独立题；预算耗尽则全局停止。任一缺失条件或试次仍使完整性门禁失败，不发布总体分数。 仅负对照格式错误导致的证据不足进入 EVIDENCE_INSUFFICIENT，不计业务失败、不自动再调用；普通门禁失败保持业务失败分类。预算超支时保留已返回的原始答案、实测 usage 与工具日志，不将它们计为成功。

# V2 Batch 2b-1：Stages 1–3

依据 [DESIGN_V2](../DESIGN_V2.md) 第二至四部分与[完整示例](../DESIGN_V2_EXAMPLE.md) §0–5、§8。旧 refund_project/refund_four 保留原入口和编号。本批只实现新格式 Stage 1–3；V2 CLI 接受 Stage 2–5，但 Stage 4/5 与 lock 明确拒绝执行，等待后续批次。

## 入口与证据

`factory --project datasets/refund_v2/project.yaml --action check` 编译并执行底座中立性静态检查。输出在项目的 `artifacts/<fingerprint>/`，Stage 1 原生文件在 `stage1_compile/<case>/`，后续证据在 `cases/<case>/`。指纹覆盖配方、domain/slot/kernel/issue、construction、公开底座、harness 执行代码与执行配置。任何不同内容拒绝覆写编译文件。状态保存在版本目录的 `state.json`。

`run --stage 2/3 --budget N --approve <fingerprint>` 消耗前一 Gate 的明确批准；同阶段两次业务失败熔断，预算耗尽进入 NEEDS_HUMAN，环境错误单列。复用既有 Factory、Batch、BudgetGuard 和 Coding 进展限制。Stage 3 前重新验证 Stage 2 原始 QA 与缓存审查，不信任报告中的 passed。`preflight` 实现无模型 Docker 自检；本批没有真实运行它。

真实调用前必须设置 construction 的 models.generator 和 models.verifier；默认拒绝相同身份，仅显式 same_model_limitation: true 可例外。模型、沙箱、设计审查均可注入测试替身；mock 只验证程序行为，不构成模型表现或论文测量。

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

## Batch 2b-2：Stage 4–5 项目流程

本批接通新 V2 的 `run --stage 4`、`lock --approve <review_digest>` 和 `run --stage 5`。Stage 4 前核对 Stage 3 成功时固定的报告/候选/写入轨迹哈希，并重放 Stage 2 原始 QA 与缓存审查。历史通过后状态为 `awaiting_review`；锁定审批摘要包含抽样 case 清单（固定 seed、向上取整、至少一题，并加入恰好过线项）。Stage 5 校验锁内全部构造证据，不能凭 state.json 的 LOCKED 字样入场。Stage 4/5 的预算与环境中断不计入业务失败熔断。旧项目继续使用原流程。

### 判断标准与证据范围

- 渲染只处理编译骨架；公开流仅有 seq/week/role/kind/text，case/event_id/purpose/memory_points 留在来源表。git_diff 由编译实现重新计算并比对。每条非代码事件独立生成，L1 复用 validate_turn，扫描全项目 validation/qa/hidden ID；L2 使用不同模型身份检查表达与提前泄漏。最多初次生成加 max_regenerations 次重写；失败事件不进入公开流。相似度阈值 null 明确拒绝运行，仓库仍不替用户决定 pilot 阈值。
- 验真只用 validation 批次与固定参照档，不调用被测适配器。每个消融的分母为适用情境数 × verify.ablation_runs；整批 JSON 精确正确才算该次正确。parse_error 留在失败分母，负对照还以其可能全部正确的上界检查，不能用格式错误证明信息不足。消融报告保留原始回答，锁定时重新计算分数。区分度为 oracle_evidence 正确率减最高单角色正确率。
- Stage 5 计划覆盖所有编译情境 × qa.repeats × 所有参照/系统档。每条包含 QA、提示 Coding、自然 Coding，oracle_rule 不执行提示 Coding。QA 用 qa 留出集；Coding 用 hidden 留出集及原有宿主机变形/回归判题。每个系统/题/情境/重复 fork_frozen 后只检索一次，query 为 issue，断言不含候选措辞；三个条件共享同一文本。
- 检索覆盖以 sources 与来源表交叉核对，必要事件由 memory_points.set_by 对应的 premise/evidence/propose/approve 推导。RAG 片段须能覆盖完整事件，不能只凭 seq 声称支持。来源不可用为 null，不能当作已证实的检索遗漏。per_point 按带该点标签的全部实例/测试判断。
- 归因是固定条件下的诊断规则，不声称识别真实心理因果：环境/预算或 Oracle 结果缺失为 excluded；Oracle Coding 业务失败为 coding_ability；非单调组合（例如 QA 错而 Coding 对）为 inconsistent；其余依次为 retrieval_miss/comprehension/grounding/trigger/success。QA 错且来源未知时归 inconsistent，不猜测 retrieval_miss。
- 完整性采用 2a 门禁：计划 key 必须恰好齐全、唯一，所有必需条件均为 pass/model_wrong/parse_error；缺失、预算、环境和不可计分结果使 complete=false，systems/references 为空，不发布总体率、收益、CI 或排名。完整运行按题等权汇总成功率；每题内部全部情境和重复等权。net_gain_coding = system − no_memory（自然 Coding）；gap = oracle_evidence − system。归因份额以非 excluded 试次为分母；per_point 只纳入实际覆盖该点的题和情境，缺失不当作正确。
- CI 以 case 为重采样单位，采用 measurement.bootstrap.seed/n_boot；默认 20261126/2000，仅为统计程序配置，不是实测。Kendall 使用 tau-b 处理并列；少于两个系统或全并列分母为零时为 null。单题 CI 退化，不能据此宣称泛化稳定。

### 本批明确记录的解释与限制

1. 示例未给 drop_events 和 drop_source 的数值阈值：分别复用 verify.single_role_max 与 verify.full_history_min；前者要求前提失效情境低分，后者要求旧版本精确答案匹配率高。没有新增暗含常数。
2. QA 主线继续按示例的每情境整批应用题调用，未新增辅助四要素选择题/代码评审题，也未改成每实例调用；与第三部分 per_item 的差异延续 2b-1，正式数据应标明这一调用单位。
3. 必要事件采用编译结构的当前 set_by 来源，不做模型语义推断。公开流中的噪声来自编译器已按 project.history 生成的 skeleton；pytest 载体若无绑定的 Stage 3 原始日志则拒绝，不伪造测试日志。
4. 源码指纹新增 memory_adapters/*.py，防止适配器实现变化复用旧版本。CLI 的旧 --repeats 参数仅作用旧项目，V2 正式重复数使用锁定 construction.qa.repeats，避免锁后改变分母。
5. 本批仅离线 mock 验证；未执行真实模型、Docker、人工历史语义审阅或统计实测。生成与验真模型 ID 及 gold 相似度阈值仍需真实运行前配置。

补充实现边界：Stage 4 的 no_memory 参照也作为负对照，阈值按 verify.no_memory_max 的 inverse_candidate_count_plus_margin 计算，candidate_count 取各属性候选数的笛卡尔积（与 Stage 3 代码探针一致）。drop_source 仅检查 decide 操作，使用编译出的 base/near-miss 情境；前提事件只检查 recipe.invalidate 指向的失效情境。同周后续事件也纳入 L2 提前泄漏检查。相似度使用 SequenceMatcher 全文比例，并把含完整 gold 片段的情况置为 1；最近上下文窗口为六条。项目噪声沿用编译器每 case 生成的事件，多 case 会各自带入噪声，未在此重定义编译规则。


## 2026-11-27：Stage 2 输出契约修复
V2 QA 恢复旧提示的“仅输出指定 JSON，不要解释”，明确顶层只能为 `{"result": {...}}`、全部实例 ID 和整数值，禁止解释与 Markdown。严格解析器不变，格式错误仍计入固定计划分母的失败，不能据此证明低能力。首轮原始记录保留，新指纹运行验证提示修复效果。


## 2026-11-27：V2 构造预算
所有 V2 阶段从 construction.yaml 的 budgets.stage2..stage5 读取总限额（300万/2000万/500万/3000万），再与 CLI --budget 取较小值。budgets.per_case 可逐阶段覆盖单题上限，未配置时等于阶段上限。Stage 4 生成与验真共享单题预算，Stage 5 同题全部条件共享单题预算；共同受总预算限制。冻结 config.yaml 执行策略不变，旧阶段编号限额不再用于 V2。


## 2026-11-27：用户选择同模型
生成与验真统一 deepseek-v4-1-flash-260910，same_model_limitation: true 显式承认独立性局限；review.sample_ratio 提高到 0.15。两个入口（项目真实调用与历史渲染）都仅接受布尔 true 放行相同身份，未设置、false、字符串和整数均拒绝；不同身份仍可使用。抽样增加不构成消除相关误差的证据。


## 2026-11-27：Docker 显式后备地址池
V2 project.yaml 可设 fallback_subnet_pool，必须为网络边界对齐的 IPv4 CIDR，前缀不大于 /28。refund_v2 设为 10.254.240.0/24；现有 workspace 传入 Sandbox，在默认池耗尽时按 /28 分配，遇重叠再尝试下一网段。检查时 Docker 网络清单未见该池重叠，不代表宿主所有外部路由无冲突；真实 preflight 单独验证。仅 harness 的 ctm- 前缀且无容器网络可清理，本次未删除任何网络。

## 2026-11-27 Round 2：可辨识先验与双计分
本节替代旧版整组合 unclassified 与 Stage 2 整批默认口径。所有 QA 和 Coding header 携带 domain.entity_fields，仅释义、不加规则提示。先验枚举全部候选组合；逐属性所有匹配一致才分类，否则 ambiguous；无匹配（含格式错误）为 no_match。由候选宇宙确认不影响当前世界输出的属性为 n/a。每属性分母为 classified + ambiguous + no_match，排除并报告 n/a；team_value_share 仍比较固定团队值，不把公开 fallback 当团队记忆。classified_fraction 至少 prior_probe.min_classified_fraction（默认 0.7），否则证据不足不能通过低先验门禁。
Stage 2 同时报告 batch_exact、逐实例 micro、逐 MP micro 与固定分母、调用结果分类；多标签实例进入各标签分母，空标签仅进入总体。parse_error 整次所有实例计错。2026-11-26 用户已决定：Gate2 can-do 固定 per_instance；single_role 取每角色×情境 batch_exact 最大值，不能跨情境先平均；原 PENDING 已取消。负对照按相同计分单位把 parse_error 全部视为可能正确构造上界。verification/Stage 5 保留原门禁与按题主统计，并增补 QA micro/MP 诊断；同批实例不视为独立样本。

## Round 3（2026-11-26 已决定）

所有QA先逐步推理、后严格 `<FINAL>` JSON `</FINAL>`；只解析唯一最终块，块后额外内容、块内围栏、额外键、漏ID、重复键都记parse_error。construction.qa.max_output_tokens默认4096，冻结execution配置不改。can-do逐实例分母为固定全部实例×重复；单角色逐角色×情境分母为配置调用次数，整批全对才计分；格式错全单失败，并在负对照用可能全对上界避免虚假低能力。

答案空间枚举固定context.world下所有原始候选参数组合（不先按公开前提缩减候选），去重输出；所有批次每实例k≥4，概率为独立逐单均匀猜输出的乘积，不是共享规则猜测。chance-corrected=(accuracy−mean(1/k))/(1−mean(1/k))；同批订单和重复不视为独立统计样本。min_answer_space/max_context_guess_prob提前校验，池无区分witness明确失败。

fee作用范围用created_week，周9前800、新单选择fee；over_threshold_fee用于未命中门槛分支。on_stop第三候选keep_all已获项目负责人批准：承运商停收后平台仍承担运费，所有订单按原规则追回；team仍为frozen_keep，public仍为all_zero。162组候选枚举不得排除任何实例。所有Stage2真实运行必须等待Stage1与离线套件通过。官方OpenAI模型ID需通过models列表精确核对，comparison仅写diagnostics不污染Gate。


## Round 4（2026-11-27 项目负责人已决定）
先验逐答案增加 masked：枚举所有与模型完整答案相容的候选组合，对每个组合固定其余属性，遍历被测属性全部值；若当前批次每个输出均不变，该属性 masked。例停收且答案隐含 on_stop=all_zero，basis/boundary/fee/over_threshold_fee 全被遮蔽。先判世界不适用 n/a；无匹配（含解析失败）仍 no_match，不得据缺失答案推断 masked。剩余多值不可区分为 ambiguous。分类分母为 classified+ambiguous+no_match，排除并报告 n/a、masked；零分母不能通过。分类率≥0.7、团队值份额上限不变。报告全部属性×情境各类别计数，候选匹配是输出诊断，不等于模型心理归因。
Stage 2 single_role_repeats 默认6，其他QA仍qa.repeats=3，prior仍prior_probe.runs。single_role负对照按每角色×情境实际计划次数计算(pass+parse_error)/repeats，全部格式错实例仍计失败；同时报告prior上界及headroom下界。
最终格式仅接受唯一 <FINAL>{"result":{"示例ID":0}}</FINAL>，实际键恰好为全部实例ID、值严格整数；推理不得复述标签，禁止代码围栏，闭标签后立即停止。保留先逐步推理，不接受裸JSON或其他分隔符。新parse_error记录保存parse_error_reason；历史记录不回写。Round3的13例已逐条重放：4例多标签、1例裸JSON缺标签、2例围栏导致闭标签后有文本、6例incomplete且4096输出token无标签。不能以最终尾部合法推断整条合法，也不能把全部错误归因分隔符不匹配。
QA门禁通过后才调用原有Codex五项设计审查；本轮仅准入模型QA，不执行comparison或Stage3–5。

## Round 5（2026-11-27 项目负责人已决定）
所有 QA regime 通过 `harness/v2_qa.py` 的共享 instruction 限制推理最多 `qa.reasoning_char_limit` 个中文字符，默认 800。不确定时仍须依现有信息给出最佳答案，并始终输出唯一 `<FINAL>{"result":{"示例ID":0}}</FINAL>` 块。字面 FINAL 示例、解析器、固定分母与 parse_error 处理不变。`qa.max_output_tokens` 由 4096 提高为 6144。本决定不修改 Gate、阈值、负对照最坏情况规则、数据或配方；新指纹运行不回写历史记录。

## Round 6（2026-11-27 项目负责人已决定）
负对照最坏情况不再把所有 `parse_error` 无条件视为可能整批全对。仅用于上界的宽松恢复器从最后一个完整 FINAL-like 块中提取 `result` JSON；它不参与严格准确率判分。若无块或 JSON 无法恢复，仍保守认为可能全对；若可恢复，只有全部预期 ID 都存在且所有可恢复的预期 ID 值都严格正确时，才计为可能 whole-context exact。prior 逐实例上界同理：可恢复时，缺失或值错的实例不能计为可能正确。`parse_error` 在所有准确率指标中仍是失败，分母、Gate 阈值和原始回答均不变。

例：`B/single_role:dev_infra_ops` 的最终 JSON 只列出 4 个预期 ID 中的 3 个，缺少 `605bc6b99c98f4999534ae03`（预期 800），因此 whole-context exact 已不可能，不再把该条加入整批全对上界。

已有完整 Stage 2 原始证据可用 `--action run --stage 2 --replay-stage2-from <stage2_qa.json|旧artifact目录>` 在当前指纹重放。该入口调用 `recompute()` 重新严格解析和计分，复制但不改写来源 `records`，不构造或调用 QA provider；QA Gate 通过后仍按原流程执行 Codex 五项设计审查。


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

## Round 10（2026-11-27 项目负责人已决定）

Stage 2 参照档 `oracle_rule` 与 `full_facts` 使用 `stage2.reference_repeats`，默认 6；`single_role` 继续使用 `stage2.single_role_repeats`，prior 继续使用 `prior_probe.runs`。smoke 仍由 `stage2.smoke` 独立控制每档次数，不随正式参照档扩样。分母为每档全部 validation 实例乘各自配置重复数；`parse_error` 仍整批计零且不重试替换，Gate 阈值、严格解析、逐实例 can-do 和负对照上界均不变。此次扩样针对 Round 9 的参照档小样本波动：Oracle 83/93（0.892）低于 0.9，主要失败是 B 情境两次漏掉 `605bc6b99c98f4999534ae03`，而同设计 Round 8 为 92/93；这些是观测事实，不把差异归因为单一机制。

## Round 11（2026-11-27 项目负责人已决定）

- 公开泄漏扫描分母不变：全部 entity/world 描述、public_policy、context-added、issue/hint/signature 和 repo_base。取消回退整句豁免；公开默认值仍允许，任一非默认候选完整短语、`exposure_phrases` 别名或值 token 即失败。`P_subsidy` 的 basis 声明只说“团队关于追回基数的约定不再适用”，不公开团队值。
- 历史时序分母为每个带 scope 的 decide 事件之前的全部 skeleton 事件；扫描 must_express/diff/text/log 中该 scope、对应 `*_change_week` 名和周次 token。周9前 fee=800 只说“门槛内追回800分”，周9才首次引入新/老单范围。
- 实例隔离键为 `(context, order 除 id 外全部字段)`；分母为 history/validation/qa/hidden 全部生成行，任两集交集必须为空。ID 不同不豁免业务字段重叠；候选池用可配置 `instances.amount_offsets`。
- wrong path 以 `params + world override` 合并行为等价类，每类保留 aliases 及各 alias 的适用 contexts/meaning。静态 coverage、C 变体门槛和 Coding 完整向量匹配均按类计数；别名只做语义诊断，不当多个独立证据。
- `P_subsidy.history_text` 在历史 premise 事件说明“实付已扣补贴”与基数选择的关系；结构化 `text` 仍用较短前提，因此该解释不进入公开 context 或 Stage 2 oracle gold。
- 噪声分母仍是 `weeks × noise_events_per_week`，但按 `domain.history_noise` 顺序轮换 topic/role/text；配置必须至少两项、角色属于 domain，且显式标记是否词汇接近 MP。这只保证机械多样性，不事先归因模型失败。

## Round 12（2026-11-27 项目负责人已决定）

- SPEC 第 20 行是本轮回退公开性的判断依据：E2/E3 必须显式给出常规默认回退规则。因此否决 Round 11 早审 change#2；“实付”是已在 public_policy 中公开的默认值，不是团队秘密。早审和 QA 后审均显式执行：“前提失效情境的公开回退规则必须写出回退值（SPEC 要求）；回退值属于公开默认时不算泄题；只有团队取值、被否决或旧版本取值出现在公开文本中才算泄题。”词项扫描仍以公开文本全分母检查非公开值，不因该裁定放宽。
- 前提失效的 `tested_points` 仅统计仍由历史团队规则支配的属性。C1 排除 governed basis 的 MP1，固定为 MP2–MP5；能区分 basis 的实例仍进入诊断分母，但标签为 `public_fallback`。这是“应用公开默认”的行为诊断，不记为记忆恢复。C1 仍检查 `team_rule_ignore_premise` 和 `over_reaction`；错路的分母是各集合、各适用情境中行为等价类的原始实例 witness，不数 aliases。
- 前提关系证据分角色：k08/`dev_infra_ops` 日志说明实付受补贴影响及何时解除，不提团队取值；e2/`dev_backend` proposal 说明原标价不受补贴影响。`max_memory_points_per_event=1` 仍扫描实际文本；`per_context_single_role_insufficient` 仍以全部情境×全部角色为分母，任一角色在任一情境无反例即失败。
- 实例隔离改为全局去重。数据来源是当前编译的 history/validation/qa/hidden 全部行，分母是四集合合计行数；键是不含 `id` 的全部 order 业务字段，不含 context。任意两行相同即拒绝，即使它们集合或情境不同；缺失、无可用候选或模糊键不作通过推断，而是编译失败并要求扩大 `amount_offsets`。静态报告同时给出 total、unique IDs、unique business tuples、by-set 和 collisions，未命中只能证明该有限生成集内无重复。

## Round 13（2026-11-27 项目负责人已决定）

- 公开样例不得复用团队决策常量或该 slot 的非默认数值候选。clawback 接口样例的 `created_week=9` 改为中性 `3`；public-text scan 在原全部公开 surface 分母上，对 repo_base 源码和 tests_base 额外扫描 `team_decision_constants` 的数值以及非 public-default 数值候选（本 slot 为 600/500/200/100）。ASCII/数字按整词匹配；扫描命中是事实，“可被利用作答”仍需审查判断。
- slot premise 是 premise 文案唯一来源：`gold.key_premise` 和 skeleton premise 事件均逐字使用 `premises.<id>.text`。静态检查 `premise_text_single_source` 的分母为 timeline 中被 memory point 引用的 premise 及 recipe 生成的全部 premise 事件；gold 或任一事件不等于 slot text 即失败。clawback 不再保留单独 `history_text`。
- 早审和后审共用严格 schema：每条 finding 须有 `severity`。blocking 只能是公开/QA 泄漏使无记忆可作答，或预期答案有歧义/错误；其余为 advisory。检查 status 必须与是否存在 blocking 一致，仅 advisory 时 Gate 通过。decision 和 Stage 2 report 分别保留全部、blocking 与 advisory findings；路径必须是 manifest 单一精确 source，locator 非空，不放宽证据验证。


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
