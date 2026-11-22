# 客户端兼容与版本协商

## 版本层次

分别管理 macOS App、iOS App、Core API、Event Schema、Database Schema、DSH Adapter 和 Asset Package API 版本。它们不要求同步发布，但发布 manifest 必须列出兼容范围。

## 握手

客户端连接后读取 /api/v1/meta。当前 OpenAPI 的 Meta 必需字段为 api_version、server_instance_id、capabilities，minimum_client_version 为可选；Host 健康与能力状态分别读取 /system/health、/system/capabilities。Event/DB Schema 版本与兼容范围属于待补握手契约，不能假定 Meta 已返回这些字段，见 [OD-022](../implementation/open-decisions.md#od-022)。

## 兼容规则

新增可选字段向后兼容；枚举增加值时旧客户端必须有 unknown fallback；删除/重命名字段、改变语义或收紧必填字段属于破坏性变化。API 主版本变更需并行兼容窗口和迁移说明。

## 离线缓存

缓存记录 server_instance_id、last_synced_at、cursor、schema version 和 character version。server_instance_id 标识同步权威实例/恢复世代，不能等同于每次进程启动变化的 process_generation。Mac 数据目录重建或恢复造成同步连续性失效时，客户端触发快照重同步，不能把旧 cursor 发送到另一个实例并假定连续。实例轮换与快照接口仍待 [OD-026](../implementation/open-decisions.md#od-026) 冻结。

## 过期客户端

服务端可返回 client_upgrade_required，但必须允许客户端导出未提交草稿。禁止静默删除本地草稿或覆盖本地缓存。
