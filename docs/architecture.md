# 从 PR 到审查结果

两个工作流独立响应 PR 创建、重新打开、推送和转为可审查事件。它们不互相等待，也不共享模型凭证。

```mermaid
flowchart TD
    PR[Pull Request] --> AI[AI Assistant]
    PR --> Gate[Security Gate]
    AI --> Redact[完整文本差异脱敏]
    Redact --> Model[OpenAI 兼容接口]
    Model --> Parse[JSON 校验和降噪]
    Parse --> Publish[更新摘要和单条评论]
    Publish -->|无法写入| Summary[Job Summary]
    Gate --> Secrets[新增行密钥检测]
    Secrets -->|通过| Dependencies[GitHub Dependency Review]
    Dependencies -->|通过| OK[门禁通过]
    Secrets -->|命中或异常| Block[门禁失败]
    Dependencies -->|新增高危漏洞或异常| Block
```

## 变更来源

[ci.py](../ci.py) 从事件读取 PR 编号、base 和 head SHA。工作流检出 base，只获取 PR 的 Git 对象，不安装或执行 PR 中的代码。通过三点 diff 从共同祖先计算变更，禁用外部 diff、文本转换和重命名识别。重命名按删除和新增处理，二进制文件内容不在文本扫描范围内。

工作流使用 `pull_request`，避免给来自 Fork 的代码主动提升权限。检出 base 只能保护所运行的脚本，PR 也可能修改工作流定义。团队应审查工作流和配置变更，并在仓库规则中保护必需检查。

## AI 如何更新 PR

1. [security.py](../security.py) 扫描整个 diff，替换已识别值并复查残留。扫描异常时跳过模型请求。规则可能漏检，外部服务仍会收到其余代码。
2. [provider.py](../provider.py) 将系统指令与代码分开，向模型请求 JSON。[assistant.py](../assistant.py) 验证字段和分数，保留置信度至少 80% 的前五条，优先展示严重问题。
3. 模型返回后重新读取 PR，核对最新 head 和打开状态。只替换 `<!-- ai-summary:start -->` 与 `<!-- ai-summary:end -->` 之间的内容。标记不完整或重复时保留原文。模型失败时保留描述并提示审查未完成。
4. 每页读取 100 条评论，只更新作者为 `github-actions[bot]` 且以 `<!-- pr-review-assistant -->` 开头的评论。找不到时新建，内容相同则跳过写入。只用普通评论，不提交 Request Changes。
5. 同一 PR 的新任务取消旧任务。读取和写入之间仍存在短暂的并发窗口。写入异常时把本次生成的摘要与评论输出到 Job Summary，不复制作者原文或底层异常。

## 安全门禁如何判断

密钥检测仅阻断新增行中的未豁免值，按路径与完整值匹配测试白名单。门禁失败会终止当前任务，修复后重新推送再运行后续检查。

本地使用 [离线样本](../fixtures/security/advisories.json) 验证依赖差量逻辑。CI 使用 [Dependency Review Action](https://github.com/actions/dependency-review-action) 比较 GitHub 能识别的依赖变化，覆盖运行、开发和未知作用域，阈值为 High，关闭许可证检查。覆盖范围取决于依赖图和已知漏洞数据。业务授权缺陷仍需人工复核。

安全门禁不读取模型配置。缺失提交、Git 失败、扫描异常或依赖服务失败都会导致检查失败。只有仓库启用了对应的必需检查，失败才会阻止合并。
