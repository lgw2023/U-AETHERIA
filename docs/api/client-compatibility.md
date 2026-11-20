# 客户端兼容与版本协商

## 版本层次

分别管理 macOS App、iOS App、Core API、Event Schema、Database Schema、DSH Adapter 和 Asset Package API 版本。它们不要求同步发布，但发布 manifest 必须列出兼容范围。

## 握手

客户端连接后读取 /api/v1/meta，校验 api_version、minimum_client_version、server_instance_id、capabilities、schema/event version 和 host status。

## 兼容规则

新增可选字段向后兼容；枚举增加值时旧客户端必须有 unknown fallback；删除/重命名字段、改变语义或收紧必填字段属于破坏性变化。API 主版本变更需并行兼容窗口和迁移说明。

## 离线缓存

缓存记录 server_instance_id、last_synced_at、cursor、schema version 和 character version。Mac 数据目录重建或恢复到新实例时，cursor 可能失效；客户端必须触发快照重同步，不能把旧 cursor 发送到另一个 host instance 并假定连续。

## 过期客户端

服务端可返回 client_upgrade_required，但必须允许客户端导出未提交草稿。禁止静默删除本地草稿或覆盖本地缓存。
