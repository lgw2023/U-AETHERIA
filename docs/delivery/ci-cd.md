# CI/CD 与工程交付规范

**状态：Proposed；具体工具链在 Monorepo 建立时确认。**

## 1. Pull Request 检查

每个 PR 至少运行：
- Markdown 链接与格式检查。
- OpenAPI lint 与 breaking-change 检查。
- JSON Schema 校验与样例验证。
- SQL migration 静态检查。
- 单元、契约和适用的集成测试。
- Secret scanning、依赖漏洞扫描。
- License/NOTICE 检查。
- 资源包 manifest、哈希和内容标签检查。

涉及 macOS/iOS 的变更需在对应 Runner 或实机矩阵中执行平台测试；无法在 CI 执行的测试必须在 PR 中附人工实测证据。

## 2. 分支与提交

建议保护 main：PR 合并、必需检查、至少一名授权 Reviewer；安全敏感变更需指定 Reviewer。提交信息和版本标签规则在开发指南中统一。Founder 保留项目方向和正式发行权，日常审查可授权 Maintainer。

## 3. 构建产物

构建需可追溯至 commit、依赖锁文件、工具链版本和构建环境。产物附 SBOM、许可证清单、版本兼容清单和签名验证结果。不得将开发用 YUI 或其他未授权素材打入公开产物。

## 4. 签名与秘密

签名密钥、Apple 证书、Notarization 凭据和发布 Token 只存放在受控 Secret Store。PR workflow 不得暴露发布密钥。正式发布使用受保护环境和最小权限。

## 5. 发布流程

PR → CI → Internal Build → Platform QA → Release Candidate → Release Approval → Signed Artifact → Publish → Post-release Verification。

失败时停止推广并按 release-management 与 rollback runbook 执行。数据库迁移必须先在副本验证，禁止把应用二进制回滚视为数据库自动可逆。

## 6. 文档即代码

CI 校验内部链接、ADR 索引、Feature ID、OpenAPI、Schema、SQL 和验收矩阵引用。检查失败时应报告具体文件和行号。文档合同校验不得仅检查链接存在，还应逐步检查状态和权威来源。
