# Memory Pipeline

## Pipeline

Conversation/authorized Perception → Evidence → Extractor → Evaluator → Candidate → Core Validation → Memory Store → Reflection Candidate → Persona Evolution.

## 证据规则

每个候选记录 source_event_ids、source type、observed_at、received_at、subject_actor_id、permission_version、visibility_scope、confidence 和 provenance。截图/录音默认不因摘要提取而永久保存；原始媒体保留策略独立配置。

## 冲突处理

用户明确纠正优先于自动推断。时间变化事实使用 valid_from/valid_until；矛盾事实并存时保留来源和有效范围，不强行覆盖。重复候选按 evidence/source 去重。

## 遗忘

Forget 操作生成 tombstone，标记源记录、依赖 summary/reflection、全文/向量索引、缓存和 DSH context generation。每个阶段有 receipt；未完成阶段不能显示 fully forgotten。删除与保留最小审计证明的规则需按 ADR-0011 确定。


## 详细领域契约

对象定义见 [Memory & Experience Domain Model](memory-domain-model.md)；候选提取、冲突处理和检索顺序见 [Memory Extraction & Retrieval Policy](memory-extraction-and-retrieval-policy.md)。
