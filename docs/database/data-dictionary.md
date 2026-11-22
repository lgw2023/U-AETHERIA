# Data Dictionary（核心字段约定）

本字典定义首版核心字段语义；实际表名/列名以经评审的生产 migration 为准。敏感等级：Public、Private、Sensitive、Intimate、Secret。

| 实体/字段 | 类型 | Nullable | 写入者 | 敏感级别 | 生命周期/规则 |
|---|---|---|---|---|---|
| owner_id | UUID/text | No | Identity | Private | 本地资料根；不可由客户端任意指定 |
| character_id | UUID/text | No | Identity | Private | 永久稳定；改名换装不变 |
| actor_id | UUID/text | No | Identity | Private | 行为主体；需同 Owner |
| device_id | UUID/text | No | Pairing | Private | 设备身份；撤销不删除角色 |
| installation_id | UUID/text | No | Pairing | Private | 安装实例；重装可重建 |
| pairing_id | UUID/text | No | Pairing | Sensitive | Host 与客户端授权关系 |
| request_id | string | No | API boundary | Private | 同一逻辑请求追踪和恢复；网络重试沿用，不代替幂等账本 |
| idempotency_key_hash | SHA-256/text | Conditional | API boundary | Sensitive | 幂等键摘要；不保存或记录明文 Key |
| request_payload_hash | SHA-256/text | Conditional | API boundary | Sensitive | 规范化请求负载摘要，用于冲突检测 |
| operation_id | UUID/text | Conditional | Core | Private | 异步操作稳定标识，可查询状态 |
| expected_version | integer | Conditional | Application | Public | 并发控制 |
| permission_version | integer | No | Permission | Sensitive | 撤权后递增，迟到请求失效 |
| persona_version | integer | No | Personality | Private | 单调递增；回滚创建新版本 |
| memory_id | UUID/text | No | Memory | Private/Sensitive | 具证据和 scope |
| source_event_id | UUID/text | Conditional | Event | Private | 追溯事实来源 |
| payload_hash | SHA-256/text | No for Event | Event boundary | Sensitive | Event payload canonical hash；相同 event_id 重放必须一致 |
| visibility_scope | enum/string | No | Domain policy | Sensitive | 每次读取都强制过滤 |
| content | text/json | Conditional | Domain service | 根据类别 | 不进入普通日志 |
| confidence | real 0..1 | Conditional | Evaluator | Private | 不是事实真伪的绝对概率 |
| valid_from/valid_until | UTC datetime | Yes | Domain service | Private | 表示事实适用时间 |
| cursor | opaque string | Yes | Sync | Sensitive | 与 event_id 分离，按 Pairing 隔离 |
| tombstone | structured record | Conditional | Deletion service | Sensitive | 旧缓存/备份不得复活数据 |

## 通用列

版本化实体优先包含 created_at、updated_at、version、created_by、source_event_id。审计事件保留 actor、action、target、reason、request_id 和 permission_version。具体保留期限待隐私与法律审查。

## 幂等与异步操作

`relational-constraints-draft.sql` 中的 `idempotency_records_v2` 和 `operations_v2` 是逻辑模型草案。幂等唯一范围为 owner、principal、operation_scope 和 idempotency_key_hash；具体保留期限、响应快照策略及 character scope 仍待批准。它们不是已发布生产表。

## 禁止事项

- 不将 API Key、刷新 Token 或私钥写入业务表明文。
- 不将原始截图/录音写入普通日志或默认 iPhone 缓存。
- 不用显示名作为外键。
- 不允许缺少 owner_id 的角色私有查询。
- 不用模型生成的时间戳代替服务端 received_at。

## 陪伴成长领域字段补充（逻辑模型）

