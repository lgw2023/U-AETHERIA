# MEM-001 记忆管理

- Status: Committed
- Priority: P0
- Platforms: Mac Core；iPhone 获准查询和缓存查看，纠正/遗忘命令归 MEM-002
- ADR: 0004, 0011, 0022

## 目标
角色能够形成可追溯记忆，用户可以检索并查看来源。纠正、遗忘与删除是相关但独立的 MEM-002 功能。

## 流程
Evidence → Extractor → Candidate → Core validation → MemoryItem → Search index. 模型只能提交 Candidate。

## 用户操作
按角色/类型/时间/主体筛选并查看证据；从记忆详情进入 [MEM-002](MEM-002-memory-correction-forgetting.md) 纠正、忘记或删除。查询/证据查看不自动执行写入，忘记与删除必须区分。

## 权限
每条记忆有 owner、character、subject_actor、visibility_scope 和来源。跨角色查询必须拒绝。

## 验收
同一来源不重复晋升；用户纠正优先；遗忘后索引、摘要、缓存和 DSH 旧上下文均不再召回；未完成清理不得显示 fully forgotten。

## 数据与检索约束

检索顺序：Owner/Character/Actor/visibility/permission 过滤 → 时间有效性过滤 → 关键词/语义召回 → 排序 → 证据引用附加。过滤必须发生在候选召回前，不能只在最终 UI 隐藏。DSH Context Builder 只接收当前有效版本和允许 scope。

## UI 与异常状态

Loading、Empty、Filtered Empty、Evidence Restricted、Stale、Unavailable、Offline Cached。来源不可见时显示受限提示，不泄漏原文。索引不可用时允许明确标记 degraded 的基础检索路径，不伪装完整语义召回。

## 关联规格

记忆生命周期和 tombstone 见 [Experience/Memory Lifecycle](../../specifications/experience-memory-lifecycle.md)；纠正/遗忘/删除命令见 [MEM-002](MEM-002-memory-correction-forgetting.md)。

M1.1 已验证从本机获准来源提取候选、人工审核、按作用域查询和查看证据。本机默认保留 Pending Review，自动晋升按 OD-002 评审。[本机流程与实测](../../implementation/m11-memory-pipeline.md)
