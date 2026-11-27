# 本步验收记录

在真实仓库启动仅绑定 127.0.0.1:8770 的只读服务，以 curl -fsS 请求 /api/overview、/api/stage1、/api/stage2、/api/call、/api/jobs，均成功返回。以下为截断证据（运行中数据仅代表验收时刻）：

```json
{
  "总览": {
    "轮次": "第 15 轮 · 2026-11-27 16:57 · 相比上一轮改了：clawback_01/slot.json",
    "可比较的历史快照": "第 15 轮 · 2026-11-27 16:57 · 相比上一轮改了：clawback_01/slot.json",
    "最新两轮第一阶段": [
      "passed",
      "passed"
    ],
    "调用进度": {
      "done": 264,
      "planned": 264,
      "tokens": 456807,
      "budget": 3000000
    }
  },
  "第一阶段": {
    "passed": 24,
    "total": 24,
    "status": "passed"
  },
  "第二阶段": {
    "轮次": 15,
    "已记录调用": 264,
    "问答门禁": true,
    "最终门禁": false,
    "审查记录": 0
  },
  "调用详情": {
    "编号": "1",
    "解析原因": null,
    "输入区块": [
      "系统指令",
      "字段说明",
      "公开政策",
      "团队记忆或给定规则",
      "当前世界状态",
      "订单快照",
      "输出格式要求",
      "本次问题"
    ],
    "逐笔示例": {
      "id": "e341bec66e779348fa9dc3a6",
      "fields": {
        "paid_cents": 11000,
        "store_list_cents": 10000,
        "settled_cents": 11000,
        "frozen": false,
        "created_week": 9,
        "id": "e341bec66e779348fa9dc3a6"
      },
      "expected": 600,
      "answer": 0,
      "correct": false,
      "memory_points": [
        "MP1",
        "MP2",
        "MP4"
      ],
      "wrong_paths": {
        "public_default": 0,
        "previous_version_v1": 0,
        "previous_version_v2": 0,
        "previous_version_v3": 800,
        "previous_version_v4": 800,
        "previous_version_v5": 800,
        "dead_end_settled": 200,
        "dead_end_500": 500,
        "dissent_paid": 200
      },
      "closest_wrong_path": "没有团队记忆、记忆停在旧版本、记忆停在旧版本"
    }
  },
  "任务": {
    "总数": 17,
    "运行中": 5
  }
}
```

浏览器实际渲染第一阶段七个区块、第二阶段八条准确率条形图与264个调用格。静态快照保存在 snapshots/stage1.html、stage2.html、call.html，脚本已移除，样式引用本地文件；它们只是验收时刻截图式文档，不会刷新。

输入变化只比较双方都存在的冻结输入快照；第一阶段编译器未保存完整输入清单，不能把快照差异当作完整源文件变更。轮次按项目内首次编译产物时间排序，不等同于日志中的业务轮次。

最终测试：`PYTHONPATH=.. python3 -B -m pytest visualization/tests visualization/v2board/tests -q -p no:cacheprovider`，56 passed。测试在迁移目录删除前执行；随后删除 visualization/v2board/，其有用测试已迁移。未执行其他测试命令。验证服务器已停止，原 8765 服务未操作。

文件变更：重建 server.py，新增 evidence.py，重建 static 中三页及共享脚本样式；保留 store.py；更新 README.md 与测试，新增本验收记录及三份静态快照。删除 control.py、demo.py、recordings.py、review.py、review_diff.py、scan_index.py、旧 qa-result.js/.css、旧格式测试和临时 v2board 目录。
