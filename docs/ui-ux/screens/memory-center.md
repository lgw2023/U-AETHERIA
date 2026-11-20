# Memory Center

**Feature IDs:** MEM-001, MEM-002  
**状态：Proposed UI contract。**

## 目的

让用户查看角色记住了什么、依据是什么，并能纠正、遗忘和删除。

## 列表与过滤

过滤维度：Memory Type、Subject Actor、时间范围、来源、有效状态、visibility scope。列表显示摘要、类型、最后更新时间、有效期、来源数量和状态；不在列表直接展示高敏原文。

## 详情结构

- Content：当前有效内容、事实/反思标识、置信说明。
- Provenance：来源事件、Evidence 引用、观察/接收时间、主体和 scope。
- Validity：valid_from/valid_until、冲突事实和 superseded 版本。
- Dependencies：摘要、反思、索引和 DSH context generation 的派生关系。
- History：用户纠正、系统候选、提交和遗忘事件。

## 操作

- Correct：输入更正内容和原因；预览 before/after；携带 expected_version 提交。
- Forget：停止使用该认知，创建 tombstone，并展示派生清理阶段。
- Delete Source：删除所选原始来源；说明是否影响其他 MemoryItem。
- Export：仅导出用户选择的数据类别，显示敏感等级和资源引用。

Forget/Delete 返回 operation_id。UI 显示 Requested、Tombstone committed、Derived invalidated、Index purged、Cache invalidated、DSH context rotated、Receipts verified 等阶段。只有完成 receipt 后才显示 fully forgotten/deleted。

## 状态

Loading、Empty、Filtered Empty、Unavailable、Stale、Correcting、Conflict、Forgetting、Partially Failed、Completed。部分清理失败时提供重试/查看详情，不伪装成功。

## 隐私与无障碍

Evidence Viewer 每次按 owner/character/actor/scope 重新授权。敏感原文需要用户主动打开；不自动预览截图/录音。键盘与 VoiceOver 支持全部操作；危险操作明确说明影响范围。

## API

GET memories、GET memory detail、PATCH correction、POST forget、GET operation status。所有写入使用 Request ID、幂等键/expected_version。

## 验收

覆盖主体过滤、证据权限、纠正并发、遗忘后检索重建、DSH 旧 session 失效、部分失败提示、重复操作幂等和删除回执。


## 领域规则

记忆分类、主体/有效时间、证据、冲突和检索顺序见 [Memory Domain Model](../../backend/memory-domain-model.md) 与 [Memory Extraction & Retrieval Policy](../../backend/memory-extraction-and-retrieval-policy.md)。
