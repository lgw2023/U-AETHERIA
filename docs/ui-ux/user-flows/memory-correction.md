# 记忆查看、纠正与遗忘

**Feature IDs:** MEM-001、MEM-002。页面：[Memory Center](../screens/memory-center.md)、[iOS Memories](../screens/ios-memories.md)。场景：E2E-05；验收：MEM-02、MEM-03，见 [验收矩阵](../../implementation/acceptance-matrix.md)。

1. Memory Center 按角色显示记忆列表，可按类型、时间、来源和状态筛选。
2. 打开详情显示内容、主体、证据来源、创建/更新时间、置信和可见范围。
3. 纠正操作必须显示旧值与新值，要求用户确认；提交 expected_version。
4. Forget 操作解释会失效哪些摘要、反思、索引和设备缓存；用户确认后提交。
5. UI 显示 operation accepted，不立即声称全部派生数据已清除。
6. Core 返回完成 receipt 后刷新列表和搜索索引状态。
7. 删除原始对话与忘记一条提炼事实是不同操作，分别提供。
