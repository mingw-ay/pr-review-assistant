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

## 离线安全门禁

运行 `make demo-security` 查看 9 个门禁场景和 AI 脱敏结果。演示逐项校验预期退出码，全部符合预期时成功退出。无需 Gitleaks、联网或其他扫描工具。

单次门禁使用 `python3 -m security`，从标准输入读取一个 JSON 对象。下面的例子应返回 1。

```sh
echo '{"diff":"","base":{"demo-lib":"1.0"},"head":{"demo-lib":"2.0"}}' | python3 -m security
```

- `diff` 为 Git 统一差异文本。门禁检查新增行，示例文件与测试目录照常检查。仅豁免明确占位符和指定路径中登记的完整测试值。
- `base` 和 `head` 分别是基线和 PR 的依赖快照，每个包对应一个确切版本字符串。按规范化包名和漏洞 ID 比较，仅阻断新增 High 或 Critical。版本变化仍命中同一漏洞时放行。
- 退出码 0 表示通过，1 表示命中规则，2 表示检查无法完成。门禁报告首个阻断原因。
- AI 请求前扫描整个 diff，包括删除行和上下文。对识别出的值全局替换并检查残留，即使门禁豁免的测试凭证也会脱敏。扫描失败时保留原文并跳过模型请求。

本地规则仅覆盖部分凭证前缀和敏感字段赋值，无法保证识别所有秘密。依赖检查仅使用 `fixtures/security/advisories.json` 中虚构的精确版本样本，不解析锁文件、不查询在线漏洞库。两者仅用于演示。

后续可向 `gate` 和 `review` 传入同一 `scanner` 适配器。它接收完整 diff，返回匹配原值的集合或列表，无匹配时返回空集合，工具异常时抛出异常。CI 应使用可信版本的规则和扫描代码。

## 手动验证真实模型

仅 `make demo-live` 发起真实请求，可能产生费用。使用 macOS 的 zsh 运行以下命令，在提示时粘贴密钥。子 shell 退出后不保留本次设置。

```zsh
(
  export OPENAI_BASE_URL=https://api.deepseek.com
  export OPENAI_MODEL=deepseek-flash
  read -rs 'OPENAI_API_KEY?DeepSeek API key: ' || exit 1
  echo
  export OPENAI_API_KEY
  make demo-live
)
```

已设置上述三个环境变量时直接运行 `make demo-live`。它仅对 `fixtures/orders.diff` 进行一次审查，不读取当前 Git 变更。输出包含 PR 描述与审查评论，真实结果可能因模型而异。

接口使用 Python 标准库，通过 HTTPS 向基础地址追加 `/chat/completions`，要求模型支持 JSON Object 模式。基础地址可包含 `/v1`，请仅使用可信服务。网络操作超时为 60 秒，不自动重试。失败时保留原文并显示提示，请根据输出判断是否成功。默认演示与测试始终离线。
