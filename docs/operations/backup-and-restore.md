# 备份与恢复

## 备份内容

- 一致性 SQLite 快照及 schema version。
- 资源 manifest、必要资源文件及 SHA-256。
- 角色 ID、人格版本和数据水位。
- deletion tombstone / permission revocation watermark。
- 应用/Core/API/DSH 版本信息。

凭据、设备私钥、OS 权限和 DSH 工作 profile 不进入角色备份。是否提供加密备份及密钥恢复流程待 ADR-0015 实验。

## 恢复流程

1. 导入到隔离暂存目录。
2. 校验格式、哈希、数据库完整性和资源依赖。
3. 对账本机现有删除/撤权水位。
4. 预览角色、历史、记忆、资源缺失和冲突。
5. 用户确认后切换为当前资料。
6. 重新授权 OS 权限、Provider 和 iPhone 配对。
7. 运行检索与外键检查。

## 验收

定期执行实际恢复演练，不能仅以备份文件存在作为成功。旧备份不得复活已删除内容。


## 加密备份与恢复策略

备份类别、加密要求、恢复隔离、水位合并和演练门槛见 [Backup Encryption & Recovery Policy](backup-encryption-and-recovery-policy.md)。加密格式、恢复密钥机制及 RPO/RTO 尚未批准，不应在用户文案中承诺具体算法或时间。
