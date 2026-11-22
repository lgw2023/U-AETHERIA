# Companion Runtime 运维

## 生命周期

Host supervisor（Electron 候选中对应 Main）启动 Core，Core 检查数据库版本、迁移状态、配置、资产和端口；通过健康检查后才接受新回合。关闭时停止新请求，结算事务和 Outbox，标记结果未知的外部副作用，再停止自有进程。

## 重启策略

Core 意外退出可由 Host supervisor 有界重启；连续失败进入 degraded 状态并保留日志。不得无限重启导致数据库锁风暴。DSH、Perception 和 API listener 分别管理，单项失败不应让历史只读能力整体不可用。

## 数据库

Core 是唯一业务写入者。WAL、外键、迁移版本和备份检查必须在启动时核验。迁移失败进入只读恢复状态，不自动删除旧数据库。

## 主动行为

Core 停止或 Mac 睡眠时不承诺持续主动行为。恢复后检查 Scheduler 的 expires_at、勿扰和权限版本，不补发过期语音或动作。
