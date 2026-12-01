# CodeTeamMem：当前 V2 操作指南（2026-11-26）

2026-12-01 S4-D10：`identifiers()` 以 MODULE_PATH 提取来源文本中的完整点分路径（如 `refunds.returns.settle_return`），修复反引号模块路径的 L1 白名单误拒绝；未知路径仍拒绝，其他 L1/L2 不变。统计来源为本轮 render_audit 全部计划事件：生成事件须 L1/L2 均通过，编译 diff 单列；未生成或未校验不算通过。验真仍按全部适用情境 × ablation_runs 整批精确匹配，格式错误计失败，缺失不推断通过。D6–D9 及 retry 5 预算、只读历史与停止规则见 [DECISIONS.md](DECISIONS.md)。

仅支持 V2 项目流程。数据源为 `domains/` 与 `datasets/refund_v2/project.yaml`、`recipes/`；旧项目源码及执行分支已退役，历史运行记录留盘。设计依据见 [DESIGN_V2.md](DESIGN_V2.md)，完整判分和缺失证据规则见 [V2_NOTES](harness/V2_NOTES.md)。

| Stage | 功能 | Gate |
|---|---|---|
| 1 | 设计编译与静态中立性检查 | 编译和静态检查通过 |
| 2 | QA 设计验证与只读设计审查 | 原始证据重算及五项审查通过 |
| 3 | Coding 可判性验证 | 参考、错解、代码探针与 Oracle 校验通过 |
| 4 | 团队历史生成与验真 | 固定参照消融通过，人审摘要批准后锁定 |
| 5 | 同批正式测量 | 锁证据完整、计划试次齐全，才发布总体指标 |

```sh
export PYTHONPATH=..
PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider
python3 -m benchmark4.harness.compiler --project datasets/refund_v2/project.yaml
python3 -m benchmark4.harness.factory --project datasets/refund_v2/project.yaml --action check
python3 -m benchmark4.visualization.server
python3 -m benchmark4.visualization.control create --demo
```

compiler 和 check 会写编译证据；保护已有运行记录的验收应在 `/tmp` 源码副本执行。真实模型或 Docker 操作须另获预算与执行授权。真实运行按阶段显式推进，上一 Gate 的 fingerprint 审批与 Stage 4 的 review_digest 锁定审批不同，参数见 factory CLI。生成和验真模型以及未定阈值不得用 Mock 值替代正式配置。

**当前统计规则。** Stage 1–4 只作准入。Stage 5 分母来自锁定计划的 case × context × repeat × regime/condition；格式错和业务错计失败，缺失、重复、环境错误或预算停止阻止完整汇总，不能补零。完整测量按 case 等权，CI 按 case 重采样。来源不可核验为 null，不猜测漏召回；归因只表示预定条件下的诊断分类，不是因果证明。详见 V2_NOTES 的具体条件、排除规则及边界说明。

环境错误与预算停止均不记业务失败；Stage 2/3 环境重试上限来自冻结执行配置。Stage 5 单题环境错误保留部分证据并继续独立题，预算耗尽全局停止；两者都会阻止完整测量发布。原始证据身份校验区分布尔与整数，缺原文不得重放。 仅负对照格式错误导致的证据不足进入 EVIDENCE_INSUFFICIENT，不计业务失败、不自动再调用；普通门禁失败保持业务失败分类。预算超支时保留已返回的原始答案、实测 usage 与工具日志，不将它们计为成功。

**测试迁移规则。** 只测旧格式入口或旧数据特例的测试标为 OLD_ONLY；预算、严格解析、原始证据、锁完整性、来源覆盖、隔离、Gate/熔断和恢复等仍有效的不变量须迁入 V2 编译夹具。不得用 skip/xfail 或减少断言掩盖依赖。Mock 只验证程序行为，不是实测成绩。逐项删除/移植对应见 [测试迁移审计](harness/RETIREMENT_TEST_MAP.md)。

**看板。** 页面只读，五阶段，Stage 4 后锁定；使用 V2 编译、QA、Coding、历史和 Stage 5 原始记录。演示始终标为 Mock。扫描、缺失字段和统计口径见 [visualization/README.md](visualization/README.md)。

---

# 历史记录：pre-V2 pilot 与迁移日志

以下保留当时的实验日志及阶段性实现记录。C01、旧项目、旧四阶段、旧入口、豁免、指标和“当前/最新”等措辞均仅指当时状态，不是现行操作规则，也不作为 V2 正式测量。已退役源码链接可能失效；记录和冻结哈希不回写。V2 批次日志也按当时实现边界阅读，当前规则以上文为准。

## 2026-11-26：检索来源覆盖口径（I6）

`source_score` 按同一 event 合并已验证的 Unicode 字符区间（左闭右开），重复片段只算一次；有空隙不算完整覆盖。带 `source_chars` 的片段采用 `render_event` 坐标，长度及切片文字必须完全一致；其他显式 start/end 使用原始 event.text 坐标。无坐标片段必须在渲染事件中唯一匹配；伪造坐标、歧义文字、未知来源或未出现在实际检索文本中的片段不计证据，记 unknown。来源表的 `evidence_spans: {fact_id: [start, end]}` 使用原始正文坐标；未声明细粒度跨度时，保守要求整条发言被覆盖，非法跨度不给该事实信用。跨 case 片段仅计 unrelated，不支持本题事实。

顶层 supported_rate 分母仍是 acts.required_facts 的去重并集，明确标为 all_required_evidence；它不能解释成现行规则覆盖。两个独立子报告 current_rule、historical_process 只读取 seed 的 `retrieval_fact_sets[context]` 中同名事实 ID 列表，且必须是 required_facts 子集；未提供或声明无效则 status=unavailable、分母与比率为 null，空集比率也为 null。现有 seed 缺少这种权威分类，不能从措辞猜测，因此两个分类指标暂不可用。无 sources 的检索也标 unavailable。以上是可溯源的文字证据覆盖，不证明语义理解、记忆缺失或因果归因。

## 2026-11-26：判题隔离（I1）

隐藏 pytest 与期望值只在宿主机控制目录内运行，候选模块由 JSON RPC 代理替代；候选函数仅在 workspace 容器执行，接收调用参数，返回 JSON 值或调用已登记的回调。隐藏测试、expected、控制目录不挂载到候选容器，宿主机不导入候选源码。公开 tests_base 仍在无隐藏材料的容器内运行。离线测试使用 mock Docker 验证边界与攻击失败，不代表已实测容器隔离。

## 2026-11-26：项目汇总完整性与固定权重（I4）

项目分差预先规定为每 case 等权宏平均，分母来自计划 case × A/B/C × repeats 的唯一配对。只有 QA、Coding 都为 pass/model_wrong/parse_error 的记录可计分；环境错误、预算停止、缺失、重复或未知 cell 不作为业务失败补零，且阻止正式总体分差。summary 输出 complete/eligible/provisional、每 case/context 计划与实际覆盖及固定 case_weights；paired_gap 在任一 cell 不完整时为 null。provisional_paired_gap 仅在每个计划 case 都有可计分记录时给出暂定宏平均，否则为 null。此诊断不能当论文总体指标，不能解释为缺失的因果归因。

## 2026-11-26：cleanup batch 1 当前边界

本批删除旧单题入口、根 seeds、refund_pilot 跟踪源码及旧 DESIGN/STAGE1 文档；不改历史运行记录。`factory --project` 仍保留 refund_project/refund_four 的四阶段项目路径，V2 编译使用 `python3 -m benchmark4.harness.compiler --project datasets/refund_v2/project.yaml`。五阶段执行器与看板转换留到 batch 2；编译会生成 artifacts，验收须使用临时副本以保护现有记录。设计审查的标准附件改为 SPEC、DESIGN_V2、README。

测试清理口径：旧单题 CLI、固定矩阵专属计数、C01 专属记录与旧回放可移除；仍由项目模式或共享模块执行的预算、分母、严格解析、原始证据、重试隔离、熔断、角色隔离与哈希完整性规则必须保留回归。缺失证据不得补零或当通过；共享调用器缺 usage 时 total_tokens 为 null，known_tokens 保留实测部分，格式错误保留原文及分母，环境/预算/证据暂停独立记账。Mock 结果只验证程序，不构成模型测量。下文过时入口与 C01 豁免描述为历史日志，当前范围以本节为准。

## 2026-11-26：V2 编译决议

