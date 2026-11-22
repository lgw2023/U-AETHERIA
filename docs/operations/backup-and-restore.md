# 备份与恢复

## 备份内容

- 一致性 SQLite 快照及 schema version。
- 资源 manifest、必要资源文件及 SHA-256。
- 角色 ID、人格版本和数据水位。
- deletion tombstone / permission revocation watermark。
- 应用/Core/API/DSH 版本信息。

凭据、设备私钥、OS 权限和 DSH 工作 profile 不进入角色备份。包含私密对话/记忆的可迁移或外部可访问备份须满足下述加密策略；待决的是加密格式、恢复密钥机制与验证方案，见 [OD-030](../implementation/open-decisions.md#od-030)。

## 恢复流程

1. 导入到隔离暂存目录。
2. 校验格式、哈希、数据库完整性和资源依赖。
3. 取得并合并当前权威来源或可信迁移记录中的最新删除/撤权水位；无法核实则保留隔离状态。
4. 应用 tombstone 和撤权记录，再重建索引并运行完整性/检索检查。
5. 预览角色、历史、记忆、资源缺失和冲突；旧授权和活动配对不因恢复而重新生效。
6. 用户确认且必要检查通过后切换为当前资料；需要的 OS 权限、Provider 用途授权和设备配对由用户重新建立。

## 验收

定期执行实际恢复演练，不能仅以备份文件存在作为成功。旧备份不得复活已删除内容。


## 加密备份与恢复策略

备份类别、加密要求、恢复隔离、水位合并和演练门槛见 [Backup Encryption & Recovery Policy](backup-encryption-and-recovery-policy.md)。加密格式、恢复密钥机制及 RPO/RTO 尚未批准，不应在用户文案中承诺具体算法或时间。
