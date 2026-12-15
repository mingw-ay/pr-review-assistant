# PR 智能助手

每次推送 PR 时，助手更新变更摘要和一条审查评论。高风险发现交给 Reviewer 判断。独立的安全门禁负责拦截密钥泄露和新增的 High / Critical 依赖漏洞。

| 演示 PR | AI Assistant | Security Gate | 合并结果 |
| --- | --- | --- | --- |
| [#1 订单查询越权](https://github.com/mingw-ay/pr-review-assistant/pull/1) | 标记 `Critical`，提醒人工复核 | 通过 | AI 告警不阻断合并 |
| [#2 非豁免假密钥](https://github.com/mingw-ay/pr-review-assistant/pull/2) | 审查脱敏后的内容 | 检出假密钥，检查失败 | Security Gate 强制阻断合并 |

**一分钟体验**　在仓库根目录运行 `make demo` 和 `make demo-security`。两条命令都只用 Python 标准库，无需 API Key、联网或扫描器二进制。

[Codex 开发会话记录](docs/codex-session.md) 记录了从讨论两条工作流的职责到实现和审查的过程。

## DeepSeek Flash 真实审查

[订单样例](fixtures/orders.diff)把当前用户范围内的查询改成全局查询。一次真实调用将越权风险标为 Critical，置信度 97%，并建议补充跨用户访问测试。下图展示当次终端输出，模型评分可能随调用变化。

![DeepSeek Flash 生成订单查询变更摘要、测试建议和越权风险提示](docs/deepseek-flash.webp)

[架构与失败处理](docs/architecture.md) · [GitHub Actions 配置](#github-actions) · [手动验证真实模型](#手动验证真实模型)

## 离线演示与测试

在项目根目录使用 Python 3.9+ 和 Make 运行 `make demo`。演示只用标准库，无需 API Key 或联网。

- `clean.diff` 展示保留作者原文、生成摘要和测试建议的效果。
- `orders.diff` 展示订单归属风险。94% 的 High 提醒人工复核，55% 的命名建议被过滤。告警不会改变退出码。

MockProvider 按 diff 全文匹配 fixtures 目录中的同名 JSON。分数来自样本，仅用于排序和筛选。默认保留置信度 ≥ 80% 的发现，按严重程度、置信度降序展示前 5 条。同分保持原顺序。

集成测试使用 Git 创建临时本地仓库，并模拟 GitHub 和模型 HTTP 接口。首次安装测试依赖后，`make test` 可离线运行。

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

本地规则仅覆盖部分凭证前缀和敏感字段赋值，无法保证识别所有秘密。依赖检查仅使用 `fixtures/security/advisories.json` 中虚构的精确版本样本，不解析锁文件、不查询在线漏洞库。CI 复用密钥规则，依赖漏洞由 GitHub Dependency Review 检查。

后续可向 `gate` 和 `review` 传入同一 `scanner` 适配器。它接收完整 diff，返回匹配原值的集合或列表，无匹配时返回空集合，工具异常时抛出异常。CI 应使用可信版本的规则和扫描代码。

## 手动验证真实模型

本地仅 `make demo-live` 发起真实请求，可能产生费用。使用 macOS 的 zsh 运行以下命令，在提示时粘贴密钥。子 shell 退出后不保留本次设置。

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

## GitHub Actions

| 工作流 | PR 上的行为 | 合并策略 |
| --- | --- | --- |
| [AI Assistant](.github/workflows/ai-assistant.yml) | 更新作者描述中的摘要区块和一条机器人评论，写入失败时输出到 Job Summary | 不设为必需检查 |
| [Security Gate](.github/workflows/security-gate.yml) | 扫描新增行并通过 GitHub Dependency Review 检查新增高危依赖漏洞 | 设为必需检查，检查异常也阻断 |

### 启用步骤

1. 将工作流和 Python 文件合入目标分支，启用 Actions。两个工作流都运行目标分支版本的 Python，首次引入助手的 PR 需要先完成部署。
2. 在仓库 Settings → Secrets and variables → Actions 中添加 Secret `OPENAI_API_KEY` 和两个 Variables `OPENAI_BASE_URL`、`OPENAI_MODEL`。例如使用 `https://api.deepseek.com` 和 `deepseek-flash`。只配置可信模型服务，确认团队允许向该服务发送脱敏后的代码。
3. 允许工作流使用 `contents: read`，AI 额外申请 `pull-requests: write`。使用自动提供的 GitHub Token，无需个人 Token。Fork PR 通常拿不到模型密钥，此时仅在 Job Summary 说明跳过原因。
4. 启用 Dependency graph，确认仓库支持 [Dependency Review](https://github.com/actions/dependency-review-action)。服务不可用时安全检查会失败。无需安装本地依赖扫描工具。
5. 在测试 PR 上运行一次后，在目标分支的 Ruleset 或分支保护中启用 Require status checks to pass，选择 **Security Gate**，不要选择 AI Assistant。保护工作流、扫描规则和助手代码的修改权限，建议要求代码所有者审批。

### 验收清单

- 创建 PR，确认原文仍在，新增一个摘要区块和一条机器人评论。修改原文后再次推送，确认保留修改且评论链接不变。
- 限制写权限并保留模型配置，检查 Actions 运行页的 Job Summary。移除模型配置后应看到跳过说明。
- 用无效模拟凭证验证门禁，无需使用真实密钥。确认 Security Gate 失败时受保护分支禁止合并，AI 出错时不会单独阻止合并。
