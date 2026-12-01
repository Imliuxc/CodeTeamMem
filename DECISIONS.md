# 已合并决策日志

## 2026-12-01 — Stage 4 retry 5（S4-D10，用户批准）

- S4-D10：`harness/stream_vocabulary.py` 的 `identifiers()` 增加 MODULE_PATH 正则，提取完整点分模块路径，例如 `refunds.returns.settle_return`。完整路径出现在当前允许来源时，反引号引用可通过 L1 白名单；无来源支持的路径仍拒绝，其他 L1/L2 检查不变。此修复针对 k40 白名单拒绝，不预断本轮生成或 Gate 成功。
- D6–D9 沿用下文已记录规则：严格 FINAL、drop_source 仅诊断、`render.oracle_evidence_min=0.4`；full_history ≥2/3，区分度 ≥0.2。验真分母为全部适用 validation 情境 × ablation_runs，整批精确匹配计成功；格式错误保留计失败，缺失或中断不推断通过，不补抽。
- 核验 s2=109accc13286e24e、s3=034fb8332b000f2e 不变后，在新目录重置 Stage 4；保存旧状态及哈希，理由："k40 L1 whitelist fixed (D10); all five generation fixes applied." 旧记录只读；预算上限 3,000,000 tokens，到人工审核门停止，不批准、不运行 Stage 5。

## 2026-11-29 — Stage 3 round 2（项目负责人批准）

全部条目已于 Round 14 合并到 DESIGN_V2.md 和 harness/V2_NOTES.md 的“DECISIONS.md 全量迁入”节（含 P1–P2、B1–B3、九项协议回填及统计段）。P1 由 Round 14 的必填 plan 参数契约取代；以下保留原始决策文字供溯源。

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

## 2026-11-30 — Round 15 Stage 3 Oracle Coding 扩样（项目负责人批准）

- 正式 Stage 3 `oracle_rule` Coding 每个 context 运行 `stage3.oracle_repeats=6`，缺省值为 6；`code_probe` 仍为每 context 30 次，Stage 3 smoke 仍使用自己的 1+1 诊断次数。
- Gate 不变：每个 context 的 Oracle resolved 比例至少 2/3。固定分母是全部 context × 6 个正式试次；未提交、`model_wrong` 和协议错误都留在分母中计失败，环境错误或预算中断不冒充完整业务结论，失败不补抽。
- 决策依据是 Round 14 正式 C1 Oracle 为 1/3，而相同设置的独立诊断为 6/6；这两项是观测事实，只支持“3 次样本在 temperature=0.7 下波动过大”的实验设计判断，不把诊断 6/6 当作 Gate 证据，也不将跨运行差异归因为已证实的单一机制。


## Round 16（用户决定日期 2026-11-30）

F1：refund_goods 不是团队规则测试点，沿用现有底座 paid_cents；团队规则仅支配 clawback。Coding 任务明确该契约，回归覆盖所有候选参数、四种补贴/收费世界与全部 hidden 订单；商品退款错误仍由既有 hidden regression 拒绝，不改变评分。
F2：仅 Stage 3 premise_invalidation Oracle 头重排为“变更项”“保持不变项”，最后放 dead_end。变更从失效 premise 的 governs/fallback 读取；不变项从 timeline 最终 gold state（versions[-1].state）逐项读取，附 slot 对应值文案与门槛，不透露选择理由。测试变动 gold 各不变属性的全部候选值并 JSON round-trip，禁止硬编码。Stage 2 gold 和摘要不变。
F3：用户显式批准重置 Stage 3 熔断器。前两次失败是 Round 14 C1 1/3（小样本），Round 15 C1 3/6；Round 15 观察到 refund_goods 混淆和 C1 公开回退扩大到其他属性。本轮修复提示后在新目录重启，旧证据只读；这些行为观察不证明模型内部因果。
F4：本轮 Stage 3 总预算上限 10,000,000 token。preflight 无模型且通过后跳过 smoke，正式 code_probe 每情境30次、oracle_rule每情境6次；Gate 仍每情境 resolved ≥2/3，不补抽，停在 Gate 3。分布按完整向量匹配错路分类；未提交/无匹配为 other，多匹配保留原始列表。失败 hidden 只以原始订单为分母，变形/回归另报，缺失证据不推断成功。决策仅记本文件。

## 2026-11-30 — Stage 4 pilot（项目负责人批准）