| 实体/字段 | 类型 | Nullable | 写入者 | 敏感级别 | 生命周期/规则 |
|---|---|---|---|---|---|
| persona_version | integer | No | Personality Core | Private | 单调递增；回滚创建新版本 |
| mutability | enum | No | User/Core policy | Private | immutable/user_only/auto_with_evidence/dynamic |
| lock_state | boolean/enum | No | Personality Core（用户命令） | Private | 自动演化不得覆盖锁定字段；锁定不排除有效字段进入 Context |
| evidence_refs | string[]/JSON | Conditional | Memory/Reflection | Sensitive | 必须可追溯且当前可见 |
| relationship_id | UUID/text | No | Relationship Core | Intimate | owner+character+subject_actor+scope 唯一 |
| relationship_dimension | enum/string | No | Relationship Core | Intimate | 维度独立，不合并单一好感值 |
| relationship_version | integer | No | Relationship Core | Intimate | 乐观并发和审计 |
| goal_id | UUID/text | No | Goal Core | Private | 不等同于剧情节点或用户承诺 |
| goal_status | enum | No | Goal Core | Private | Proposed/Accepted/Active/Paused/Completed/Abandoned/Expired 为领域阶段；Accepted 与 Active 的存储枚举映射待 OD-005/OD-025，不凭摘要表冻结 |
| permission_version | integer | No | Permission Core | Sensitive | 采集/Provider/记忆/投递阶段均检查 |
| consent_id | UUID/text | Conditional | Consent Core | Intimate | scope、participant、purpose、version、expiry |
| consent_status | enum | Conditional | Consent Core | Intimate | requested/granted/declined/revoked/expired |
| content_policy_version | string | Conditional | Distribution Policy | Sensitive | 每次资源/生成/投递按渠道检查 |
| presentation_generation | integer | No | Core/Renderer bridge | Public | 迟到渲染回执不得覆盖新 generation |

以上是逻辑字段建议，不代表生产 Schema 已包含这些列。正式表结构需在编号 migration 中评审。

## 认知领域对象补充（逻辑模型，非生产 Schema）

| 对象 | 建议核心字段 | 权威写入者 | 关键约束 |
|---|---|---|---|
| Experience | experience_id、owner_id、character_id、actor_id、subject_actor_id、source_event_id、occurred_at、received_at、scope_id、permission_version | Experience/Memory Core | Conversation 提供已提交来源；事件主体与被描述主体分离；同源事件幂等 |
| EvidenceRef | evidence_id、source_event_id、source_type、source_locator、content_hash、visibility_scope、permission_version | Memory/Evidence Core | 最小必要引用；读取时重新授权 |
| MemoryCandidate | candidate_id、memory_type、subject_actor_id、evidence_refs、valid_from/until、confidence、importance、expected_version、expires_at | Extractor/Reflection 提议，Core 验证 | Candidate 不具权威性 |
| MemoryItemVersion | memory_id、version、content/summary、status、source refs、supersedes、scope | Memory Core | 版本化；Fact/Reflection 类型不可混淆 |
| PersonaVersion | persona_version、parent_version、restored_from、field_diff、provenance、created_by | Personality Core | 回滚创建新版本；不复活遗忘证据 |
| PersonaField | field_id、field_group、value_schema、mutability、lock_state、sensitivity、visibility_scope | Personality Core（用户命令/字段策略） | 模型不得修改字段策略 |
| RelationshipEvent | relationship_id、subject_actor_id、scope_id、dimension、source_event_id、before/after、evidence_refs | Relationship Core | 同来源同维度最多结算一次 |
| EmotionObservation | observation_id、subject_actor_id、dimension、state/value、confidence、observed_at、valid_until、source_refs | Emotion Core | 角色自身情绪与用户情绪推断分离；不写长期人格 |
| Goal | goal_id、goal_type、origin、motivation、source refs、subject、scope、status、review_at、expires_at | Goal Core | 目标与现实 Task/Operation 分离 |
| SharedCommitment | commitment_id、parties、commitment_text、accepted_by、delivery_receipt、success_criteria、status | Commitment Core | 双方承诺需有表达和送达证据 |
| ContextManifest | context_id、turn_id、source_versions、permission_version、included_refs、excluded_reasons、provider_recipient、generation | Context Orchestrator | 记录实际注入内容版本；不得保存不必要的完整 Prompt |

