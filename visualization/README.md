# V2 状态观测台

本地只读看板：五个阶段依次是设计编译、QA 设计验证、Coding 可判性验证、团队历史生成与验真、正式测量。Stage 4 后人工确认锁定，Stage 5 是正式测量的唯一来源。Mock 只验证软件行为，所有合成结果明确标注 Mock。

## 启动与操作

从仓库根目录执行：

```sh
PYTHONPATH=.. python3 -m benchmark4.visualization.server --scan-interval 10
PYTHONPATH=.. python3 -m benchmark4.visualization.control create --demo
PYTHONPATH=.. python3 -m benchmark4.visualization.control step --run RUN_ID
PYTHONPATH=.. python3 -m benchmark4.visualization.control approve --run RUN_ID
```

默认 http://127.0.0.1:8764，只监听 loopback。`--data-dir` 指定独立 SQLite 索引和 Mock 状态目录，`--datasets-dir` 指定只读数据集根目录。正式执行使用 `harness.factory --project datasets/refund_v2/project.yaml`；看板不会调用模型、Docker 或正式审批。

每个阶段后都有 Gate，包括 Stage 5。`step` 不批准 Gate，`approve` 不执行下一阶段。Mock Stage 4 每次只发布一个骨架事件；完成并确认 Gate 后为 LOCKED，Stage 5 完成并确认后为 COMPLETE。`--fail-stage 1..5` 注入 Mock 失败；第一次失败后可 `retry`，同阶段第二次失败熔断，无清零或继续入口。

## 数据来源与判断口径

- 构造页 `/review` 仅发现 `datasets/*/artifacts/<fingerprint>/stage1_compile` 对应的 V2 项目，以及同版本 `stage5_runs/<run>`。读取编译 JSON、`cases/*/stage2_qa.json`、Stage 2/3 报告、preflight、Stage 4 verification、`public_stream.jsonl`、`sources.json`、render audit/调用和锁记录。旧项目和单题目录不再发现；已有历史记录不改写。
- `/records` 只读取 V2 `cases/*/stage2_qa.json` 原始调用。条件来自每条记录 `item.regime/context/repeat`，不会套用固定锚点或固定三情境表。Prompt、原始回答按保存文本展示；expected 是评分侧证据，不表示发送给模型。
- 每格计数分母为该 regime/context 的全部已保存记录，分子为 outcome=pass；格式错误、预算和环境错误保留，不补齐缺失调用。展示保存分数及声明分母（存在时），发现冲突显示警告，不重新判分。未记录、不完整、不可读分别展示，均不冒充通过。
- Stage 5 `result.json` 按 regime 展示 `qa_direct/coding_hinted/coding_natural` 条件、retrieval_support 和 attribution；`summary.json` 原样展示正式汇总。归因只是运行器保存的诊断标签，不是看板推断的心理因果。未覆盖、不可用来源保持 null。正式汇总的纳入、固定计划分母和 incomplete 规则见 `harness/V2_NOTES.md`。
- 公共流的 seq 与 sources 对齐，来源标签只来自保存映射。单条详情只展示此前历史；生成调用只有原文、角色、此前六条上下文唯一匹配时才关联，歧义时不猜测。未来事件不会进入 Mock 状态响应。
- Coding 差异仅展示实采 before/after 且 SHA256 可核对的写入。缺失或篡改标为证据不足，不从旧底座重建。所有文件只读，拒绝符号链接；元数据和调用字段白名单不展示凭据。

## 状态、恢复与接口

SQLite 事务保存状态和全局递增事件；同一数据目录只允许一个服务持锁。正常 WAITING_STEP 重启继续下一事件；RUNNING 中断恢复为 INTERRUPTED，必须显式 retry，从该阶段开头重来，历史事件与失败数保留。中断不当作业务失败。控制用 revision 防过期请求，并发控制返回 409，不排队。

浏览器只调用 GET；`POST /control` 仅供本机 CLI，带 Origin/Sec-Fetch-Site 的浏览器请求被拒绝。状态接口 `/api/runs`、`/api/runs/<id>`、`/api/runs/<id>/events?after=<seq>`；详情接口 `/api/review` 与 `/api/recordings`，索引变化接口 `/api/scan?after=<cursor>`。

一个后台线程扫描，默认每次扫描结束后等待 10 秒，`--scan-interval` 必须是有限正数。索引缓存元数据，未改变文件不重复读正文；JSONL 只索引换行完成的记录，追加续读，替换/缩短重建。JSON 半写时保留上次成功索引，下一次重试。页面每 500 毫秒查询共享索引；状态每秒刷新，隐藏标签暂停索引轮询，断线保留显示并提示。索引不修改来源文件。

## 测试

```sh
PYTHONPATH=.. PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest visualization/tests -q -p no:cacheprovider
```

测试只使用 /tmp 夹具和 loopback，不调用真实模型或 Docker。覆盖五阶段 Gate、Stage 4 事件恢复、每阶段两次失败熔断、白名单、来源隔离、实采写入校验、追加与半写恢复以及只读 HTTP 边界。
