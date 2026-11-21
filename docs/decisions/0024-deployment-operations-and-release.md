# ADR-0024 部署、运维与发布体系

**状态：产品方向已确认；具体打包和运维工具待验证。** 依赖 ADR-0012、0015、0019、0021、0022、0023。

## 决策

macOS Companion Host 与 iOS Client 分别构建、签名、发布和回滚。macOS 主机负责 Core、SQLite、Perception 与陪伴 DSH 生命周期；iOS 通过 App Store/TestFlight 分发，连接配对 Mac。首版不要求托管云服务。

## macOS Host

- 独立安装包，签名与 Notarization。
- Companion Core 使用锁定依赖和可独立启动的运行时。
- DSH 采用受支持的固定版本范围和专属数据目录。
- Core、Perception、DSH 健康状态分别报告。
- 数据库迁移先在快照副本上执行，成功后原子切换。
- 更新失败保留旧程序和可恢复数据副本。
- 系统权限状态在升级后重新检查，不假定 TCC 权限永久有效。
- 卸载时明确区分“移除应用”和“删除个人资料”。

## iOS Client

- Xcode 工程、Bundle ID、签名、TestFlight 和 App Store Connect 流程。
- App Store 元数据、隐私说明、权限用途描述和 Privacy Manifest 随版本审查。
- 不在 iOS 包内包含 DSH Runtime 或 macOS 感知组件。
- Keychain 保存配对凭据；缓存加密与清理策略待验证。
- 若 OD-017 批准 APNs 及发送服务，只用于获准的用户通知或有限刷新；当前不承诺具备该通道，也不将其作为可靠任务调度器。
- App Store 构建遵守平台内容政策；成人内容策略见 ADR-0027。

## 版本兼容

发布 manifest 关联 macOS App、iOS App、Core API、数据库 schema、DSH Adapter、DSH 兼容范围和 Asset Package API。客户端通过 /api/v1/meta 协商能力。协议向后兼容窗口和最低支持版本在首个公开版本前确定。

## 运维要求

- Health：Core、DB、DSH、Perception、Avatar Asset、API listener 分开检查。
- Backup：SQLite 一致性快照、资源清单、schema version、校验摘要和 tombstone 水位。
- Restore：先进入隔离目录，检查删除/撤权水位和资源摘要，再开放角色。
- Diagnostics：默认仅元数据；用户预览并确认后导出内容型诊断。
- Upgrade：先备份、暂存迁移、运行健康检查，再切换版本。
- Rollback：应用回退与数据库回退分开设计；不得用旧备份复活已删除数据。
- Incident：提供停止感知、停止主动行为、撤销配对、禁用插件和诊断导出入口。

## 未决事项

最低 macOS/iOS 版本、Intel 支持期限、electron-builder 与其他打包工具、Core 运行时打包方式、自动更新框架、APNs 后端是否需要轻量发送服务、备份加密格式、崩溃报告供应商和日志保留期限均待验证。

## 验收

在干净 macOS 环境安装/升级/回滚；在 TestFlight 安装 iOS 并配对；Mac 离线/恢复；DB 迁移失败；DSH 崩溃；权限撤回；备份恢复；App Store 审核前隐私与资源审计。每个发布候选附 SBOM、签名状态、测试证据和已知问题。


## 实施规格映射

- [运维手册](../operations/README.md)
- [发行检查清单](../operations/release-checklist.md)
- [开发者指南](../development/README.md)