这些字段仅为跨模块逻辑模型建议。正式表名、外键、索引、保留期和迁移策略需在后续数据库设计评审中确定。

## 感知与主动行为领域对象补充（逻辑模型，非生产 Schema）

| 对象 | 建议核心字段 | 权威写入者 | 关键约束 |
|---|---|---|---|
| Observation | observation_id、source_provider、source_type、observed_at、received_at、expires_at、scope、data_category、permission_version、minimal_payload_ref | Core Observation 服务 | Provider 提供受控输入；L1/L2/L3 分级；敏感内容不进入通用 Event Bus |
| ObservationReceipt | observation_id、stage、status、recipient、processed_at、cleanup_status | Perception/Policy | 区分采集、外发、保存、记忆提取和清理结果 |
| Trigger | trigger_id、trigger_type、source_event_id、dedupe_key、scope、created_at、due_at、expires_at、permission_version | Scheduler/Proactive | Trigger 是评估信号，不是投递命令 |
| ProactiveDecision | decision_id、trigger_id、action、reason_code、policy_version、evaluated_at | Proactive Core | 记录 allow/suppress/defer/no-op 的依据 |
| Delivery | delivery_id、decision_id、channel、status、created_at、displayed_at、played_at、receipt_ref | Delivery Core | accepted/displayed/played/dismissed/expired/failed/unknown 分离 |
| SchedulerTask | task_id、task_type、due_at_utc、timezone_id、expires_at、idempotency_key、status | Scheduler | 绝对时间与日历时区分开；睡眠恢复不补发过期任务 |

以上为逻辑字段建议。Observation 的原始媒体保留、Scheduler 任务期限、Trigger/Decision 枚举和 Delivery Receipt 的最终结构需后续契约评审。

## Avatar & Asset 领域对象补充（逻辑模型，非生产 Schema）

| 对象 | 建议核心字段 | 权威写入者 | 关键约束 |
|---|---|---|---|
| AssetPackage | package_id、package_version、publisher、source、manifest_hash、license_expression、rights_evidence_ref、distribution_targets、content_rating、compatibility | Asset Manager | 版本不可变；许可与渠道可追溯 |
| AssetFile | asset_file_id、package_id、relative_path、media_type、size_bytes、sha256 | Asset Manager | 相对路径；校验 hash/size；禁止路径逃逸 |
| AssetDependency | package_id、dependency_package_id、version_range/pinned_version | Asset Manager | 依赖必须可解析且兼容 |
| Outfit | outfit_id、package_id、capability_mapping_version、preview_asset_ref | Asset Manager | 不作为 Character Identity |
| PresentationBinding | character_id、profile_id、package_id、package_version、outfit_id、mapping_version、generation、activation_receipt | Core Presentation Binding | 仅首帧成功的当前 generation 可成为 active |
| PresentationIntent | command_id、character_id、turn_id、semantic_state、motion/expression/gaze intent、playback_id、generation、priority、expires_at | Core Coordinator | 不包含任意模型路径/参数；有过期和 generation |
| RendererReceipt | command_id、generation、status、started_at、completed_at、error_code | Renderer | accepted 不代表显示；迟到 generation 丢弃 |
| HitArea | package_id、hit_area_id、semantic_interaction_id、bounds/shape_ref | Asset Manager/Renderer | 只产生语义交互，不授予权限/同意 |
| VoiceProfile | voice_profile_id、package_id、license_ref、consent/rights scope | Voice/Asset Policy | Voice 为 P1；不可从模型资源自动获得授权 |

以上为逻辑模型建议，不代表生产表结构已批准。AssetPackage 与 AssetFile 的 manifest JSON Schema、签名策略、引用计数和垃圾回收规则仍待后续契约评审。