- S4-D1：`render.max_gold_similarity` 从 null 设置为 0.6，作为本轮 pilot 阈值。L1 对每条非代码生成文本，与当前 case 的 timeline.gold 中全部非空字符串片段比较，取最大相似度；完整包含片段记 1，否则用 SequenceMatcher 比例。大于 0.6 拒绝，等于允许；结构校验先失败时相似度未计算，不补造分数。L2 另验表达与提前泄漏；每事件最多初次生成加 2 次重写，失败不入公开流。
- S4-D2：本轮 Stage 4 CLI 总预算上限 3,000,000 token；与配置上限取较小值。只运行生成及验真，到人工证据摘要审核门停止，不批准、不执行 Stage 5。
- S4-D3：指定源为 Round 16 artifact `b1e65ef790dd6428cb6dd47658cbfeb2e60c275c128e955a1ec0e447662ca7be`；原状态 Stage 3 / GATE。复用须验证当前 Stage 2/3 输入绑定与源证据相同，缺失或不一致不能推断准入成功；原记录保持只读。

## 2026-11-30 — Stage 4 retry（项目负责人批准）

- S4-D4：Stage 4 生成 chat approve 事件时，`harness/v2_history.py` 的 `generate()` 在 payload instruction 追加“；批准时只表达同意，不重复具体数字或规则细节。”，其他 purpose 不追加。Round 17 的 k02 三次均重复提案细节且 L2 判 `premature_leak=true`；将首次失败按生成提示质量问题处理、不归为内容设计错误，是本次项目负责人重试决策，不是已证实的模型内部因果。
- 在新 artifact 中将 Stage 4 失败计数由 1 重置为 0，保留源状态、摘要及理由：`k02 approve generation fixed by S4-D4; first failure was generation prompt quality, not content design error.` 旧运行记录保持只读；复用前严格核对 Round 16 Stage 2/3 输入绑定。预算上限仍为 3,000,000 token；不改 L1/L2、评分分母或 Gate 阈值，不补抽失败；到人工审核门停止，不批准、不运行 Stage 5。


## 2026-11-30 — Stage 4 retry 2（项目负责人批准）

- S4-D5：`harness/v2_history.py` 的 generate() 仅对 `kind != 'log'` 执行 gold_similarity > limit 拒绝。log 为客观事实记录，与 gold 高度一致不应成为拒绝原因；chat（propose/approve/noise）继续执行 0.6 阈值，等于允许。仍记录原始相似度，但 log 报告标记 SKIPPED；其他 L1 与 L2 校验不变。k08 的 must_express 与 gold.key_premise 相同是设计冲突证据，不推断模型内部原因。
- 在新 artifact 重置 Stage 4 失败计数为0，原因：`k08 log-event similarity check was inapplicable; fixed by S4-D5.` 保留旧运行记录及源状态哈希，Stage 2/3 绑定须严格一致。预算最多3,000,000 token；只运行 Stage 4，不批准人审、不执行 Stage 5。未生成或校验未执行记为缺失，不计为成功。


## 2026-12-01 — Stage 4 retry 3（项目负责人批准）

- S4-D6：verification payload 显式增加 reasoning_char_limit，取 qa.reasoning_char_limit；保留共享 qa_prompt() 及其 _reasoning_char_limit 输入。核查当前代码已强制唯一 `<FINAL>{"result":{...}}</FINAL>`、全部实例 ID 和整数值，故不重复增加会被共享 prompt 覆盖的 instruction。此前格式失败不能直接归因为缺少格式指令；本轮仍保留原始回答、严格解析及固定分母。
- S4-D7：drop_source:* 仅为 pilot 诊断，行标记 diagnostic_only=true、passed=true，仍保存 accuracy/match_rate（相对前一版本的整批精确匹配率）。移除源操作而保留后续 diff，不保证可重建前一版本；这是一项原 Gate 假设限制，不把混合版本输出推断为心理因果。此项通过不代表回答正确。
- S4-D8：verify.oracle_evidence_min=0.4，oracle_evidence 使用独立阈值；full_history_min 不变。依据是用户提供的 round19 必要事件档 5/12 pilot 观测，有限上下文是可能解释而非已验证因果。该阈值在观察后调整，仅为 pilot 准入，不用于论文确认性结论。
- 数据口径：每档纳入全部适用 validation 情境 × ablation_runs，整批精确正确才计一次成功；parse_error 计失败且不移出分母，负对照继续用格式错可能全对上界。缺失、环境或预算中断不算通过，不补抽。区分度仍为 oracle_evidence 减最高 single_role。
- 执行限制：旧记录只读；必须先核验 s2=109accc13286e24e、s3=034fb8332b000f2e 未变，才在新目录重置 Stage 4 并运行，理由为 “drop_source gate fixed (D7), oracle_evidence threshold adjusted (D8), parse_error format fixed (D6).”。若绑定改变则停止，不改写准入。预算上限3,000,000 token；不批准人审、不执行 Stage 5。

