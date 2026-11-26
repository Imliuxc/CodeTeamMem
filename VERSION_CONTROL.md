# CodeTeamMem 版本管理说明

`benchmark4/` 是 Git 仓库根目录，后续在此目录执行 Git 操作。项目说明见 `README.md`，规范见 `SPEC.md`，原外层立意文档已移入 `introduction.md`。初始提交历史保留，目录迁移单独提交。

本仓库保存框架与可视化源码、配置、配方、业务底座、隐藏测试和离线测试。首次提交是当前开发状态的代码检查点，不代表工作流质量审查已完成。

实验原始记录与生成报告保留在本地，`datasets/*/cases/`、`datasets/*/artifacts/` 和 `reports/` 不纳入代码提交；Git 提交不能替代这些证据的独立备份。

本地离线测试命令：

```sh
python3 -m pytest harness/tests visualization/tests -v
```

cleanup batch 1 已将 C01 本地产物依赖改为自足测试夹具或保留项目源码。V2 的 domains、slot、recipe、compiler 源文件纳入版本管理；编译生成的 artifacts 不纳入。历史产物与冻结哈希不改写。

现有模块使用 `benchmark4` 包名。需要运行 `python3 -m benchmark4.harness.<模块>` 时，可在仓库根目录设置 `PYTHONPATH=..`；历史文档中的外层相对路径命令应结合这一目录调整使用。

## V2 源码与测试可移植性（Batch 2b-3 / 2c）

当前源范围为 harness、visualization、docker、domains 的领域/slot/kernel/公开底座，以及 datasets/refund_v2 的 project.yaml 与 recipes。旧项目的手写 seed、recipe、materials 与 repo_base 跟踪源码退役；只对逐文件与 HEAD 比对一致的跟踪源执行 git rm，不递归删目录。未跟踪 all_code.txt 不属于提交范围。

测试必须自足：使用 refund_v2 源输入和临时编译产物，不依赖本地历史运行目录。旧专属行为可删并记录 OLD_ONLY；仍适用 V2 的不变量必须保留或移植，无 skip/xfail、无削弱断言。编译/工厂验收在 /tmp 源码副本执行，生成证据不入库。历史运行记录不能因源码退役被改写。

TSD 暂存只用指定 stage_plaintext_tsd.sh（新文件先 git add -N）；提交前检查 cached、提交后检查 HEAD 均无 TSD header。本批只在 main 本地提交，不推送、不重写历史。
