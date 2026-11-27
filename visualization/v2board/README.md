# v2board：本地只读 V2 看板

从仓库根目录启动（stdlib，无安装依赖）：

```sh
PYTHONPATH=.. python3 -B -m benchmark4.visualization.v2board --port 8765 --repo "$PWD"
```

打开 http://127.0.0.1:8765 ，Ctrl-C 停止。始终绑定 IPv4 回环地址，无远程绑定选项，无动作接口。`-B` 避免包导入产生工作范围外的 pycache。默认 repo 为包所在仓库。服务不导入 harness、不调用模型、不访问外网、不加载环境变量或 `.env`，不写数据、日志或磁盘缓存。

## 视图与来源

- 概览：发现 `datasets/*/artifacts/<version>/stage1_compile/`，排除旧布局。按版本内 JSON/目录最新 mtime 降序（是最近活动顺序，不声称为创建顺序）；切换版本及 case，显示五阶段、state 当前阶段、报告 Gate failed_checks、已记录 token 与预算。预算优先报告值，其次 `stage2_inputs/<case>/config.json` 冻结配置；后者未必包含 CLI 更小上限，不假称实际剩余额度。
- Stage 1：`stage1_report.json` 的 compile/neutrality 检查，或编译 static_check；答案空间表；instances 按 set/context 计数。
- Stage 2：`cases/<case>/stage2_qa.json` 的 regime × context/repeat 网格、报告指标、Gate、逐属性先验分类。冻结 config + 编译 contexts/skeleton 可用时补计划缺失单元格；配置缺失时只展示已观测坐标，其他空格不能区分未计划与缺失。单元格颜色引用已记录 outcome，不重新验证整个 Gate。原始文件及 diagnostics 可点开查看。
- 调用：点击单元格，按 records 数组索引获取完整原始记录；prompt 是记录的实际请求，item 是判题侧结构（含 expected，不能误认为 expected 已发送给模型）。没有保存的 system 明示 missing。显示原始推理与 FINAL、记录及本地解析原因、parsed/expected、逐单字段和差异。索引仅对当前文件有效；追加不会改变既有索引，重写后需刷新详情。
- Codex 五项审查：所有 `stage2_reviews/*/attempt/report.json` 按 mtime 展示，检查 necessity/rule_sources/roles/change/independence 的 status、finding/quotes 和 source/locator。它们是审查原文，不是证据有效性认证；审查写 pass 仍可能被流水线拒绝。
- Stage 3–5：完整版本产物清单（文件名、大小、mtime），JSON 点击展开；暂未给不同阶段定制业务视图。
- Codex 任务：读取 `reports/codex_jobs/*.log` 前 4 KB 获取 `model:` 或 `-m`；最多读取尾部 32 KB，展示末 20 条非空有效行。最后非空行严格匹配 `exit=N` 才判 finished（仅日志事实，不探测进程）。相邻 `.md` 点击后作为纯文本展示。

## 判断标准与边界

状态为展示推导，不会批准或推进流水线。当前阶段明确 running/failed/evidence_insufficient 优先；NEEDS_HUMAN、预算/环境停止归 evidence_insufficient；awaiting_review 为 gate。报告 complete=false 为证据不足，gate.passed 或 passed 决定失败/通过；当前 state.gate=true 且报告通过显示 gate。无证据为 pending，文件可用性另标 missing；不因进入后续阶段而自动补全前面的通过状态。state 和报告可能来自不同尝试，保留原始 state/error 供核对。

指标来源为产物 metrics/per_context_metrics，不在浏览器重新计算：逐实例分母为计划实例 × repeats，整批分母为计划 context × repeats；格式错误全部实例计失败，环境/预算中断不能当成模型业务失败。先验分类原样展示报告的 denominator_rule，当前规则排除 n/a 和 masked，保留 classified/ambiguous/no_match。不存在的指标显示 missing，不能以 0 填补。历史版本可能采用旧规则，以该文件记录为准；这些展示不构成 Stage 5 论文测量。

调用 diff 使用独立 stdlib 严格解析：唯一 FINAL、禁止围栏/尾部内容、JSON 顶层仅 result、键恰好覆盖 expected、拒绝重复键及非整数（包括 bool/float）。任一格式错误则整次各订单 correct=false；expected 缺失不推算业务答案。memory_points 来自同版本 instances 的 points，仅为编译关联标签，不做失败因果归因。不会导入正在被其他任务修改的判分代码。

停滞：过滤 Reconnecting / waiting for network / timed out（不区分大小写）；持续观察最后有效行变化，30 分钟未变为 stalled。首次启动使用日志 mtime 作为**暂定**时间，无时间戳的历史尾部不能精确还原有效进展；尾部全噪声且无历史观察时为 unknown。重复相同有效行也不能证明新进展。finished 不标 stalled。

每个 JSON 缓存键为 path + mtime_ns + size，只有改变时重读/重解析（大 QA 也如此）；同 stat 的外部覆写无法检测。轮询仅 overview/jobs，每 2 秒且页面可见时执行；详情点击或手动刷新，避免每次轮询传输原答。文件枚举仍做 stat；缓存驻内存、随浏览版本增长。并发写入造成暂时无效 JSON 显示 missing，后续 stat 变化重试。文件访问拒绝隐藏路径、路径穿越和符号链接；静态资源白名单，内容按文本渲染。

## API 与测试

GET `/api/overview`、`/api/jobs`；`/api/stage1|stage2|call?project=…&version=…&case=…`，call 另传 `id`；`/api/files`、`/api/file`（仅 JSON，另传 name）；`/api/job?job=…`。没有 POST/PUT/PATCH/DELETE 处理器。

仅运行本包测试，使用临时目录及回环服务，无模型调用：

```sh
PYTHONPATH=.. python3 -B -m pytest visualization/v2board/tests -q -p no:cacheprovider
```

规则依据：仓库 CLAUDE.md、DESIGN_V2.md 第二部分、DESIGN_V2_EXAMPLE.md §0/§8、harness/V2_NOTES.md。所有新规则说明限于本目录；未修改既有 README 或文档。