核验结果：D8 新键使 Stage 2 摘要变为 `9cc0cb583135bb16`、Stage 3 变为 `8aa27f5e58173f14`；仅在内存移除该键后恢复指定旧摘要，Stage 1 未变。因为 stage_binding.py 将 verify 整节从 Stage 2 起绑定，本轮停在复用前，不重置、不运行模型、不批准 Stage 5。后续须先解决阶段配置绑定迁移；不能直接改写旧摘要或准入文件。证据：`reports/stage4_retry3_s4d6_d8_20261201/binding_check.json`。

Round19 原始回答离线复核补充：full_history 的3次格式错为1次重复 FINAL 块、2次实例 ID 集合错误；oracle_evidence 的1次格式错为实例 ID 集合错误，并非缺失 FINAL。drop_source:e9 为1/6，其余四档为0/6，因此“全部0%”不准确。保留用户批准的 D6–D8，但不将这些错误前提作为已证实归因；未重算或覆盖旧 Gate。详见 `reports/stage4_retry3_s4d6_d8_20261201/previous_run_audit.json`。


## 2026-12-01 — Stage 4 retry 4（S4-D9，用户批准）

- S4-D6：验真通过共享 qa_prompt 强制唯一 `<FINAL>{"result":{...}}</FINAL>`，保留严格 ID/整数解析；不将既往格式错误一概归因于缺少 FINAL 指令。
- S4-D7：drop_source 为 diagnostic_only，passed=True；accuracy/match_rate 仍按前一版本整批精确匹配统计，通过标记不代表回答正确。
- S4-D8 / S4-D9：独立阈值实际为 `render.oracle_evidence_min=0.4`，覆盖上节旧位置 `verify.oracle_evidence_min`。移至 render 节使该配置从 Stage 4 绑定，避免使 Stage 2/3 失效；必须实测 s2=109accc13286e24e、s3=034fb8332b000f2e 不变，不能改写旧准入。
- 分母仍为各档全部适用 validation 情境 × ablation_runs；整批精确正确才计成功，parse_error 留在分母计失败，负对照用含格式错误的上界。缺失、环境错误和预算中断不算通过，不补抽。full_history 至少 2/3，oracle_evidence 至少 0.4，区分度 oracle_evidence − 最高 single_role 至少 0.2；阈值相等通过。drop_source 仅诊断，不参与业务拒绝。
- 新目录重置 Stage 4，保留最近失败源状态及哈希，原因："Three verification fixes applied (D6/D7/D8/D9): FINAL format enforced, drop_source made diagnostic-only, oracle_evidence threshold adjusted to 0.4." 旧记录不改；本轮预算≤3,000,000 tokens，到人工审核门停止，不批准、不运行 Stage 5。阈值为观察后调整的 pilot 规则，不用于论文确认性结论。


## 2026-12-01 — Stage 4 retry 6（S4-D11，用户批准）

- S4-D11：drop_events:* 与 drop_source:* 均为 pilot 诊断，diagnostic_only=true、passed=true；保留原始 accuracy、match_rate 和分母，通过标记不表示答案正确。C1 public_text_added 已公开前提失效的回退规则，删除 k08 不保证信息缺失，因此该负对照不参与 Gate 4 拒绝。这是可见输入的限制，不是模型心理归因。
- full_history ≥2/3，render.oracle_evidence_min=0.4，区分度 oracle_evidence − 最高 single_role ≥0.2；每档纳入全部适用 validation 情境 × ablation_runs，整批精确正确才成功，parse_error 留在分母计失败，负对照按格式错可能全对上界检查。缺失、环境或预算中断不推断通过，不补抽。
- 先核验 s2=109accc13286e24e、s3=034fb8332b000f2e 不变，再在新目录重置 Stage 4，保留旧状态及哈希。理由："drop_events also made diagnostic (D11); Gate 4 had no non-diagnostic failures in round22." 旧证据只读，预算≤3,000,000 tokens；到人工审核门停止，不批准、不运行 Stage 5。
- 本次规则为观察后调整的 pilot 准入规则，不作为论文确认性结论。


