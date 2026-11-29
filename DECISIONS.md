# 已合并决策日志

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
