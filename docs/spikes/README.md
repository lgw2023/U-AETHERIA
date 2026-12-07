# 技术 Spike 与验证计划

Spike 用于回答会改变架构决策的技术问题。Spike 不是生产实现，也不能把 PoC 成功描述为正式功能完成。Spike A 已取得两轮 D6 证据。其余 Spike 的执行时机以[文档建设路线图](../implementation/documentation-roadmap.md)和 Founder 决策为准。

## 计划

- [Spike A：DSH 专用运行时与 IPC](spike-a-dsh-runtime.md) · [首轮结果](spike-a-results.md) · [第二轮结果](spike-a-round-2.md)
- [Spike B：Live2D 双端渲染](spike-b-live2d.md)
- [Spike C：IOS-13 局域网探针归档及原始计划](spike-c-pairing-sync.md)
- [Spike D：记忆、人格与关系状态](spike-d-memory-growth.md)
- [Spike 验收矩阵](../implementation/acceptance-matrix.md#spike-验收追踪)
- [Reference Core Invariants](../../spikes/reference-core/README.md)：可执行的领域不变量参考模型（非生产代码）

## 统一证据模板

每份报告必须记录：
1. 问题与关联 ADR / Feature ID。
2. 假设和备选方案。
3. 设备、OS、芯片、工具链和依赖 commit。
4. 最小实现范围与明确非目标。
5. 可复现步骤、测试数据和脚本。
6. 预期结果、实际结果、日志和截图/录屏。
7. 性能、失败模式、安全和许可结果。
8. 未解决问题与风险。
9. 推荐决策及需要更新的 ADR。
10. 结论状态：Passed / Failed / Inconclusive。

任何性能门槛先建立基线再批准；不得在没有实测时填入猜测数字。
