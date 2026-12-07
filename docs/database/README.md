# 数据库设计

SQLite 是 macOS Companion Core 的本地业务权威存储。DSH 的 Agent Session、工具执行记录和 profile 配置仍由 DSH 管理；Core 只保存关联 ID 和角色产品历史所需记录。iPhone 不直写主库，只保存最小化缓存和待提交草稿。

## 当前设计状态

- 核心 Schema、设备扩展和 iOS cache 均为草案，不是生产 migration。
- 复合外键、Owner/Character/Actor 归属和设备配对约束必须在生产迁移前实现。
- 向量索引为可选派生索引；不得成为唯一记忆存储。
- 截图、录音、Live2D 模型和其他大文件放在资源目录，数据库存资源 ID、摘要和授权范围。
- 删除/遗忘水位必须在缓存、备份和 DSH 上下文恢复时优先。

窄范围 M0.1 已启用 [Core SQLite v1→v2 迁移](../../aetheria_m0/migrations/002.sql)，持久化对话历史、独立工具凭据和上下文快照元数据。此迁移独立于生产 Owner/Character/Device 迁移序列。[M0.1 数据边界](../implementation/m01-conversation-history.md)

M0.2 沿用 SQLite v2。Core 根据会话和原生身份批量选择需对账的回合，账本继续按 `(operation, tool_call_id)` 独立提交可证实的工具结果。`context_builds.metadata` 增加可选 `route`、`budget_policy` 与 `tokenizer`，旧元数据可缺省这些字段。当前 `tokenizer=null` 表示快照采用带版本的估算。历史保留、投影裁剪与内容 Hash 各有独立语义。[M0.2 持久化与验证](../implementation/m02-context-reconciliation.md)

M1.0 Core 运行库用 [003.sql](../../aetheria_m0/migrations/003.sql) 原地升级至 v3。旧原生账本继续保留。新数据通过 `conversation_turns` 与 `conversation_contexts` 建立复合归属，通过 `experience_sources` 关联消息、工具回执和 Actor。完整生产基线仍沿 OD-025 评审。[迁移实测](../implementation/m10-identity-conversation.md#sqlite-v2--v3)

M1.1 用 [004.sql](../../aetheria_m0/migrations/004.sql) 原地升级至 v4。Memory 的角色、主体、原始来源、审核和版本由复合键关联，Evidence 保存引用及用途授权版本。Tombstone 与 Invalidation 支撑逻辑抑制和后续清理消费者。[v3 迁移、回滚与验证](../implementation/m11-memory-pipeline.md#sqlite-与遗忘)

## 文件

- [实体模型](entity-model.md)
- [生产实体到物理表映射计划](production-entity-table-map.md)
- [生产 SQLite 迁移顺序计划](migration-sequence-plan.md)
- [Mac ↔ iPhone 同步协议草案](mac-iphone-sync-protocol.md)
- [纠正、遗忘、删除与传播矩阵](deletion-and-propagation-matrix.md)
- [Ownership & Transaction Contract](ownership-and-transaction-contract.md)
- [WP-11 数据库与同步设计审计](../quality/wp11-database-sync-audit.md)
- [数据库与同步验收矩阵](../quality/database-sync-acceptance-matrix.md)：权威写入者、事务边界和跨模块数据所有权。
- [数据字典](data-dictionary.md)
- [核心 Schema 草案](schema-draft.sql)
- [设备同步 Schema 草案](device-sync-schema-draft.sql)
- [iOS 缓存 Schema 草案](ios-cache-schema.sql)
- [复合约束参考](relational-constraints-draft.sql)
- [完整性问题](relational-integrity.md)
- [核心实体关系完整性矩阵](relational-integrity-matrix.md)
- [数据生命周期](data-lifecycle.md)
- [迁移政策](migration-policy.md)
- [保留策略待决项](retention-policy.md)
- [编号迁移规范](migrations/README.md)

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

## M2.3 屏幕理解数据库草案

[Screen Understanding Schema Draft](screen-understanding-schema-draft.sql) 仅用于评审 purpose-scoped authorization、capture request 和 artifact metadata。它不是编号 migration。M2.2 v7 的 L1 grant 结构不得在未批准 v8 迁移前被悄悄扩展；原图字节和本机文件路径不进入数据库。
