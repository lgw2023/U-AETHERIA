# MEM-002 记忆纠正、遗忘与删除

- **Status:** Committed
- **Priority:** P0
- **Platforms:** Mac Core；iPhone 可提交获准命令并查看回执
- **ADR:** 0004、0011、0022
- **UI:** Memory Center、Evidence Viewer、Operation Status

## 1. 目标

用户不仅能查看记忆，还能纠正错误、要求角色不再使用某项认知（Forget），或删除指定来源数据（Delete Source）。这三种动作语义不同。

## 2. 命令语义

- Correct：创建新版本并保留历史/来源链；用户纠正优先于自动候选。
- Forget：提交 tombstone，使目标记忆及依赖派生内容不再注入检索和上下文。
- Delete Source：按用户选定范围删除源内容，并重新评估依赖它的 Memory/Reflection。
- Full Delete：对明确选定的角色/数据范围执行完整删除，包含派生索引和缓存清理回执。

## 3. 生命周期

Correct：Requested → VersionChecked → CorrectedVersionCommitted → AffectedProjectionInvalidated → ReceiptsVerified → Completed；纠正不等同于删除源记录。

Forget/Delete：Requested → TombstoneCommitted → SourceUseSuppressed → DerivedInvalidated → SelectedDataPurged → CacheInvalidated → DSHContextRotated → ReceiptsVerified → Completed。Forget 阻断重新提取/召回，但不自动删除用户选择保留的原始历史；Delete 才对明确选定的源数据/范围执行物理清理。

任何步骤部分失败均保持清理中/部分失败，不显示 fully forgotten/deleted。清理命令有稳定 operation_id 和幂等键。

## 4. API 与数据

- PATCH /characters/{character_id}/memories/{memory_id}：纠正，当前 HTTP 前置条件为 If-Match，body 为 corrected_content/reason；领域 expected_version 的传输映射以 OpenAPI 收敛结果为准。
- POST /characters/{character_id}/memories/{memory_id}/forget：遗忘。
- GET /operations/{operation_id}：查询清理进度。
- 事件：memory.item.corrected、memory.item.forgotten。
- 所有派生摘要、FTS/向量索引、iPhone 缓存和 DSH context generation 必须关联来源/版本或 tombstone watermark。

当前 OpenAPI 没有 Delete Source/Full Delete 端点；Forget 的版本前置条件和 Operation 的各消费者清理回执也尚未完整表达。以上是产品/领域需求，接口补齐前不能声称所有动作已经有可调用契约；缺口统一跟踪于 [接口操作矩阵](../../api/operation-idempotency-pagination-matrix.md)。

## 5. UI 状态

Preview Impact、Confirm、Processing、Partially Failed、Completed。详情页展示受影响的记忆、摘要、反思、索引和缓存类别；不把内部技术细节堆给用户，但需说明清理范围和结果。

## 6. 验收

- 纠正创建新版本，旧版本不再作为当前事实。
- Forget 后新检索、摘要重建和新 DSH session 均不注入该内容。
- Delete Source 对依赖事实重新评估，不静默保留失去来源的事实。
- 旧备份/离线缓存不能使 tombstone 之后的内容复活。
- 部分失败不显示成功，重复命令不重复副作用。

M1.1 本机已验证版本化纠正和 `suppressed_local` 回执。Forget 让记忆及其已知来源退出后续检索和 Context，完整物理清理和多消费者回执继续由 OD-027 评审。[本机回执与恢复](../../implementation/m11-memory-pipeline.md)
