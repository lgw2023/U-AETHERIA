# Memory Pipeline

## Pipeline

Conversation/authorized Perception → Experience/Evidence → Extraction Candidate → Evaluation/Core Validation → MemoryItem → Retrieval Projection。

有效 Memory/Experience 可另行触发 Reflection Candidate，再交 Personality/Relationship/Goal 各自校验；这不是每条记忆都必须触发的人格更新步骤。

## 证据规则

每个候选记录 source_event_ids、source type、observed_at、received_at、subject_actor_id、permission_version、visibility_scope、confidence 和 provenance。截图/录音默认不因摘要提取而永久保存；原始媒体保留策略独立配置。

## 冲突处理

用户明确纠正优先于自动推断。时间变化事实使用 valid_from/valid_until；矛盾事实并存时保留来源和有效范围，不强行覆盖。重复候选按 evidence/source 去重。

## 遗忘

Forget 操作生成 tombstone，使所选认知及相关来源不再用于提取/召回，失效依赖的 Summary/Reflection、全文/向量索引、缓存和 DSH context generation。保留原始对话供历史查看与允许再次提取是不同用途；是否删除源文件由 Delete Source 决定。每个清理阶段有 receipt；未完成阶段不能显示 fully forgotten。已提交 Summary/Reflection 的版本/纠正记录按数据生命周期处理，不与可直接重建的摘要缓存混为一类。


## 详细领域契约

对象定义见 [Memory & Experience Domain Model](memory-domain-model.md)；候选提取、冲突处理和检索顺序见 [Memory Extraction & Retrieval Policy](memory-extraction-and-retrieval-policy.md)。
