# 版本与发行管理

**状态：Proposed；版本策略需在首次公开 Beta 前批准。**

## 1. 版本范围

macOS Host、iOS Client、Companion Core、API、DB Schema、DSH Adapter、Extension SDK 和 Asset Manifest 分别有版本标识。发布清单记录兼容矩阵，不假设它们共享同一版本号。

## 2. 版本策略

建议软件发行采用 Semantic Versioning：
- MAJOR：不兼容 API、数据语义或扩展接口变化。
- MINOR：向后兼容的新功能。
- PATCH：向后兼容的修复。

预发布版本使用 alpha/beta/rc 标识。正式采纳前，明确 0.x 阶段的兼容承诺和迁移政策。

## 3. 发布渠道

- Development：本地开发构建。
- Internal：维护者测试。
- TestFlight：iOS 外部/内部测试，仍遵守 Apple 规则。
- Beta：公开测试，提供已知问题和数据备份建议。
- Stable：正式发行。
- Hotfix：针对稳定版的紧急修复。

macOS 与 iOS 发布节奏可以不同，但 API、Core 和客户端兼容性必须在发布清单中说明。

## 4. 发布门禁

- 单元、契约、集成、平台和必要 E2E 测试通过。
- 数据迁移、备份和恢复演练通过。
- DSH/Provider/OS 支持矩阵更新。
- SBOM、依赖漏洞和许可证扫描完成。
- 资源权利与内容渠道审查完成。
- 签名、公证/TestFlight/App Store 元数据检查完成。
- Changelog、Release Notes、已知问题和回滚方案完成。
- 安全公告和升级说明准备完成。

## 5. 数据库与回滚

应用二进制回滚不自动意味着数据库可以降级。每个 migration 必须说明是否可逆、备份要求、恢复路径和数据丢失风险。发布前在旧版本数据副本上验证升级；失败时恢复隔离快照，不在原库上试错。

## 6. 支持政策

首次稳定发行前确定支持中的 macOS/iOS 最低版本、每个稳定分支的维护期限、安全修复窗口和弃用通知期。未定义前不得宣称长期支持。

## 7. 发布后

监控崩溃、启动失败、迁移失败和关键功能故障；本地诊断默认不自动上传。发布后出现数据完整性或权限绕过问题时，按 Incident Response 执行停发、撤回或紧急修复。