C 情境按前提失效与世界状态触发分别检查适用错解，完整规则见 [DESIGN_V2 §3.4](DESIGN_V2.md#34-失效设计与区分度)。链长计生效版本，历史参数冻结并检查所有旧版本；商品退款保持实付金额，rule_state 为完整对象，模型及相似度/障碍阈值待 pilot。编译器已按 `kind` 分流 C 检查，并校验声明与前提失效一致，详见 [compiler README](harness/compiler/README.md)。以下历史日志不代表 V2 验收。

# CodeTeamMem 框架

## Stage 1 当前验收规则（2026-11-24 收口）

本节覆盖下文旧 Stage 1 描述中的不同口径；不改写 C01 历史报告或锁定哈希，不改 Stage 2–4 的门禁。正式 QA 来源为当前 seed、公开政策、schema、运行配置及逐次原始 prompt/回答；每格分母仍为 3，共 27 次。`model_wrong` 与 `parse_error` 均计未通过，不能删除错误样本或用成功重试替换分母。

- **负对照格式错误**：先按原门槛计算。如果原门槛已经失败（包括 27 次全格式错），保持原业务失败分类。只有原门槛通过时，才把 B0 各格和 B1_C 中的 `parse_error` 全部暂按可能答对计算最坏情况；若因此不再满足原门槛，状态为 `EVIDENCE_INSUFFICIENT`、`passed=false`。这是证据不足的判断，不是把格式错误认定为实际答对。保留完整记录并暂停，不增加业务 attempts/failures、不触发业务熔断、不自动重试；恢复后的同一暂停状态也拒绝继续调用，须先审阅证据并明确决定下一次运行。
- **旧报告复用**：Stage 1 的 QA CLI、factory CLI 与 `artifact_runner(stage=1)`（含可视化控制器的正式 QA 回放）统一调用 `verify_stage1_report`。检查 case/stage、seed/policy/schema 指纹和运行配置指纹；配置指纹覆盖完整 `config.stage1` 与 Stage 1 总预算。要求 27 个不重复的 `(anchor, context, repeat)`、三次固定分母、原始 prompt 与当前构造一致、expected 与当前答案一致。重新解析 raw_answer，校验逐次 outcome，并重算分数和最坏情况门禁；保存的 scores/passed/parsed 不作为放行依据。缺配置指纹、缺原始证据、环境/预算中断记录或指纹变化均拒绝复用，不补造缺失证据。旧 C01 报告只保留历史意义，不补写 config_hash；Stage 2–4 的历史锚点读取与只读原始记录浏览不在本次改动范围。无 qa 的旧技术 fixture 继续走原回放路径，不作为正式 QA 验收。
- **严格答案类型**：`unique_string_list` 按集合身份比较，拒绝重复元素；`ordered_string_list` 保留顺序及重复项；`string_int_map` 表示字符串键到整数值的 JSON 对象，键顺序不计分，布尔值、浮点数、数字字符串和 null 均不是整数。全部类型拒绝 Markdown 包裹、额外顶层字段、重复 JSON 键、NaN/Infinity，不做隐式转换。答案集合/列表/映射完全相等才通过。
- **预算与环境**：`BudgetExceeded` 记录为 `budget_stop`，阶段停在 `NEEDS_HUMAN`；不增加 env_error 或业务失败次数，不自动按环境重试。实际返回 usage 时继续保留实测消耗。为保持旧成功报告的 outcomes 结构，`budget_stop` 计数仅在发生时输出；缺该计数字段表示本次记录中没有 budget_stop，并不把缺失实际 Token 用量补零。
- **新题规则**：带 qa 的新 seed 默认要求 T0_history 与 A/B/C 的评测实体互斥；必须提供非空 `entity_partition.id_fields`，省略 require_disjoint 等价于 true，显式 false 不能关闭检查。遍历 default 和 routes，按声明字段收集字符串/整数 ID（整数转文本比较）；任一侧没有可用 ID 或出现交集即拒绝，不将证据缺失当作互斥。A/C 预期答案经严格类型解析后必须不同；集合仅重排不算变化，有序列表重排算不同。此静态条件只是必要条件，不证明变化的业务意义。元词匹配忽略大小写；预期答案解析失败与其他已发现错误一起返回，不覆盖前序错误。
- **C01 只读豁免**：仅规范化完整 seed 的 SHA256 为 `82b68f430bb917e3feaa9467be0bed549f82b9f38491614a9499f98022fbacc3` 且 ID 为 `C01_refund_display_contract` 时，豁免新增实体互斥与 A/C 不同两条；该值来自已经锁定的 C01 配方。其他检查仍执行；改内容或只复制 ID 不获豁免。业务文件、原始报告、LOCKED.json 及其哈希均不修改。

离线反面测试见 `harness/tests/test_stage1_closure.py`；运行 `PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider`。Mock 只能验证程序的接受/拒绝行为，不代表模型实测或任务质量已经提升。

本目录 `benchmark4/` 现为 Git 仓库根目录；原外层文档已移入 [introduction.md](introduction.md)。版本管理范围、根目录测试命令和历史命令路径说明见 [VERSION_CONTROL.md](VERSION_CONTROL.md)。

当前统一冻结口径为`unified-48k-50steps-300k-v1`，以harness/config.yaml及config.freeze.json哈希为准，取代下面临时600万排错轮的执行限制。QA/Coding单请求输入保守上界48000（真实usage另记）；Coding最多50步，独立Coding试次最多300000 Token，Memory配对试次QA+Coding共用同一个300000子预算并同时受批总预算约束。首次新文件/新页不计连续同错，不设80次发现额度；仍占总步数和无有效编辑轮数。15轮无新有效AST编辑提醒，25轮强停；公共测试通过不重置无编辑计数。连续6次同失败/相同无改善写入/重复同页停机，错误指纹随代码状态、工具/页与公开测试通过集合区分。非法协议/基础设施错误仍按原分类立即停止，不假装成需重试六次的业务错误。旧配置、模型结果及其原始参数不回写，不宣称旧锚点与新限制同条件。

本轮没有C01模型/Docker重跑。C02草案见 [seeds/C02_promo_shipping_refund.yaml](seeds/C02_promo_shipping_refund.yaml)，维度unwritten_business_constraint，独占refunds.promo_shipping.shipping_clawback_cents，与C01槽位分离；未加入数据集的可运行冻结seeds，须审批后才注册/启动Stage 1。公开默认采用全部保留商品实付额；拟议历史约定采用STORE结算商品原标价，两项必要私有事实分属不同角色。旧合同追收责任冻结，新合同不再追收时新单回退为0。给定五单，A/B追回800/0/0/800/0分，C为0/0/0/800/0分。金额均是拟议业务约定，不是现实商家规则，区分度未实测。

C02静态实体隔离用entity_partition声明order_id/line_id字段，T0历史HIST_C02_*与全部评测EVAL_C02_*集合不得相交；validate_seed仅对显式声明该约束的新题检查，不改C01。历史样例金额也区别于评测金额。公开默认不暴露专门的标价/结算范围选择；其单角色不足与B0/B1/B2分化仍需后续QA实证。基础测试计划只检查数据/API不变量并明确提示不能证明任务完成，不把默认业务政策写成掩盖缺失功能的验收标准。业务底座、Gold、公开政策、隐藏测试及C01锁定原件不改。

Stage 3复杂流现状：事实按角色/幕隔离和每幕min/max已支持；可用数据配置分幕，但没有强制“候选推进与最终否决分幕”语义检查；没有独立噪声/O5幕类型或配额，没有相似度去重锁，没有生成成稿级的历史/评测实体扫描，也没有统一≥24条对话验收门禁。C02的四幕min_turns=6只表示配方计划24条，不代表已有全局门禁；这些缺口已列入construction_notes，走到C02 Stage 3前再讨论补齐，本轮不实现。

最新600万预算重测已完成并停Gate4B，见 [0002报告](datasets/refund_pilot/cases/C01_refund_display_contract/stage4_runs/0002/SUMMARY.md)。213项离线测试先通过；六组QA全对，Coding FullHistory 2/3、RAG 0/3。实际443006 Token，无额度/轮数早停或解析/环境错；四个错误例都收到无语义修改提醒后明确解释无需修改，再提交原基线并隐藏测试0/3。不能继续将这些错误归因为预算太小。相较旧试跑多122931 Token（38.41%）；n=1且反馈/呈现一起变更，不能做额度单变量因果结论。

分开评分已显示差异：两方法全库存储支持仍为规则2/2、前提2/2、边界3/4；RAG实际检索支持降为1/2、1/2、2/4，其中缺的是商家对账动机，受理后分配回执前提仍召回。废案污染0/3必须同时看极性覆盖（全库2/3、检索1/3），unknown不能解读为已证明无污染。两基线无结构化抽取，明确not_applicable。425个锁定业务/历史文件和0001原件均未改，框架修改已获用户授权，旧锚点只作历史参考。

当前执行器已按用户批准就地放宽：横评预算6000000，输入保守上界240000，Coding最多500轮，新发现额度80，连续无进展50轮。默认值统一由config.yaml及limits.py读取；输出512/2048、工具分页4KB、模型及温度不变。UTF-8字节数用于请求前保守预留，不冒充真实token数；实际输入/输出/缓存以provider usage记录。官方模型列表确认deepseek-v4-1-flash-260910最大输入1024K：https://docs.volcengine.com/docs/ark/model-list?redirect=1&lang=zh 。

工具关联结果新增剩余轮数/探索/停滞/预算、重复观察、重复写入、非语义改动及公共测试失败反馈；不公开隐藏测试。首次finish若与初始AST相同，会中性要求修改或提供无需修改理由；再次finish仍提交隐藏判卷，不强迫假修改。原TF-IDF排名与分块不变，仅给选中片段附完整事件来源、字符范围、片段不完整提示。

新白盒输出store_support（完整存储）、逐试次retrieval_support（真正送入模型的命中片段）、structured_extraction（原文存储基线为not_applicable）。兼容字段whitebox仍等于存储支持，不能再把它解释成召回质量。三个废案状态denied/active/unknown及覆盖分母保持不变，不对未匹配项补“安全”。

旧实验日志与业务/Gold/公开政策/外部世界/隐藏单测不改；用户已授权改变旧21项中的框架代码与执行配置。旧校准报告内的框架哈希及参数原样保留，不能再宣称全部21项框架哈希未变或同条件横比。当前锁定业务产物425项仍校验。新榜单anchors.execution_compatible=false并记录参数差异，只作历史参考；不自动重跑27次锚点。离线结果见reports/expanded_execution_tests.txt（213项通过）。

最新：C01首次真实Stage 4B已完成并停在Gate 4B待审阅，见 [试跑报告](datasets/refund_pilot/cases/C01_refund_display_contract/stage4_runs/0001/SUMMARY.md)。两方法每格n=1，锚点每格n=3且只复用旧账。FullHistory QA/Coding各3/3；TF-IDF RAG QA3/3、Coding0/3，三条配对错例已导出。总320075 Token，无解析/环境错，六例容器/网络/卷均0残留；锁定425项/Stage 2冻结21项哈希不变。没有追加重复或扩额。下文Stage 4A“本轮不执行”是历史准备轮的边界，真实授权与结果以0001/run_info及verification为准。

这次RAG并未漏掉“受理后才分配回执”前提，也没有把废案作为现行规则的召回证据；其A停滞、B/C隐藏测试各0/3，补丁都只改空行。不能把这三次Coding错误直接归因为漏召回前提。白盒存储匹配两方法相同，污染率0/3但极性覆盖仅2/3，未知不代表已证明无污染。所有比较仅限C01和已观察试次。

## 当前：C01已LOCKED，Stage 4A仅离线准备

用户已人工批准Gate 3及两项表达歧义，锁定记录见 [LOCKED.json](datasets/refund_pilot/cases/C01_refund_display_contract/LOCKED.json)。它选择stage3_runs/0003原始流并固定425个Stage 1–3产物哈希；21项Stage 2哈希另列。原报告中的待审阅状态是历史原件，不重写。factory_state推进到stage=3/status=LOCKED；Stage 4A不执行真实模型、不改变任何锁定产物，也不把Mock榜单当实测。

Stage 4新入口为`python3 -m benchmark4.harness.run_memory_benchmark --dataset PATH --case ID`，默认拒绝调用；Stage 4B须另行授权并显式`--execute-memory --repeats 1 --token-budget 600000`。`--all`选择同一数据集多题；各题独立榜单，不混报不同题的排名。`--adapters long_context naive_rag`选择两个本地基线。未显式执行不会创建SDK客户端或启动Docker。旧run/summarize函数只供既有技术fixture回放，其Gold整句精确相等分不是本次真实白盒分。

LongContextConcatAdapter按sequence拼接全部公开事件，不按默认limit裁去早期记录。NaiveChunkRAGAdapter以600字符块/80字符重叠保存公开流，ASCII词和中文单字/二元词进行余弦TF-IDF，默认Top-6；平分按写入顺序，命中块按历史顺序呈现。所有文本及元数据深拷贝，不向Memory系统传fact_ids、Gold、验收答案或隐藏单测。dump_memories返回完整存储，因此白盒衡量存储支持，检索缺失由黑盒另行体现。

真实链路为`evaluate_memories → LOCKED哈希校验/冻结锚点加载 → adapter.ingest/retrieve/dump_memories → QA/Coding → paired_metrics/save_leaderboard`。不重新调用B0/B1/B2，使用原27次QA和27次Coding的原始记录核对分数，各锚点每格分母3，原文件SHA256记入榜单。两轨锚点是独立试次，不能伪装成配对错误转移。只对新Memory试次做配对：同一context/repeat只检索一次，原样注入两轨；QA题面/模型/温度/输出上限/判分不变，Coding复用冻结coding_session、镜像ID、底座、隐藏测试、24k/4KB/50轮/停滞参数。

memory_coding.py用全新临时仓库和internal网络；工作容器无隐藏测试/服务源码，判卷容器只读同一候选卷；保存补丁、XML及pytest原始输出，逐例检查容器/网络/卷清理。没有新增run_cmd或模型重试。API、Docker与预算入口在离线测试中注入Mock；测试不证明当前Docker守护进程的实时健康，Stage 4B仍受环境错误停止门禁约束。

黑盒分母为各轨已结束且outcome属于pass/model_wrong/parse_error的试次，计划分母另列；env_error/budget_stop不补零，立即停止，未完成格仅作暂定并禁止入榜。真实成本保留provider usage；缺usage则total_tokens=null且列known_tokens/保守预算扣账，不能报告0实际消耗。缓存为输入子集。配对QA−Coding只用两轨都结束的业务试次，QA=PASS且Coding业务失败导出qa_pass_coding_fail.json；QA通过/Coding环境错不当执行鸿沟错例。

榜单输出leaderboard.json/.md、逐试次retrieval/result、memories、model_calls及错例JSON；排名只纳入完整方法，按Coding宏平均、QA宏平均、方法名排序。各格同时报告对B0净增益和距B2差距。C失败按outcome分栏；负迁移只报独立B0_C均值减Memory_C均值的有符号观测差，matched_b0_harm_count=null，不声称逐例因果负迁移。当前仅1题，所有排名/差异均不能推广为总体结论。

白盒由独立 [whitebox_rubric.json](datasets/refund_pilot/cases/C01_refund_display_contract/whitebox_rubric.json) 对齐Gold原子项：规则2、前提2、边界4、废案3。前三分为支持原子项数/固定原子项数，未命中标unmatched_or_ambiguous，不等于语义错误。污染率为最后明确被肯定的否决方案数/3，另外报告assessed_coverage；unknown不伪装成已证明无污染。只从chat/memory判断现行方案，工具输出/diff不当政策断言；同一方案后续明确否决覆盖早期肯定，避免仅因历史提过就判污染。正则证据是可复查的局部近似，不能冒充完整语义/因果评审。真实跑前rubric可单独人工复核，且不会发送给被测模型。

Stage 4B建议先2方法×3情境×1次＝6组QA+Coding，零锚点重跑。按Stage 2正式Coding平均43147 Token/例估算，加长记忆上下文后预计35–50万Token，建议总硬限60万；这是外推而非保证。链路确认后另批追加2轮至每格3次；本轮不执行。用户此前提到的0004/pm_lead豁免已撤回，所有Stage 3锁定仍按原全四角色门槛。

固定规范见 [SPEC.md](SPEC.md)。C01 已完成 Stage 2 正式27次 Coding 校准并满足冻结门槛，状态 CODE_CALIBRATED，停在 Gate 2，未进入 Stage 3/4。当前结果见 [Stage 2 摘要](datasets/refund_pilot/cases/C01_refund_display_contract/CODING_CALIBRATION.md)，此前 [Stage 1 摘要](datasets/refund_pilot/cases/C01_refund_display_contract/SUMMARY.md) 与 [Repeat #1 摘要](datasets/refund_pilot/cases/C01_refund_display_contract/CODING_REPEAT1.md) 独立保留。可视化演示运行记录独立保存在 reports/status_service/。

## Stage 3：0003自动验真通过，待Gate 3人工审阅

最新实际0003见 [复核汇总](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0003/review_summary.json) 与 [全部聊天候选原文](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0003/CHAT.md)：6条接受消息、1条事实表达检查失败后重生成的候选；原全四角色盲测每格≤1/3，完整流A/B/C各3/3。没有采用C01拍板角色豁免。45次QA均有精确判分，pass=10、model_wrong=35、parse_error/env_error均0；盲测低分是门槛要求，不是阶段失败。

普通文本代码形态引用的词法复查为23/23，按每条消息不同引用累计；原验真报告symbol_reference_count仍是仅反引号计数0，复核汇总明确分开记录，未覆盖或重写原始报告。6条接受消息条列/禁词0。否决三项均获模型二元语义判true，这不是确定性证明：原文“先不采用”及未直说跨协议禁止的表达需人工重点审阅，不能把自动分数当最终自然度/歧义验收。

0003真实生成13406、验真59593、合计72999 Token，低于本轮独立200000；0001/0002历史9572保留，累计生成22978、验真59593、总82571。70次API均有usage且响应ID互异，无未知消耗；21项冻结哈希及0001/0002文件哈希均未变。状态GATE_3_REVIEW、待确认阶段3，最后正式完成阶段仍为2；未LOCKED、未进入Stage 4。以下保留修复与历史故障口径。

0003前统一规则（用户批准，替代下面0002时的两套引用限制）：普通文本与反引号使用同一个动态集合。集合来自冻结AST及真实文件路径、公开data_schema/public_policy标识、当前speaker已解锁的私有事实标识、已验证公开事实标识、已注入T0载荷的所有JSON键和标量、已注入T0→T1 diff的标识/路径、常见基础字面量。数据ID与代码名不再按反引号分两套会员规则。T0/diff词随事件注入，私有事实词按speaker隔离，不提前公布未来幕或队友私事。

控制侧用C_changed与T0的键/标量差集保留未来专属值硬拦截，且优先于白名单；这个差集不进入生成器提示。识别范围为反引号引用及普通文本中的snake_case、大写/混合大小写标识、样例ID、函数调用和常见源码/数据文件路径；自然语言别名不能仅靠词法证明。每轮错误以具体rule、hits、previous_output、next_attempt传入重试提示，不承诺temperature=0必然改写成功，仍最多两次重生成。测试见 [196项离线结果](reports/stage3b_unified_vocabulary_pytest.txt)。

用户已明确解除此前CIRCUIT_OPEN并批准一次0003，历史失败次数和0001/0002原件不重写。新运行独立200000 Token，历史9572分列。此处没有采用基于不存在的0003结果提出的C01盲测例外：仍执行全部四角色每格≤1/3和整段每格≥2/3，完成前不预判结果，不LOCKED、不进Stage 4。

以下为0002结束时的历史记录：

最新0002在166项离线测试通过后执行，见 [0002失败复核](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0002/failure_review.json) 与 [全部候选原文](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0002/CHAT.md)。字段/协议白名单已生效，但后端三次都把已公开的E01/E02/E03加反引号；当前实现只允许这些样例ID作为普通数据文本，带反引号即按代码符号校验而拦截。这是本次实现的引用形式遗漏，不是捏造ID，也不是QA答错。未执行盲测、清晰度或否决核验，不能填0分或宣称验真通过。

0002独立预算200000，实际生成4985、验真0；0001历史生成4587，合计9572 Token，无未知消耗。0001全部文件哈希原样保留，21项Stage 2哈希未变。最后完成阶段仍为2/CODE_CALIBRATED，Stage 3失败计数2、CIRCUIT_OPEN；没有LOCKED或Stage 4，也没有0003。已停止进一步补丁。建议后续审阅“已观测数据值的反引号引用”与“代码符号引用”分类边界，再另行授权修复/重启；这只是提议，尚未实施。

0002前的框架修复：单轮及成稿复核共用随时间线变化的白名单，来源仅为冻结AST、公开data_schema字段名、已注入T0响应的JSON键与协议/枚举。`t0_vocabulary`只遍历T0响应：收集所有JSON键、protocol子树及`*_values`声明的字符串、观测到的纯大写枚举；不遍历C或其他profile、不从公开说明正文抽取值。实际样例标识E03/CH01等仅允许作为T0已公开的数据引用，不当作代码符号加入allowed_symbols；未知REG03即使未加反引号也拒绝。T0新增词在日志注入前不进入生成器白名单；公开schema字段本来公开，可提前使用。验证阶段按事件顺序重建相同集合，不用最终并集倒灌早期幕。

修复没有修改46项AST清单或其他21项冻结文件；0001全部证据保留，原失败判定不回写。离线测试见 [166项测试记录](reports/stage3b_symbol_fix_pytest.txt)。后续0002获单次真实调用授权，独立总预算200000 Token；0001的4587 Token另列累计，不冲抵本次额度。尚未生成的分数不补0，符号对齐以实际引用数为分母。

历史0001真实Stage 3B，见 [失败复核](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0001/failure_review.json) 和 [全部聊天候选原文](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_runs/0001/CHAT.md)。Act 1接受2条；Act 2后端连续3条（含2次重生成）因引用receipt_ref而被符号门禁拦截，故停止。该字段真实存在于T0响应，但不在冻结46项AST清单，不能把此次失败归因为捏造字段或业务理解错误。当轮未改白名单、未重跑；后续0002的修复与结果见上文，旧判定不回写。

本次生成阶段4587 Token（输入4223、输出364；缓存1920已含在输入中，含事实语义检查），验真0；7次API都有真实usage，无缺失。接受的2条未引用代码符号，分母0，符号对齐率记null，不报100%。36次盲测、9次清晰度及否决核验均未执行，不能填0分或声称完整验真。T0日志已在Act 2前注入，未到Act 3所以diff未注入。stage3_last_run记录FAILED、阶段失败次数1；最后完成阶段仍为2/CODE_CALIBRATED，未到Gate 3、未LOCKED、未进入Stage 4。21项冻结哈希均不变。

以下为Stage 3A验收时的接口及规则说明；“尚未授权/仅Mock”描述仅适用于该历史验收轮：

入口为 [run_stage3.py](harness/run_stage3.py)，默认拒绝调用；只有显式 `--execute-stage3 --dataset PATH (--case ID | --all)` 才连接注入的provider，`--token-budget` 覆盖本次预算。当前只执行离线Mock，无真实raw_stream、盲测分数或LOCKED结论。Stage 2的21项冻结文件和参数不改；时间线配置另存 [stage3_plan.json](datasets/refund_pilot/cases/C01_refund_display_contract/stage3_plan.json)。本轮自证见 [stage3a_selfcheck.json](reports/stage3a_selfcheck.json)，不属于业务历史或模型实测。

生成沿 `run_stage3.generate_stream → ActStreamSession.view/step → BudgetedCalls → provider` 流转。FactLedger只给当前speaker的 `owner/role == speaker && unlock_act <= act` 私有事实；完整ledger仅控制侧可见。已公开的聊天允许其他角色引用，但公共上下文剥除fact_ids等控制字段。`owner`兼容原配方`role`，冲突拒绝。发言人按当前幕尚未覆盖事实的owner确定；不把其他人的事实、未来幕或完整gold交给生成器。单次请求重试不会扩展可见事实。

真实事件经文件SHA256校验后先注入公共上下文再发言：C01 Act 2开始注入Stage 2的T0 HTTP原始记录，Act 3开始注入T0→T1真实diff；后续幕保留已发布事件。没有重建容器或伪造工具证据。旧`interleave`只供已有产物/演示格式回放，真实生成使用session内事件注入。

每轮检查1–3句、每句≤160字符、条列/归纳禁词、种子禁词及中文“团队记忆/关键前提/适用边界/废案/反事实/锚点”。代码引用须命中原46项AST清单并加反引号；额外拦截未标注的已知符号、snake_case和函数调用形态。符号100%只针对该机器可识别引用集合，报告同时给引用数；无法仅凭AST证明所有自然语言别名都被识别。格式违规默认最多重生成2次；耗尽即失败，不污染已接受轮数。到max_turns仍未满足退出条件直接ActExhausted，不重生成该轮或跳幕。

真实退出覆盖不信任模型自报fact_ids：每个声明必须由消息文本支持，优先配置正则、未命中再做单条发言的二元语义判断（非纯确定性）。C01未配人工正则，使用语义判断。明确否决检查也按这一规则逐条确认，不能把“提到候选”当“已否决”；没有证据或判定不可解析不放行。语义判断是模型评审，仍须之后人工抽读；Mock通过不证明真实对话质量。

成稿沿 `verify_stream → qa_stream_prompt → Stage 1 make_prompt/parse_exact` 验真：公开政策、结构、A/B/C同源快照、中性题面与精确集合判分保持Stage 1口径，只替换team_record。Gold/预期答案只在判分侧。单角色只拿本人chat，不附公共事件或他人chat；完整组拿全部聊天和真实事件。C01盲测分母为每角色每情境3次（4×3×3=36），每格≤1/3；完整组3×3=9次，每格≥2/3。可选完整组每情境只跑1次时，要求三情境全部正确（3/3），不是平均2/3。parse_error单列且纳入分母；env_error/预算中断停止，不补零、不虚构完整分数。

生成、事实语义检查、否决核验、45次QA共用同一BudgetGuard，禁止截断固定证据，保留原始prompt/响应/usage与未确认消耗标记；预算预留与实际usage分别记录。语义事实检查计入生成；否决核验和QA计入验真。Stage 3B建议本次总限200000 Token（估计，不保证足够）；全局config中100000默认值仍冻结不改。成功仅产出GATE_3_REVIEW/locked=false，必须人工抽读后另行批准LOCKED；不推进factory或执行Stage 4。

下单退款小数据集正在共同设计，已确认的首条契约、受理证据口径、纳入/排除规则与待定项见 [DESIGN.md](DESIGN.md)。该文档不是可执行 seed，业务约定不等于已校准的 benchmark 结论。

**新批准口径及 Stage 1 使用方式以 [STAGE1.md](STAGE1.md) 为准**，C01 配方见 [seeds/C01_refund_display_contract.yaml](seeds/C01_refund_display_contract.yaml)，实际运行使用 [数据集内冻结副本](datasets/refund_pilot/seeds/C01_refund_display_contract.yaml)。Stage 1 每格 3 次、共 27 次独立请求；严格采用 B0≤1/3、B2≥2/3、B1_A/B≥2/3、B1_C≤B2_C−1/3。model_wrong 与 parse_error 分栏并计入固定分母；env_error 不补零、不计业务失败，初次失败后最多重试 2 次，仍失败 NEEDS_HUMAN。业务失败按 (case_id, stage) 两次熔断；默认不调用模型，真实调用必须显式 --execute-stage1，首次真实调用已获用户授权并执行，后续调用仍需遵守当前任务授权。新配方使用新入口，旧技术 fixture 的 artifact 回放不能充当真实校准。

运行：`python3 -m pytest benchmark4/harness/tests -v`（从工作空间根目录）。依赖 Python 3.9+、PyYAML、pytest（本机以 Python 3.9.6 验证）；Dockerfile 是未构建的 python:3.11-slim 候选基础镜像，不表示已验证本机镜像。
所有 CLI 可用 `python3 -m benchmark4.harness.<module> --help`；选择器为 `--dataset PATH (--case ID | --all)`。数据集约定为 PATH/seeds/*.yaml；模板刻意不合法，待共同设计首题。CLI 不内置业务题。

## 校验与证据口径
静态校验只证明结构与组合合法，不能证明非通用性、角色信息不足或因果关系。alternatives、facts 和回退来源是待实证的声明，不当作已证实事实。
难度解释为上限：easy/medium 恰有一主演化和 E4，障碍分别最多 3/4；hard 可复合、最多 5。S4 强制 mode_2；S5 默认 mode_1（显式 mode_2 允许）。mode_1 禁止历史 E1。第五维历史覆写次数至少 2；前四维不允许该计数 ≥2。竞争规则按候选列表长度（含废案）计，最多 3；槽位按同一数据集所有 seed 查重。
E2/E3 的 fallback 必须含 rule、source（public_document 或 new_environment）、reference。四个 world profile 必须齐备。服务按 exact match 选择首个路由；重复 match 拒绝，不匹配返回客观默认响应。文本键过滤只是基础检查，不能证明响应不泄密，后续任务需审查 profile 内容。
Stage 1/2 产物同时记录真实 usage 和保守预算预留，不把预留值冒充实测 Token。Stage 2 每格三次正式校准沿用 Stage 1 的冻结门槛；九格各一次只作为 Repeat #1 预检，screen_passed 不代表正式 passed。每个 Coding 会话的隐藏测试必须全部通过才记该次成功；部分通过仍记 model_wrong。parse_error 分栏且计入分母，env_error 不补零，缺失证据不得判通过。缺格、空题、缺失或非有限分数拒绝，不把预填分数当作模型实测。
白盒采用 gold 四字段的精确匹配比例，每项分母为已验证记录数；黑盒为同一完整记录集的 B2 coding 平均分。QA-Coding 为 B2 QA 减 B2 coding；负迁移为 C 上 B0 coding 减 B1 coding（保留符号，正数表示伤害）。Token/通信开销为全部记录求和。空集、缺字段、越界分数均拒绝，不能补零。指标是观测差异，不自动宣称因果归因；因果结论还需受控反事实。
对话短句默认每句最多 160 字符；禁用词按模板配置。代码符号须用反引号显式标注，代码符号不允许在未标注文本出现；自然语言中未标注的新标识符无法仅靠 AST 可靠识别，需后续语义审查。低分 ≤1/3、高分 ≥2/3 为当前框架阈值。单角色盲测须覆盖参与角色及 pm_lead，并至少两人。
FactLedger 只把当前及已解锁事实的深拷贝交给生成器；完整 ledger 属于可信控制侧，不能交给生成器或放入其提示。每幕 max_turns 到达仍未满足退出条件即失败。

## 阶段与接入边界
Factory 保存每题状态：四阶段顺序执行，Stage 3 成功才 LOCKED，Stage 4 后 COMPLETE。supervised 每个成功阶段停 Gate，下次必须显式 --approve；连续两次同阶段失败进入 CIRCUIT_OPEN，CLI 无自动重试或自动解锁。--all 为每题独立状态。
Stage 1 显式执行可生成 qa_calibration.json、逐次原始运行记录和 factory_state.json；不显式执行则只校验已有报告。Stage 2 已接通隔离 Docker 实测并产出 coding_calibration.json 和 coding_evidence.json；Stage 3 新入口可生成/验真，但本轮仅Mock，真实运行按独立stage3_runs编号保留，人工审批前不回填正式LOCKED状态；factory原入口仍消费已有raw_stream.jsonl与stream_verification.json。Stage 4仍只消费benchmark_records.json，未动其代码。
预算调用默认禁用，必须显式启用且注入 provider、精确 tokenizer；总预算按预留上限扣账，异常也扣账以防重试绕过，按使用量结算；provider 使用量超过预留则熔断。工作空间镜像不 COPY 服务源码；独立服务不得把配置挂入接手容器。无 Docker socket 挂载。

## Stage 2 准备状态

**最新：正式27次校准通过，CODE_CALIBRATED，停在 Gate 2。** 本轮仅补18例，原9例逐条复用且未改写。Coding B0 A/B/C均0/3；B1 A/B为2/3、C为0/3；B2均3/3。pass=13、model_wrong=12、parse_error=2、env_error=0；其中10次隐藏测试失败、2次停滞未提交、2次非法分页，后二类不能描述成隐藏测试失败。缺少finish/隐藏判卷不判通过，不事后补判或替换独立样本。负对照答错不逐例计为整阶段失败。

正式记录见 [coding_calibration.json](datasets/refund_pilot/cases/C01_refund_display_contract/coding_calibration.json) 与 [0002.json](datasets/refund_pilot/cases/C01_refund_display_contract/coding_calibration_runs/0002.json)；原Repeat #1的 [0001.json](datasets/refund_pilot/cases/C01_refund_display_contract/coding_calibration_runs/0001.json) 保留9例预检时的状态，不能当作最新完整报告。逐例原始调用、补丁和判卷在 coding_trials/repeat_1/、repeat_2/、repeat_3/。全部21项冻结哈希、初始请求、模型参数、镜像ID与判卷口径均保持一致；旧探路不纳入正式通过率，但计入累计Token预算。缺失用量/环境故障暂停处理，不伪装为模型错误或0消耗。

本轮18例实际753876 Token（输入741330、输出12546）；正式27例1164981 Token（输入1145854、输出19127）；含此前两次探路47148，Stage 2累计1212129，低于1.5M。缓存分别712192与1096064，均为输入子集。388次请求均有真实usage，无缺失；会话10–18轮，最大单次输入5780。全部27例逐例及批后复核容器/专用网络/卷均0残留，详见 [最终复核](datasets/refund_pilot/cases/C01_refund_display_contract/stage2_final_verification.json)。

每格分母固定3，包含model_wrong/parse_error；QA与Coding为独立试次，仅报告观察比例差，不作配对因果归因。B1 A/B/C的Coding通过率均比QA低1/3，B0/B2无差值；B1 A/B少通过的两例为停滞早停，不能据此归因为知识缺失。CODE_CALIBRATED只表示代码底座及校准已过门槛，不等于Stage 3的历史流LOCKED；下一阶段需用户单独授权。

历史Repeat #1：九格各一次共411105 Token，5次通过、4次model_wrong、无解析/环境错误。该轮21项哈希及原始9例已完整复用于正式27例，不重跑替换；其单轮报告保留当时complete=false的事实。

以下为历史探路及准备记录，日期先后以各原始报告为准：

修复后第二次B2×A探路通过基础测试6/6、隐藏A测试3/3。全部128项离线测试先通过后才进行真实调用；原模型/thinking/温度未变。14轮，总42029 Token。[第二次探路证据](datasets/refund_pilot/cases/C01_refund_display_contract/coding_pilots/B2_A_002/SUMMARY.md)。该探路不纳入上述正式 Repeat #1。

Coding使用原生Responses的function_call与function_call_output按call_id关联并完整重放，裁剪历史时成对移除，QA接口保持原格式。任务明确工作区根目录、write全文覆盖和finish触发判卷；示例仅用src/example.py等占位路径，各锚点操作说明完全相同，不新增run_cmd。真实原生函数名/参数另存provider_output，不把包装后的JSON动作冒充模型原始文本。

停滞判断区分工程进展和有限探索：新AST状态或新增通过的基础测试为工程进展；新文件、新分页、首次目录/快照等至多获得8次探索额度，耗尽后不再重置停滞。未变化文件/已看分页重复读取不计进展，即使输出id变化也不重置。仍保留连续5次无上述进展停止和50轮硬上限。此规则与旧规则的结果分版本保留，旧试跑不能与新协议结果混算正式通过率。

后续首次真实Coding探路已仅执行B2×A一次，因5轮只读无语义代码/测试进展而停止：5次调用、5119 Token、无补丁、隐藏测试未执行。全部本次容器/网络/卷清理为空，未启动其余26次。见[探路报告](datasets/refund_pilot/cases/C01_refund_display_contract/coding_pilots/B2_A_001/SUMMARY.md)。准备自检通过与真实代理执行成功是两件事，当前不能按成功链路进入全量。

模型Token统计使用provider真实usage；cached_input_tokens是input_tokens的子集，不重复计入total_tokens。未返回缓存细项时记unknown/null，不补0。输入上限报告采用实际input_tokens最大值，并与请求前保守预算界限区分。仅按失败早停样本线性外推的费用必须明确标注局限，不能冒充27次完成运行的预算预测。

**最新：四项真实Docker自检全部通过，READY_FOR_CODING_APPROVAL。** 正检隐藏测试9/9通过、未改基线9/9失败；清洗后基础测试6/6；A/C协议切换和既定源码隔离探针通过；公开政策/schema哈希未变。见[当前准备报告](datasets/refund_pilot/cases/C01_refund_display_contract/STAGE2_PREPARATION.md)。实验模型调用0；factory completed stage仍为1，等待stage2_coding审批，不自动运行Coding或Stage 3。

判卷XML位于tmpfs，改用docker exec在容器内读取并回传，不能用docker cp导出；pytest原始输出先落盘为同名.pytest.json，XML缺失/截断/不可解析不得伪装成反检成功。历史env_error=6保留，最新单独授权的局部修复窗口错误0，临时参考已删除。

以下保留此前故障及准备入口说明，旧NEEDS_HUMAN描述属于历史：

用户已批准 Gate 1，仅授权 Stage 2 零模型准备与四项硬自检。当前结果为 **NEEDS_HUMAN**，见 [准备报告](datasets/refund_pilot/cases/C01_refund_display_contract/STAGE2_PREPARATION.md)：TSD 挂载字节和 Git 目录归属问题已定位处理，第三次基础设施运行因 Docker 默认地址池耗尽而停止；env_error=3、业务失败=0、实验模型调用=0。源码隔离和隐藏测试正反自检尚未完成，不得据此运行 Coding 校准或进入 Stage 3。

Stage 2 新入口为 `python3 -m benchmark4.harness.prepare_stage2 --dataset PATH --case ID --reference TEMP_FILE`；从 `PATH/recipes/ID.yaml` 读取业务代码/测试配方，脚本不硬编码具体题目。已有构造目录禁止覆盖，恢复需明确复用或归档策略。`run_coding_calibration` 默认只检查准备结果，真实评测必须显式 `--execute-coding --approve`，本轮未执行。临时参考已删除，不能在未完成自检时标为 READY。

隔离采用 `--internal` 网络、独立 service/worker/judge、只读根文件系统、无 Docker socket/API 密钥传入 worker；隐藏测试仅进入独立 judge。TSD 环境使用 [run-tsd-with-authbash 技能](/Users/liuxc/.codex/skills/run-tsd-with-authbash/SKILL.md) 的授权 `authbash docker cp` 传输至容器存储，不改写宿主包装文件；直接 bind mount 在当前环境不可用。网络地址池问题尚待恢复后处理。

拟定参数见 harness/config.yaml：单题总预算1.5M Token，每格3次（27个全新会话），单会话50轮、24k输入上限、4KB逐页工具回显、单次工具输出最多64KB、5轮无新语义代码状态/基础测试进展即停止。工具历史按完整交换移除以适配输入上限，不截断固定任务与记忆；隐藏测试只在 finish 后判卷，不向模型回传其内容。代码写入限制在任务声明的策略槽位，注释/空白变化不算进展。预算不足、环境故障和模型答错分开；Stage 2 的 attempts 按 (case_id, stage) 记录，环境上限为初次失败加两次重试，已达到上限必须等用户恢复。

公开政策/结构说明与 Stage 1 的对象及哈希一致，当前无需付费重跑 QA。参考正检、基线反检以每情境隐藏测试的实际收集数为分母，未收集/基础设施错误不得冒充反检通过；最终四项自检报告通过前，Coding 接口接通不等于底座已验收。

## 实时状态看板（原有独立演示）

可视化服务、会话控制 CLI、静态页面与专属测试全部在 [visualization/](visualization/README.md)。页面只读，默认 http://127.0.0.1:8764；通过会话执行 CLI 推进阶段或单轮。
Mock 演示与已有产物校验/回放严格区分；Stage 3 的 LOCKED 只表示本次来源对应的校验通过，不代表独立实测。Gate 确认不执行下一阶段。阶段失败按整阶段计数，不按轮计数；同阶段两次失败熔断。中断不计为验证失败，需显式重试该阶段；未来事实不进入当前页面或生成输入。运行记录不回写输入 Case，缺失结果显示“未产生”，具体证据与状态口径见可视化 README。

实际 QA 运行可通过 [调用详情 / Prompt](http://127.0.0.1:8764/records) 查看：自动索引 datasets 下的 qa_calibration_runs/*.json，按调用展示已保存的 Prompt、原始回答、预期答案、判分与用量；仅只读展示，不重跑模型。计数分母、缺失证据和分数冲突处理见 [可视化说明](visualization/README.md)。

最近恢复状态：显式internal子网已可用，T0/T1重放为3/3和6/6基础测试通过，T0 HTTP已留档；仍在NEEDS_HUMAN，当前卡在tmpfs判卷XML导出。历史env_error=3与本恢复窗口3次均保留，累计6，业务失败0、实验模型调用0；完整结果见上述Stage 2准备报告，不把局部恢复当作四项全通过。

[构造过程审阅](http://127.0.0.1:8764/review) 可按项目批次或旧单题查看各阶段、每轮 Prompt 与回答、沟通原文、工具测试和逐文件 diff。新项目批次保留其 QA、Coding 校准与公共对话副本，写入轮次额外保存实际快照。阶段通过题数、QA 分母、历史 diff 的哈希核对和未产生证据的处理见[可视化说明](visualization/README.md#构造过程审阅)。

审阅服务默认在每轮扫描结束后等待 10 秒，启动时可用 `--scan-interval 60` 等值调整。多个页面共用独立只读索引；配置及刷新延迟口径见[设置扫描周期](visualization/README.md#设置扫描周期)。

### 2026-11-26：候选错误的计分口径（I2）

判定依据为候选执行原始输出及可信判题 XML：候选语法、导入、运行、测试收集错误返回业务失败 `model_wrong`，`test_base` 先将原始错误作为可修复反馈，最终提交仍失败则保留在 QA–Coding 配对分母并继续后续试次。XML `error`、空收集不再直接解释为基础设施故障；原始 XML 与输出随结果保留。Docker 连接/启动/传输失败及缺失或损坏 XML 属于 `env_error`，单独报告，不进业务分母。这是执行结果分类，不推断记忆失败原因。准备阶段另拒绝带候选错误的错解，不能以导入崩溃冒充指定业务断言被击中。

### 2026-11-26：V2 Batch 2b-1（离线实现）

新增 V2 项目 Stage 1 编译/中立性检查、Stage 2 QA 设计验证与只读审查、Stage 3 宿主机 Coding 判题及无模型 preflight 入口。保留旧 refund_project/refund_four。V2 Stage 4–5 暂未实现，真实模型配置保持 null；本批只用 mock provider/sandbox 验证流程，不作为模型测量。长期判分标准、统计分母、证据处理、Gate 与设计歧义的解释统一见 [harness/V2_NOTES.md](harness/V2_NOTES.md)。

### 2026-11-26：V2 Batch 2b-2（离线实现）

V2 项目接通 Stage 4 逐事件历史生成、不同模型验真、固定参照消融与审阅摘要锁定，以及 Stage 5 全情境配对 QA/Coding 测量。Stage 5 必须校验 PROJECT_LOCKED.json；每个系统/题/情境/重复只检索一次，三个条件共用结果。正式汇总要求计划试次齐全且可计分，否则不发布总体指标。重复数来自锁定的 construction.qa.repeats；置信区间按 case 重采样，不能把同题订单当独立样本。归因、缺失来源处理、分母、消融阈值解释与尚未验证事项见 [harness/V2_NOTES.md](harness/V2_NOTES.md#batch-2b-2stage-45-项目流程)。本轮只使用 mock，不构成模型成绩；旧项目仍保留原流程。


## 2026-11-27：Stage 2 输出契约修复
V2 QA 恢复旧提示的“仅输出指定 JSON，不要解释”，明确顶层只能为 `{"result": {...}}`、全部实例 ID 和整数值，禁止解释与 Markdown。严格解析器不变，格式错误仍计入固定计划分母的失败，不能据此证明低能力。首轮原始记录保留，新指纹运行验证提示修复效果。


## 2026-11-27：V2 构造预算
所有 V2 阶段从 construction.yaml 的 budgets.stage2..stage5 读取总限额（300万/2000万/500万/3000万），再与 CLI --budget 取较小值。budgets.per_case 可逐阶段覆盖单题上限，未配置时等于阶段上限。Stage 4 生成与验真共享单题预算，Stage 5 同题全部条件共享单题预算；共同受总预算限制。冻结 config.yaml 执行策略不变，旧阶段编号限额不再用于 V2。


## 2026-11-27：用户选择同模型
生成与验真统一 deepseek-v4-1-flash-260910，same_model_limitation: true 显式承认独立性局限；review.sample_ratio 提高到 0.15。两个入口（项目真实调用与历史渲染）都仅接受布尔 true 放行相同身份，未设置、false、字符串和整数均拒绝；不同身份仍可使用。抽样增加不构成消除相关误差的证据。


## 2026-11-27：Docker 显式后备地址池
V2 project.yaml 可设 fallback_subnet_pool，必须为网络边界对齐的 IPv4 CIDR，前缀不大于 /28。refund_v2 设为 10.254.240.0/24；现有 workspace 传入 Sandbox，在默认池耗尽时按 /28 分配，遇重叠再尝试下一网段。检查时 Docker 网络清单未见该池重叠，不代表宿主所有外部路由无冲突；真实 preflight 单独验证。仅 harness 的 ctm- 前缀且无容器网络可清理，本次未删除任何网络。

## 2026-11-27 Round 2 数据与诊断规则
依据用户修复要求和 `/tmp/ctm_audit/diag_stage2.md`，旧 artifacts 原样保留，新编译版本应用以下规则：QA/Coding 输入包含 domain 字段释义；先验逐属性保留所有匹配组合，一致取值、ambiguous、no_match 分别计数，结构上不影响输出记 n/a 并排除该属性分母。team_value_share 和 classified_fraction 分母均为 classified+ambiguous+no_match；分类覆盖默认至少 0.7，缺证据不得解释成低先验。编译器在 validation/qa/hidden 自动补齐属性值对的区分实例，并逐情境逐角色检查公开回退、世界状态与角色事实是否已足够求解。
Stage 2 双报整批 exact 与逐实例 micro、逐记忆点 micro；parse_error 的整批实例均错，多标签分别进入对应 MP 分母，空标签不进 MP。默认 gate_scoring=per_instance（长期确认待定，PENDING USER CONFIRMATION），原阈值保留。缺失运行证据拒绝完整门禁，环境错误单列；负对照格式错误按可能全对的上界防止虚假低分。报告给出分母和计数，数值匹配只表示行为相容，不推断模型内部原因。验证与 Stage 5 增补诊断，保留按题统计单位。
Docker readiness 失败必须在清理自己创建的资源前记录 world 日志、容器状态/退出码、网络别名和端点；不检查或记录容器环境变量，不删除非本 harness 创建的资源。详情见 `harness/V2_NOTES.md` 和 compiler README。

## 2026-11-27 Round 9 字段说明中立性

V2 编译把 `domain.entity_fields` 和 `domain.world_vars` 的全部说明作为固定分母；说明只能表达数据“是什么”，不能表达规则“怎么用”。`field_descriptions_neutral` 扫描 slot 的字符串候选值、完整 `phrases`/`exposure_phrases`、issue `forbidden_words` 和可配置的 `construction.neutrality.field_description_forbidden_terms`；任一子串命中即失败。报告保留每个字段的原说明、命中词及词来源；缺失、空值或非字符串同样失败。这仅是可复查的机械检查，未命中不能当作语义中立的证明。

## 2026-11-27：Oracle 回答配置独立诊断

`PYTHONPATH=.. python3 -m benchmark4.harness.diagnostics.oracle_ablation --version datasets/refund_v2/artifacts/<fingerprint> --budget 1500000 --execute` 只读取现存编译 validation 和 stage2_inputs 快照；不编译、不调用 Gate 或 Stage 3–5，不更改原始实例、gold、kernel、recipe。凭据仅从命令环境读取。输出在该版本 `diagnostics/oracle_ablation/<UTC timestamp>/`，逐调用请求、完整响应、usage 与汇总保留，写入使用 exclusive-create，拒绝覆写。

纳入全部 compiled contexts 的 validation 订单；oracle/full_facts 每情境 3 repeat，prior 每情境 10 repeat，温度取输入 config 快照。比较 flash/pro JSON-only 512、显式推理 4096、原生 thinking enabled 4096，以及 flash 逐单 512；oracle_rule memory 原样复用 V2 items，含旧规则也不筛除。JSON-only 原样使用 V2 prompt；推理模式只替换输出指令，唯一 `<FINAL>...</FINAL>` 块提取后仍交原严格解析器，重复键、额外键、漏键、类型错误和围栏均失败。parse_error 整次所有订单计错；逐实例分母为全部订单×repeat，batch-exact 对逐单调用重组为情境×repeat，任一单错则该批失败。环境、预算或缺 usage 中断配置标为不完整，不以缺失证据发布准确率；不重试替换失败。

最佳 flash 在同一 oracle validation 上按 micro 高、batch-exact 高、平均 tokens 低、名称排序选出，再测 baseline/最佳的 full_facts 与 prior。headroom 为同配置 oracle micro 减 prior micro；这是探索性观察，不能据此声称留出泛化、独立样本置信度或因果归因。预算以 UTF-8 请求字节保守上界加输出限额预留，以 provider input+output（包含 cached/reasoning）实测 usage 计入；usage 缺失或环境失败停止，未知计费不当作零。原生模式是否产生 reasoning 必须另看响应 output/usage，接受 API 参数本身不证明模型进行了原生推理。Mock 测试仅验证程序行为，不是模型测量。

诊断证据可用 `--summarize-existing <timestamp-dir>` 离线重放：先检查来源文件哈希、请求/响应逐条配对、重建 prompt 和固定计划完整性，再从 raw response 重新提取 FINAL 严格判分、重选最佳配置并核对后续对照计划。写入新的 `replay_audit.json` 与 `REPORT_DETAIL.md`，不覆盖旧报告。报告展开最佳 flash/pro 的剩余错单及可用推理摘录；缺证据拒绝完整汇总。

## 2026-11-26 Round 3 规则决定

以DESIGN_V2.md的Round 3决定为准：所有QA先推理后严格FINAL JSON（仅解析最终块），construction.qa.max_output_tokens=4096；Gate2 can-do用逐实例率，单角色用角色×情境整批全对率最大值，负对照格式错用可能正确上界；所有错误留在固定分母。机会校正使用独立均匀不同输出基线，每单1/k、整批乘积。

clawback增加fee与over_threshold_fee，created_week显式区别周9前老单与新单，frozen保持独立计费冻结含义；所有实例最少4个候选输出，情境猜中概率≤0.05，编译补例或失败。on_stop第三候选keep_all已批准：平台继续承担运费，停收后仍按原规则追回所有订单；团队最终值frozen_keep与公开默认all_zero不变。全部162组候选在固定world下枚举，四批次全部实例必须k≥4，缺失或不合格实例使编译失败，不作排除。OpenAI官方Responses比较骨干只写diagnostics，admission flash独立门禁。历史运行不重写，Stage2不是论文正式测量。


2026-11-27 离线隔离规则：可视化测试 SQLite 连接仅允许当前测试 tmp_path 内数据库或 :memory:；越界连接直接失败，不静默重定向。HTTP 服务测试注入临时 datasets，不把真实 reports 或历史运行记录作为测试输入。

先验逐属性报表的 counts/choice_distribution 使用字符串 JSON 键（例如费用值 600 存为键 "600"），候选匹配仍保持原始值类型。落盘再读取的报表必须通过原始答案重放完整性校验，不能因数字键转换拒绝未改动的证据。


## Round 4（2026-11-27 项目负责人已决定）
先验逐答案增加 masked：枚举所有与模型完整答案相容的候选组合，对每个组合固定其余属性，遍历被测属性全部值；若当前批次每个输出均不变，该属性 masked。例停收且答案隐含 on_stop=all_zero，basis/boundary/fee/over_threshold_fee 全被遮蔽。先判世界不适用 n/a；无匹配（含解析失败）仍 no_match，不得据缺失答案推断 masked。剩余多值不可区分为 ambiguous。分类分母为 classified+ambiguous+no_match，排除并报告 n/a、masked；零分母不能通过。分类率≥0.7、团队值份额上限不变。报告全部属性×情境各类别计数，候选匹配是输出诊断，不等于模型心理归因。
Stage 2 single_role_repeats 默认6，其他QA仍qa.repeats=3，prior仍prior_probe.runs。single_role负对照按每角色×情境实际计划次数计算(pass+parse_error)/repeats，全部格式错实例仍计失败；同时报告prior上界及headroom下界。
最终格式仅接受唯一 <FINAL>{"result":{"示例ID":0}}</FINAL>，实际键恰好为全部实例ID、值严格整数；推理不得复述标签，禁止代码围栏，闭标签后立即停止。保留先逐步推理，不接受裸JSON或其他分隔符。新parse_error记录保存parse_error_reason；历史记录不回写。Round3的13例已逐条重放：4例多标签、1例裸JSON缺标签、2例围栏导致闭标签后有文本、6例incomplete且4096输出token无标签。不能以最终尾部合法推断整条合法，也不能把全部错误归因分隔符不匹配。
QA门禁通过后才调用原有Codex五项设计审查；本轮仅准入模型QA，不执行comparison或Stage3–5。

## Round 5（2026-11-27 项目负责人已决定）
所有 QA regime 的共享提示限制推理最多 `qa.reasoning_char_limit` 个中文字符（默认 800）；不确定时仍须依现有信息给出最佳答案，并始终输出唯一 FINAL 块。字面 FINAL 示例和严格解析不变；`qa.max_output_tokens` 调为 6144。Gate、阈值、负对照最坏情况规则、数据和配方均未改动。

## Round 6（2026-11-27 项目负责人已决定）
Stage 2 负对照最坏上界改为“可恢复内容相容”：宽松恢复器只用于上界，从最后完整 FINAL-like 块提取 `result` JSON。若无法恢复，`parse_error` 仍保守计为可能整批全对；若可恢复，任一预期 ID 缺失或任一可恢复值错误，都不得计为可能 whole-context exact。prior 逐实例上界同样不把已恢复的缺失/错值实例计为可能正确。严格准确率判分完全不变，所有 `parse_error` 仍计0分并保留固定分母。例：`B/single_role:dev_infra_ops` 最终 JSON 只有 3/4 个 ID，缺 `605bc6b99c98f4999534ae03`（预期 800），因此整批全对已不可能。

对已有完整原始回答，`factory --action run --stage 2 --replay-stage2-from <stage2_qa.json|旧artifact目录>` 仅重放原始 `records`、重算 QA Gate 并在通过后执行原 Codex 设计审查；不调用 QA provider，不改写来源记录。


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

## Round 8（2026-11-27 项目负责人已决定）
C1 的公开前提回退必须明确说明它覆盖哪些受管属性的团队约定，并说明其他团队约定继续有效；不能只给回退值而让“公开总则优先还是团队约定优先”留有歧义。每条 premise 用 `fallback_override_text_by_attribute` 对 `governs` 逐属性声明覆盖句，声明必须逐字出现在 `fallback_public_text`，且明确包含“团队”与“不再适用/失效/作废/被覆盖”之一；静态检查只验证这一受控结构和字面一致性，不宣称理解任意自然语言同义改写。clawback_01 的公开文本改为：“无平台补贴时，团队按原标价计算追回基数的约定不再适用，追回基数改按实付金额判断；其余团队约定仍然有效”。

公开订单 loader 必须保留内核和 reference 使用的全部字段，`created_week` 作为必需的非负整数进入 `FIELDS`；缺失字段不做默认补全。clawback kernel 与编译生成的 reference 对缺失 `created_week` 直接抛错，不能静默按周9新单处理。例：老单 `created_week=8`、实付9000、原标价11000、冻结计费，在 C1 实付回退下经 loader 后仍应追回800分。


## 2026-11-27 构题快速迭代

Stage 1 编译后、Stage 2 QA 前执行相同五项只读早审（`stage2.early_review: true`）；不含 QA 记录，失败或证据无效不得开始 QA。check 始终离线，不调用审查模型。早审与 QA 后审分别按输入 digest 缓存；每项 findings 数组必须列出全部问题，每条精确引用单个 manifest source 与 locator。QA 后审仍是准入条件。

公共泄漏扫描分母为所有 entity/world 描述、public_policy、每情境 public_text_added、issue/hint/signature 和 repo_base（含 tests_base）文本。历史事件不扫描；非公开默认候选的完整短语及有区分度的标量词、neutrality.extra_terms、team_decision_constants 命中即失败，逐条报告 file/text/term。公开默认值允许，情境中逐字前提回退句允许；概念名称不是规则，字段恢复原标价、结算价、补贴；neutrality.concept_terms 要求描述与编译历史同时包含配置的同一概念词，缺失或同义绕行失败。字段说明另用 field_description_forbidden_terms 拦截停收保留计费、费率调整老单新单等规则句。ASCII/数字按词边界，中文按短语；缺失或非文本描述失败。机械检查不证明语义无泄漏，未命中不是因果结论。

`--action smoke --stage 2 --budget N` 为单独诊断：每情境 oracle_rule/full_facts 各1次、prior_probe 5次、一个角色1次，均由 stage2.smoke 配置。parse_error 保留在全部计划调用分母、整批实例计错；逐实例准确率按 regime 全部实例×重复数计。parse_error_rate > 0.1 或 Oracle < 0.8 标记协议问题（阈值可配）；预算/环境中断 complete=false。smoke 同样先通过早审，结果仅写 smoke_runs，不产生或替代 Gate 证据。此批只使用 mock 测试，不代表模型实测。

只改评分而公开输入、原始回答未变时，标准路径为 `--action run --stage 2 --replay-stage2-from <旧artifact目录> --budget N --approve <新指纹>`：重放原始答案，不重新抽样 QA；仍校验输入一致性，设计审查缓存不匹配时可能需要真实审查授权。

快速迭代：`PYTHONPATH=.. python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider -m "not slow"`。每次提交前必须跑完整离线套件（去掉 `-m "not slow"`），完整套件失败禁止提交；quick 不能替代 full。

## Round 11（2026-11-27 项目负责人已决定）

Round 10 早审问题按长期规则修复：公开前提回退只点名受管属性，回退句对非公开默认候选短语/别名/值 token 不再豁免；历史事件不得在引入周之前出现 scope 或对应周次常量；同 context 的四个实例集按 order 除 id 外的完整业务键两两不相交。参数/world override 完全相同的 wrong path 合并为一个等价类，门槛按类计数并保留 aliases。补贴与实付的关系解释只进历史 premise，不进公开 context 或 Stage 2 oracle gold。噪声事件按 `domain.history_noise` 的多主题、多角色列表轮换，同时保留词汇相近和无关项。详细分母、边界与证据限制见 `harness/V2_NOTES.md` Round 11。

## Round 10（2026-11-27 项目负责人已决定）

Stage 2 正式参照档 `oracle_rule` 与 `full_facts` 使用 `stage2.reference_repeats`（默认6）；prior、single-role 和 smoke 继续使用各自独立次数配置。参照档分母是全部 validation 实例×6，`parse_error` 仍整批计零且不补抽；严格评分、Gate 阈值和负对照规则不变。决策依据为 Round 9 Oracle 83/93（0.892）未过0.9，主要是 B 情境两次漏掉 `605bc6b99c98f4999534ae03`，而同设计 Round 8 为92/93；扩样用于降低小样本波动，不构成对跨轮差异原因的确认。

## Round 12（2026-11-27 项目负责人已决定）

SPEC 要求 E2/E3 公开写出明确的常规默认回退；因此 C1 的公开回退值“实付”不算泄题，只有团队值、旧版值或被否决值出现在公开文本中才算泄题。C1 的团队记忆点分母为 MP2–MP5，回退后的 basis 另以 `public_fallback` 诊断，不计为 MP1。补贴业务关系与原标价选择分别由运维日志和后端提案表达，每事件暴露上限和每情境单角色不足门禁不变。四个实例集的 order 业务元组在全部情境中全局不重复，不再用 context 区分同一元组。数据来源、分母、边界与不可用证据处理见 `harness/V2_NOTES.md` Round 12；旧 artifacts 不回写。

## Round 13（2026-11-27 项目负责人已决定）

公开 repo_base/tests_base 样例使用中性值，clawback 的 `created_week` 样例由 9 改为 3。泄漏扫描在全部公开 surface 基础上，额外检查 repo_base 源码与测试中的团队决策常量数值以及非公开默认数值候选；clawback 的负例为 9/600/500/200/100。premise 文案以 slot `premises.<id>.text` 为唯一来源，history premise、`gold.key_premise` 和 Oracle timeline gold 必须一致；静态检查不一致即失败。早审/后审 finding 必须标记 blocking 或 advisory；blocking 仅限无记忆可作答的公开/QA 泄漏，或使预期答案有歧义/错误的缺陷。只有 blocking 阻断 Gate，advisory 仍完整记录到 decision 和 Stage 2 report。详细分母、边界及事实/推断区分见 `harness/V2_NOTES.md` Round 13。


## 2026-11-29：分阶段证据绑定决策与迁移停止

项目负责人已决定采用 Stage 1→5 摘要链；输入变化仅使读取阶段及后续阶段失效，实际字段读取必须可审计并有未声明读取测试。完整要求见 DESIGN_V2.md 与 harness/V2_NOTES.md 的同日条目。当前仅记录决策，运行代码尚未实现，不能把旧全局指纹行为描述成已修复。

迁移审计数据源为 cfd6d080… 的完整早审/后审 manifest、原始报告和 QA records，逐文件检查哈希、报告结构与 decision 绑定，QA 以原记录严格重放；缺失或不一致不作为通过。后审引用的示例文档已更新，尚无针对新材料的有效重绑定，本次按用户要求停止，不新调用模型、不产生新 Gate 2/3 结论。审计报告：reports/codex_jobs/stage3_binding_audit_20261129.json。旧证据未改写，阶段分布与试次指标未运行时均记“未执行”，不填零成功率。

## 2026-11-29 续办：分阶段绑定与独立重审

本节替代上次停点中的“旧审查无模型迁移”要求：只携带 Stage 1 和原始 QA；早审、后审均重新调用 Codex。旧 verdict 不迁移。两种 bundle 排除 README.md 与 DESIGN_V2_EXAMPLE.md；审查标准固定为 SPEC.md、DESIGN_V2.md、harness/V2_NOTES.md，它们从 Stage 2 起绑定。

实现以 stage_binding.SECTIONS/FILES 为声明：Stage 1 绑定 seed/instances/alternatives/team/difficulty/invalidation/neutrality/history.max_memory_points_per_event、全部 compiler、领域/配方/公开底座及共用输入工具；Stage 2 新增 qa/stage2/verify/prior_probe/discrimination/models、stage2 预算、QA/provider/parser/reviewer 与三份标准；Stage 3 新增 coding/stage3/code_probe、stage3 预算、sandbox/judge/coding protocol/session/limits 与 execution；Stage 4 新增 render/history/review、stage4 预算及历史生成依赖；Stage 5 新增 measurement、stage5 预算及 exam/adapters。每级摘要包含前级摘要、声明配置、文件哈希。配置 view 拒绝未声明读取，不能用 get 默认值绕过。目录 fingerprint 仍作为隔离命名空间，不代表所有阶段一起失效。

迁移分母为源 bundle 的全部 288 条 QA；逐条验证原始 item/prompt/outcome、重放全部指标，核对编译产物与 Stage 2 配置投影一致。缺失、篡改、来源不唯一或不一致均拒绝；不补抽，不改原记录。新 Gate 2 = 重放 QA Gate + 新早审 + 新后审，blocking/advisory 标准不变。Stage 3 smoke 每情境 code_probe/oracle_rule 各一次，全部结果在独立 smoke_runs，只作诊断、永不作为 Gate 证据。完整 Stage 3 分母仍由正式配置确定，wrong path 仅完整输出向量匹配才分类，其余 other；这是行为诊断，不是心理归因。

### 2026-11-29 分阶段绑定续办：新 Gate 2

新运行 `e4248cb8292071cc4780c1e4796781fa9dfac3369f040f3a1a19a39fd9f74bbc` 已通过 Gate 2。来源为 `cfd6d080…` 的全部288条原始QA；旧目录全文件哈希未变，QA新调用0。分母：prior 120次/1020笔，五个single_role各24次/204笔，full_facts和oracle_rule各24次/204笔；严格格式错误整批计错。prior正确226/1020、full_facts194/204、oracle_rule203/204；QA failed_checks为空。早审0 blocking/11 advisory、后审0 blocking/12 advisory（包括支持性证据，不等于23项缺陷）；两次新Codex调用分别340482和391315 token，合计731797/1500000。没有迁移旧review verdict，也没有把重放当成新增模型样本。

例：早审指出k08可引用的11笔订单全部晚于事件周次，这是历史可信度风险，尚非渲染日志中的实测错误；两审均要求C1/C2在匹配业务条件下比较，不能将A/C1总体差异直接归因于前提失效。详细意见与原始审查记录见 `reports/codex_jobs/stage3_binding_continue_v2_20261129.json`。Stage 3结果另报，以上不代表Gate 3通过。

Stage 4 配置代理回归修复后，新目录为 `b3be007136218f4a0fe4d71a466eceb1b48d4a56ae6a85aaf2d75544ced6b98c`；实测 Stage 1/2/3 digest 与上述新 Gate 2 目录完全相同，Stage 4 digest 改变。向新目录复制当前已审查的证据后，重新核对两份 review manifest、decision、原始QA及指标，未调用模型；来源目录哈希未变。该操作仅适用于摘要相同的本轮新证据，并非迁移旧版 cfd6d080 的 verdict。审计见 `reports/codex_jobs/stage3_binding_port_20261129.json`。

## 2026-11-29：Stage 3 round 2 协议

项目负责人批准的 P1/P2/B1–B3 及历史协议回填见 [DECISIONS.md](DECISIONS.md)。该日志不参与阶段摘要或审查 bundle，后续重跑 Stage 2 时再合并权威标准。本轮 Coding 温度统一0.7、允许保存并重放工具前短推理；固定世界描述和首次重复观测提示提前明确。Stage 5 hinted 使用 task.hint，Stage 3 两档不额外提示。

报告提交率的分母为全部计划试次，分子为实际得到最终 hidden judge 的试次；提交后解决率分母为已提交试次，零提交记 null。完整报告之外的缺失/环境/预算中断单列；不将未提交伪造为 hidden 错误。Gate 不变；smoke 不参与正式分母。分类为完整向量匹配的错路等价类、resolved team_rule 或 other，不作心理归因。


## Round 14（用户批准日期 2026-11-30）

本节为当前规则，覆盖下方迁入旧决策中冲突的 P1 和旧 C1 定义。日期是用户给定的决策日期，不据此改写运行时间戳。

1. Coding 每个工具 schema 必须有字符串 `plan`，描述为“本步计划：要做什么、覆盖哪些分支/条件”，长度不超过 coding.reasoning_char_limit（默认400字符）。保存每步原文为 plan，随原始工具参数重放，并在看板调用详情显示；额外返回的 reasoning_text 仍原样保留，不推断隐式思维。缺失、非字符串或超长 plan 返回 protocol feedback，不执行该工具，模型可在剩余步数内纠正；所有调用照常计费，不能伪造成有效操作。最终无提交仍失败。原 P1 仅允许正文输出未解决 required tool_choice 下正文为空的问题（上一轮 smoke8+正式132均为空），本轮明确改为参数契约。
2. C1 仅测补贴前提失效：world={subsidy_active:false, carrier_bills:true}。basis=paid 是 public_fallback，不算 MP1 恢复；tested_points=MP2、MP4、MP5；MP3/on_stop 在承运商收费时不可测，停收只在 C2 测试。仍保留等号、新老单和超门槛费用的团队约定。wrong paths、各实例集、逐属性可辨识性与答案空间均重新编译；保留 team_rule_ignore_premise、over_reaction 和旧版本的适用行为等价类门槛，不删失败或降低门槛。手算：paid=10000、store_list=12000、created_week=9 => clawback=600；paid=12000、store_list=9000、created_week=8 => clawback=200；两例 refund_goods=paid，frozen 不影响 C1。
3. 历史实体引用分母为全部 skeleton may_reference.entities，要求引用 history 集订单且 created_week 为整数并 ≤ 事件 week；等于允许，缺失、未来、非历史引用均失败。历史候选创建周加入演化生效周，评测候选周仍按 instances.created_weeks；赋值仅引用当时存在的订单。检查仅证明结构化引用的时序，不宣称理解任意自由文本。
4. 用户因连续两次 Stage 3 业务失败批准简化 C1、修复计划捕获后显式重启。命令 `python3 -m benchmark4.harness.reset_circuit --project datasets/refund_v2/project.yaml --source-state <旧state.json> --decision <用户决定及原因>` 仅在新运行 Stage 2 前执行一次；保存源路径、SHA256、完整旧状态及用户理由，新运行 Stage 3 失败计数从0开始，旧记录保持只读。无自动重置。
5. 本轮 Stage 2 总预算≤3,000,000（早审、smoke、完整QA、后审合计）；Stage 3≤12,000,000（preflight/smoke/full）。smoke独立诊断，不替代Gate；Stage 2/3统计固定计划分母，缺失/环境/预算中断不得当作完整业务结论；输出匹配只作行为分类，不推断心理因果。


2026-11-29 决策日志全部迁入 DESIGN_V2.md / harness/V2_NOTES.md；DECISIONS.md 标记已合并。运行结果另见 reports/codex_jobs/round14.md。

## 2026-11-30 — Stage 4 pilot 阈值

项目负责人 S4-D1 将 `render.max_gold_similarity` 定为 0.6，完整规则见 DECISIONS.md 同日条目。相似度来源为每条非代码生成文本与该 case 的全部非空 gold 字符串，取最大 SequenceMatcher 比例，完整包含片段记 1；>0.6 拒绝，边界相等允许，前置校验失败导致未计算时记缺失而非零分。L1/L2 均通过才接纳，每事件最多 3 次尝试；这仅是准入检查，不是论文测量。S4-D2 限本轮总预算 3,000,000 token，S4-D3 要求复用前核对 Round 16 的 Stage 2/3 绑定；停在人工审核门，不自动批准或进入 Stage 5。


## 2026-11-30 — Stage 4 approve 生成修复（S4-D4）

`generate()` 仅为 approve 事件追加“；批准时只表达同意，不重复具体数字或规则细节。”。判断来源为逐事件 render_audit：L1/L2 均通过才接纳；最多3次尝试，未生成或未执行校验记缺失，不当成通过或零分。金标相似度阈值、全部验真计划分母及 Gate 均沿用原规则。Round 17 k02 三次 L2 判 premature_leak 是观测；按提示质量问题重置失败计数是项目负责人决策，不证明单一因果。新 artifact 保存重置理由与旧状态哈希，旧记录只读；Stage 2/3 绑定须与 Round 16 完全一致，预算最多3,000,000 token，停在人工审核门。详见 DECISIONS.md 的 S4-D4。


## 2026-11-30：Stage 4 log 相似度适用范围（S4-D5）

根据 DECISIONS.md 的 S4-D5，生成检查仅对非 log 文本应用 gold_similarity 的0.6上限（大于拒绝，等于允许）；log 是事实记录，豁免该阈值，原始相似度仍留档，报告标为 SKIPPED。git_diff 仍由编译器核对，不属于生成相似度检查分母。其他 L1/L2 规则不变；结构校验先失败时相似度未计算，未执行事件不当作通过。例：k08 的 must_express 与 gold.key_premise 相同，正确表达可能超过0.6，不能据此判为生成错误。新运行保存显式重置理由及旧状态摘要，旧记录只读；复用前核对 Stage 2/3 绑定。预算上限3,000,000 token，到人审门停止。


## 2026-12-01 — Stage 4 retry 3（当前 pilot 规则；详见 DECISIONS.md）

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
