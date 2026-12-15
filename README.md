# PR 智能助手 · 离线演示

在项目根目录使用 Python 3.9+ 和 Make 运行 `make demo`。演示只用标准库，无需 API Key 或联网。

- `clean.diff` 展示保留作者原文、生成摘要和测试建议的效果。
- `orders.diff` 展示订单归属风险。94% 的 High 提醒人工复核，55% 的命名建议被过滤。告警不会改变退出码。

MockProvider 按 diff 全文匹配 fixtures 目录中的同名 JSON。分数来自样本，仅用于排序和筛选。默认保留置信度 ≥ 80% 的发现，按严重程度、置信度降序展示前 5 条。同分保持原顺序。

首次安装测试依赖后，`make test` 可离线运行。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
make test
```
