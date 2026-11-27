# 本次验证记录

仅运行指定目录测试：`21 passed in 0.67s`。全部 fixture 为临时目录，不是模型实测。

真实仓库回环 curl 摘要（输出截断/字段投影）：

```text
v2board http://127.0.0.1:8765
curl http://127.0.0.1:8765/api/overview => 24479 bytes
{"version_count": 13, "first_version": "f095c7f55aced2c30404923da5d239d42813902d9dc0b0599a828f8954d4d0d4", "stages": ["passed", "pending", "pending", "pending", "pending"]}
curl http://127.0.0.1:8765/api/call?project=refund_v2&version=9e5d5c37563480441065480a698df5454183feb26e4fadaa954e7af4dc0b5efc&case=clawback_01&id=0 => 9154 bytes
{"id": "0", "parse_reason": null, "first_order": {"id": "e341bec66e779348fa9dc3a6", "fields": {"paid_cents": 11000, "store_list_cents": 10000, "settled_cents": 11000, "frozen": false, "created_week": 9, "id": "e341bec66e779348fa9dc3a6"}, "expected": 600, "answer": 0, "correct": false, "memory_points": ["MP1", "MP2", "MP4"]}}
Server stopped (SIGTERM), child process reaped.
```

发现分母：仅包含存在 stage1_compile 目录的 V2 版本，共 13 个；按最近 JSON/目录 mtime 排序。逐单比较以该调用 item.expected 为依据，完整 FINAL 严格解析后按类型和值比较；points 为同版本编译标签，不作错误原因归因。浏览器交互未做自动化验收。