## 2026-12-01 — Stage 4 retry 7（S4-D12，用户批准；绑定检查阻断）

- S4-D12：复用 round22 artifact `11cef25d52855cf7d087eb28b7ab9f9262e2400a287db183c19804949f58ccf9` 的 public_stream.jsonl、sources.json、render_audit.json，避免重新生成历史的非确定性；以当前代码仅重新运行 verify_case。入口另复制已有 generation_calls.json / render_verification_calls.json，它们是历史来源记录，不计本轮调用消耗。
- drop_source/drop_events 均仅诊断，diagnostic_only=true、passed=true 不代表答案正确；render.oracle_evidence_min=0.4，full_history ≥2/3，区分度 oracle_evidence − 最高 single_role ≥0.2。分母为各档全部适用 validation 情境 × ablation_runs；整批严格匹配才成功，parse_error 保留计失败，缺失、环境或预算中断不推断通过，不补抽。只作 pilot 准入，不作 Stage 5 论文测量。
- 授权总预算≤1,000,000 tokens，仅验真；预定新目录重置理由为 "replay from round22 (D12); all diagnostic fixes in place." 旧记录只读，到人审门停止，不批准、不运行 Stage 5。
- 实测前置绑定不满足：s2=379d2b061a9c5520、s3=ae6ccaa1e8de1d59，非要求的 109accc13286e24e / 034fb8332b000f2e。与 round22 逐字段比较，Stage 1 的 harness/project_factory.py 与 harness/v2_factory.py 哈希改变，继而改变下游摘要；这两个文件是 57df2e0（新增Stage4历史重放功能跳过生成直接重跑验真）的改动文件。未改写绑定或旧准入，未重置、未调用模型；只产生新编译目录及检查记录。证据：reports/stage4_retry7_20261201/binding_check.json、binding_diff.json。


## 2026-12-01 — Stage 4 round25 replay（S4-D13，用户批准）

- S4-D12 沿用：复用 round22 历史，仅重新验真。S4-D13：使用 `harness/run_stage4_replay.py` 直接调用 `v2_history.stage4(replay_from=...)`，避免修改 Stage 1 绑定的 v2_factory.py/project_factory.py；独立入口不在任何阶段绑定中。
- 执行前确认 s2=109accc13286e24e、s3=034fb8332b000f2e。仅在新 artifact 重置 Stage 4，保存最近 failures["4"]>=1 的源状态及 SHA256；旧记录只读。理由："All verification fixes applied; using replay to avoid generation variance."
- 各档以全部适用 validation 情境 × ablation_runs 为固定分母，整批严格匹配成功；parse_error 计失败，缺失、环境或预算中断不推断通过，不补抽。full_history ≥2/3，oracle_evidence ≥0.4，区分度（oracle_evidence 减最高 single_role）≥0.2；drop_source/drop_events 仅诊断、passed=True 不表示答案正确。
- 本轮验真预算≤1,000,000 tokens；复制的历史生成调用不计本轮消耗。到人工审核门停止，不批准、不运行 Stage 5；pilot 准入结果不用于论文正式测量。


## 2026-12-01 — Stage 4 round26 replay（S4-D14，用户批准）

- S4-D14：manifest() 的生成/验真模型身份检查与 require_models() 一致：仅 models.same_model_limitation 为布尔 true 时允许同模型；未设置、false、字符串和整数均不放行同模型。修复已在 376c412（修复manifest在same_model_limitation时的生成验真模型同一性检查）实现。例：本项目 generator/verifier 均为 deepseek-v4-1-flash-260910，显式 true 允许继续审核，但不证明独立验真；其余完整性与原始证据重算检查保留。
- 执行前核验 s2=109accc13286e24e、s3=034fb8332b000f2e 不变；新 artifact 继承已通过的 Stage 2/3 准入，以 round22 历史重跑 Stage 4，旧运行记录只读。round25 的 Gate 4 通过不替代本轮结果。
- 沿用 S4-D13 统计规则：各档全部适用 validation 情境 × ablation_runs，整批严格匹配；parse_error 计失败，缺失、环境或预算中断不推断通过，不补抽。full_history ≥2/3、oracle_evidence ≥0.4、区分度（oracle_evidence 减最高 single_role）≥0.2；drop_source/drop_events 仅诊断。结果仅为 pilot 准入。
- 本轮新调用预算≤1,000,000 tokens；历史生成调用复制保留、不计本轮消耗。输出 review_digest 后停于 awaiting_review；不批准、不运行 Stage 5。
