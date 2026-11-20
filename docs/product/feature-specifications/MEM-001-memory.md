# MEM-001 记忆管理

- Status: Committed
- Priority: P0
- Platforms: Mac Core / iPhone review commands
- ADR: 0004, 0011, 0022

## 目标
角色能够形成可追溯记忆，用户可以查看、纠正、遗忘和删除。

## 流程
Evidence → Extractor → Candidate → Core validation → MemoryItem → Search index. 模型只能提交 Candidate。

## 用户操作
按角色/类型/时间/主体筛选；查看证据；纠正旧值；忘记事实；删除原始对话。忘记与删除必须区分。

## 权限
每条记忆有 owner、character、subject_actor、visibility_scope 和来源。跨角色查询必须拒绝。

## 验收
同一来源不重复晋升；用户纠正优先；遗忘后索引、摘要、缓存和 DSH 旧上下文均不再召回；未完成清理不得显示 fully forgotten。
