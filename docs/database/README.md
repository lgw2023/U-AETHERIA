# 数据库设计

SQLite 是 macOS Companion Core 的本地业务权威存储。DSH 的 Agent Session、工具执行记录和 profile 配置仍由 DSH 管理；Core 只保存关联 ID 和角色产品历史所需记录。iPhone 不直写主库，只保存最小化缓存和待提交草稿。

## 当前设计状态

- 逻辑数据模型和 SQL 均为草案，不是已验证的生产迁移。
- 先验证 SQLite 版本、FTS5、WAL、外键和备份恢复。
- 向量索引为可选派生索引；不得成为唯一记忆存储。
- 截图、录音、Live2D 模型和其他大文件放在资源目录，数据库存资源 ID、摘要和授权范围。
- 多设备扩展采用 Mac-host 单权威写入；离线 iPhone 草稿重连后作为命令提交。
- 复合外键和设备身份必须在生产迁移前实现，不能只依赖应用层约定。

## 文件

- [entity-model.md](entity-model.md)：实体、键和关系。
- [schema-draft.sql](schema-draft.sql)：首版核心表草案。
- [device-sync-schema-draft.sql](device-sync-schema-draft.sql)：设备、配对、游标和入站请求草案。
- [relational-constraints-draft.sql](relational-constraints-draft.sql)：复合外键和归属约束参考。
- [relational-integrity.md](relational-integrity.md)：完整性问题和迁移策略。
- [data-lifecycle.md](data-lifecycle.md)：写入、索引、备份、删除和恢复规则。

## 不变量

1. character_id 与名称、模型、衣装、设备和 DSH session 无关。
2. 所有角色私有记录同时按 owner 和 character 过滤。
3. 子表必须证明 owner_id 与 character_id / actor_id 属于同一 Owner。
4. 关系记录明确交互主体；不得只按角色 ID 保存单一好感。
5. 事实、反思和人格版本保留证据与版本。
6. 删除/遗忘标记在旧备份和旧设备缓存恢复时优先。
7. 同一来源事件的同一效果只能提交一次；同 ID 不同 payload 必须记录冲突。
8. iPhone cursor 只有在本地缓存事务提交后才能前进。
9. 索引和缓存可重建；原始有效记录是权威。
