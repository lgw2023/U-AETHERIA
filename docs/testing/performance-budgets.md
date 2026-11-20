# Performance Budgets（待实测冻结）

不预先填写未经设备测试的数字。每个预算记录设备型号、OS、应用/Core/DSH 版本、模型 Provider、网络和数据规模。

## Measurements
- Cold/warm startup。
- First token / full turn latency。
- UI input-to-feedback latency。
- Voice interruption-to-silence。
- Live2D first frame / outfit switch / idle CPU-GPU / memory.
- SQLite p50/p95 query and migration time.
- Pairing time / reconnect / sync throughput.
- Battery/thermal behavior on iPhone.
- Memory index rebuild time and storage footprint.

## Acceptance
先测 baseline，再由产品负责人确定 P0 门槛。每次 release 对比趋势；不得用不同设备/模型的指标直接比较。
